"""Short map link resolution: allow-list, timeouts, redirects and save-time storage."""

import threading
import time
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

from django.test import SimpleTestCase, override_settings
from django.urls import reverse

from outings import maps
from outings.maps import (
    ShortLinkError,
    is_allowed_short_link,
    parse_location,
    resolve_short_link,
)
from outings.models import Outing

from .helpers import MediaTestCase, future

SHORT = "https://maps.app.goo.gl/AbCdEf123"
RESOLVED = (
    "https://www.google.com/maps/place/Ferry+Building/@37.7955,-122.3937,17z/"
    "data=!4m6!3m5!1s0x0:0x0!8m2!3d37.795528!4d-122.393668"
)


def fake_fetch(responses):
    """A fetch() stand-in that returns Location headers from a dict and
    records every URL it was asked for."""
    calls = []

    def fetch(url, timeout):
        calls.append((url, timeout))
        result = responses.get(url, "")
        if isinstance(result, Exception):
            raise result
        return result

    fetch.calls = calls
    return fetch


class AllowListTests(SimpleTestCase):
    def test_only_https_short_link_hosts_are_allowed(self):
        allowed = [SHORT, "https://goo.gl/maps/xyz"]
        refused = [
            "http://maps.app.goo.gl/AbC",            # not https
            "https://maps.app.goo.gl:8443/AbC",       # explicit port
            "https://user:pw@maps.app.goo.gl/AbC",    # credentials
            "https://goo.gl/other/xyz",               # goo.gl but not /maps
            "https://evil.example/maps.app.goo.gl",   # host spoof in path
            "https://maps.app.goo.gl.evil.example/x", # suffix spoof
            "https://127.0.0.1/maps",
            "https://www.google.com/maps/place/X",    # already a full link
            "file:///etc/passwd",
        ]
        for url in allowed:
            self.assertTrue(is_allowed_short_link(url), url)
        for url in refused:
            self.assertFalse(is_allowed_short_link(url), url)


class ResolverTests(SimpleTestCase):
    def test_returns_google_maps_target_without_fetching_it(self):
        fetch = fake_fetch({SHORT: RESOLVED})
        self.assertEqual(resolve_short_link(SHORT, fetch=fetch, timeout=2), RESOLVED)
        self.assertEqual([url for url, _ in fetch.calls], [SHORT])

    def test_follows_short_to_short_hop(self):
        fetch = fake_fetch({
            "https://goo.gl/maps/old": SHORT,
            SHORT: RESOLVED,
        })
        self.assertEqual(resolve_short_link("https://goo.gl/maps/old", fetch=fetch), RESOLVED)
        self.assertEqual(len(fetch.calls), 2)

    def test_relative_location_is_joined(self):
        fetch = fake_fetch({SHORT: "/maps/xyz"})  # -> https://maps.app.goo.gl/maps/xyz
        fetch_chain = fake_fetch({SHORT: "/next", "https://maps.app.goo.gl/next": RESOLVED})
        self.assertEqual(resolve_short_link(SHORT, fetch=fetch_chain), RESOLVED)
        self.assertEqual(resolve_short_link(SHORT, fetch=fetch, max_redirects=1), "")

    def test_refuses_redirect_to_other_host(self):
        fetch = fake_fetch({SHORT: "https://evil.example/steal"})
        self.assertEqual(resolve_short_link(SHORT, fetch=fetch), "")
        self.assertEqual(len(fetch.calls), 1)  # evil.example was never requested

    def test_refuses_redirect_to_internal_address(self):
        fetch = fake_fetch({SHORT: "http://169.254.169.254/latest/meta-data/"})
        self.assertEqual(resolve_short_link(SHORT, fetch=fetch), "")
        self.assertEqual(len(fetch.calls), 1)

    def test_refuses_http_google_target(self):
        fetch = fake_fetch({SHORT: RESOLVED.replace("https://", "http://")})
        self.assertEqual(resolve_short_link(SHORT, fetch=fetch), "")

    def test_never_fetches_non_allow_listed_start(self):
        fetch = fake_fetch({})
        self.assertEqual(resolve_short_link("https://example.com/x", fetch=fetch), "")
        self.assertEqual(fetch.calls, [])

    def test_unwraps_google_consent_redirect(self):
        consent = (
            "https://consent.google.com/m?continue="
            "https://www.google.com/maps/place/Ferry%2BBuilding/&gl=GB"
        )
        fetch = fake_fetch({SHORT: consent})
        self.assertEqual(
            resolve_short_link(SHORT, fetch=fetch),
            "https://www.google.com/maps/place/Ferry+Building/",
        )

    def test_redirect_loop_is_capped(self):
        fetch = fake_fetch({SHORT: SHORT})
        self.assertEqual(resolve_short_link(SHORT, fetch=fetch, max_redirects=3), "")
        self.assertEqual(len(fetch.calls), 3)

    def test_fetch_errors_and_non_redirects_return_empty(self):
        self.assertEqual(
            resolve_short_link(SHORT, fetch=fake_fetch({SHORT: ShortLinkError("timed out")})), ""
        )
        self.assertEqual(resolve_short_link(SHORT, fetch=fake_fetch({SHORT: ""})), "")

    def test_overlong_target_rejected(self):
        fetch = fake_fetch({SHORT: "https://www.google.com/maps/place/" + "a" * 3000})
        self.assertEqual(resolve_short_link(SHORT, fetch=fetch), "")

    @override_settings(SHORT_LINK_TIMEOUT_SECONDS=1.5)
    def test_timeout_comes_from_settings_and_is_passed_to_fetch(self):
        fetch = fake_fetch({SHORT: RESOLVED})
        resolve_short_link(SHORT, fetch=fetch)
        self.assertEqual(fetch.calls[0][1], 1.5)

    def test_total_time_budget(self):
        def slow_fetch(url, timeout):
            slow_fetch.timeouts.append(timeout)
            time.sleep(0.15)
            return "https://goo.gl/maps/again"
        slow_fetch.timeouts = []

        started = time.monotonic()
        with self.assertLogs("outings.maps", level="WARNING") as logs:
            result = resolve_short_link(SHORT, fetch=slow_fetch, timeout=0.1, max_redirects=10)
        self.assertEqual(result, "")
        self.assertIn("ran out of time", logs.output[0])
        self.assertLess(time.monotonic() - started, 1.0)
        self.assertLessEqual(len(slow_fetch.timeouts), 3)  # budget = 2 x timeout
        self.assertTrue(all(t <= 0.1 for t in slow_fetch.timeouts))


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/redirect":
            self.send_response(302)
            self.send_header("Location", RESOLVED)
            self.end_headers()
        elif self.path == "/slow":
            time.sleep(2)
            self.send_response(200)
            self.end_headers()
        elif self.path == "/target":
            self.server.target_hits += 1
            self.send_response(200)
            self.end_headers()
        elif self.path == "/internal-redirect":
            self.send_response(301)
            self.send_header("Location", f"http://127.0.0.1:{self.server.server_port}/target")
            self.end_headers()
        else:
            self.send_response(404)
            self.end_headers()

    def log_message(self, *args):
        pass


class FetchRedirectTests(SimpleTestCase):
    """The real _fetch_redirect against a throwaway local server (no internet)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        cls.server.target_hits = 0
        cls.server.daemon_threads = True
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f"http://127.0.0.1:{cls.server.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        super().tearDownClass()

    def test_returns_location_without_following(self):
        self.assertEqual(maps._fetch_redirect(f"{self.base}/redirect", 2), RESOLVED)

    def test_does_not_follow_redirects(self):
        self.server.target_hits = 0
        location = maps._fetch_redirect(f"{self.base}/internal-redirect", 2)
        self.assertTrue(location.endswith("/target"))
        self.assertEqual(self.server.target_hits, 0)

    def test_strict_timeout(self):
        started = time.monotonic()
        with self.assertRaises(ShortLinkError):
            maps._fetch_redirect(f"{self.base}/slow", 0.3)
        self.assertLess(time.monotonic() - started, 1.5)

    def test_non_redirect_and_errors(self):
        self.assertEqual(maps._fetch_redirect(f"{self.base}/target", 2), "")
        with self.assertRaises(ShortLinkError):
            maps._fetch_redirect(f"{self.base}/missing", 2)
        with self.assertRaises(ShortLinkError):
            maps._fetch_redirect("http://127.0.0.1:9/closed-port", 1)


class ResolvedParsingTests(SimpleTestCase):
    def test_resolved_short_link_becomes_full_google_location(self):
        loc = parse_location(SHORT, resolved_url=RESOLVED)
        self.assertEqual(loc.kind, "google_maps")
        self.assertEqual(loc.short_link, SHORT)
        self.assertEqual(loc.label, "Ferry Building")
        self.assertEqual(loc.coordinates, "37.795528,-122.393668")
        self.assertIn("output=embed", loc.embed_url)

    def test_resolved_url_ignored_for_non_short_links(self):
        loc = parse_location("Ferry Building", resolved_url=RESOLVED)
        self.assertEqual(loc.kind, "place")

    def test_unresolved_short_link_has_no_preview(self):
        loc = parse_location(SHORT)
        self.assertEqual((loc.kind, loc.embed_url, loc.coordinates), ("short_link", "", ""))


class SaveTimeResolutionTests(MediaTestCase):
    def form_data(self, outing=None, **overrides):
        data = {
            "title": outing.title if outing else "Ferry picnic",
            "proposed_date": (outing.proposed_date if outing else future()).isoformat(),
            "visibility": Outing.PUBLIC,
            "location": SHORT,
        }
        data.update(overrides)
        return data

    def test_create_resolves_and_stores_target_and_coordinates(self):
        self.blocked_fetch.side_effect = None
        self.blocked_fetch.return_value = RESOLVED
        self.login(self.owner)
        response = self.client.post(reverse("outing_create"), self.form_data(), follow=True)

        outing = Outing.objects.get()
        self.assertEqual(outing.location, SHORT)  # what the user typed is kept
        self.assertEqual(outing.resolved_location_url, RESOLVED)
        self.assertEqual(outing.latitude, Decimal("37.795528"))
        self.assertEqual(outing.longitude, Decimal("-122.393668"))
        self.assertEqual(self.blocked_fetch.call_count, 1)
        self.assertEqual(self.blocked_fetch.call_args.args[0], SHORT)

        self.assertContains(response, "<iframe")
        self.assertContains(response, "Ferry Building")
        self.assertNotContains(response, "couldn't look up")

    def test_unresolvable_link_saves_with_warning(self):
        self.login(self.owner)  # network guard makes fetch fail
        response = self.client.post(reverse("outing_create"), self.form_data(), follow=True)
        outing = Outing.objects.get()
        self.assertEqual(outing.resolved_location_url, "")
        self.assertIsNone(outing.latitude)
        self.assertContains(response, "We couldn&#x27;t look up that short map link")
        self.assertNotContains(response, "<iframe")

    def test_unchanged_resolved_link_is_not_fetched_again(self):
        outing = self.make_outing(
            visibility=Outing.PUBLIC, location=SHORT, resolved_location_url=RESOLVED
        )
        self.login(self.owner)
        self.client.post(
            reverse("outing_update", args=[outing.public_id]), self.form_data(outing, title="Renamed")
        )
        self.blocked_fetch.assert_not_called()
        outing.refresh_from_db()
        self.assertEqual(outing.resolved_location_url, RESOLVED)

    def test_unchanged_unresolved_link_is_retried(self):
        outing = self.make_outing(visibility=Outing.PUBLIC, location=SHORT)
        self.blocked_fetch.side_effect = None
        self.blocked_fetch.return_value = RESOLVED
        self.login(self.owner)
        self.client.post(reverse("outing_update", args=[outing.public_id]), self.form_data(outing))
        outing.refresh_from_db()
        self.assertEqual(outing.resolved_location_url, RESOLVED)

    def test_changing_location_clears_old_resolution(self):
        outing = self.make_outing(
            visibility=Outing.PUBLIC, location=SHORT, resolved_location_url=RESOLVED,
            latitude=Decimal("37.795528"), longitude=Decimal("-122.393668"),
        )
        self.login(self.owner)
        self.client.post(
            reverse("outing_update", args=[outing.public_id]),
            self.form_data(outing, location="Golden Gate Park"),
        )
        outing.refresh_from_db()
        self.assertEqual(outing.resolved_location_url, "")
        self.assertIsNone(outing.latitude)

    @override_settings(SHORT_LINK_RESOLUTION_ENABLED=False)
    def test_resolution_can_be_disabled(self):
        outing = Outing(location=SHORT)
        self.assertEqual(outing.sync_location_data(), "skipped")
        self.blocked_fetch.assert_not_called()

    def test_sync_statuses(self):
        resolver = mock.Mock(return_value=RESOLVED)
        self.assertEqual(Outing(location="").sync_location_data(resolver=resolver), "empty")
        self.assertEqual(Outing(location="Park").sync_location_data(resolver=resolver), "parsed")
        self.assertEqual(Outing(location=SHORT).sync_location_data(resolver=resolver), "resolved")
        self.assertEqual(
            Outing(location=SHORT).sync_location_data(resolver=mock.Mock(return_value="")),
            "unresolved",
        )
        resolver.assert_called_once_with(SHORT)

    def test_management_command_resolves_existing_rows(self):
        from io import StringIO
        from django.core.management import call_command

        outing = self.make_outing(location=SHORT)
        self.blocked_fetch.side_effect = None
        self.blocked_fetch.return_value = RESOLVED

        out = StringIO()
        call_command("sync_outing_locations", stdout=out)  # offline by default
        outing.refresh_from_db()
        self.assertEqual(outing.resolved_location_url, "")
        self.blocked_fetch.assert_not_called()

        call_command("sync_outing_locations", "--resolve-short-links", stdout=out)
        outing.refresh_from_db()
        self.assertEqual(outing.resolved_location_url, RESOLVED)
        self.assertIn("resolved: 1", out.getvalue())
