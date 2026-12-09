"""Optional geocoding of typed place names (outings/geocoding.py)."""

import json
import threading
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, HTTPServer
from io import StringIO
from unittest import mock

from django.core.management import call_command
from django.test import SimpleTestCase, override_settings
from django.urls import reverse

from outings import geocoding
from outings.geocoding import GeocodingError, geocode
from outings.models import Outing

from .helpers import MediaTestCase, future

ON = override_settings(GEOCODING_ENABLED=True, GEOCODING_URL="https://geo.example/search")
NOMINATIM_HIT = [{"lat": "50.8197675", "lon": "-0.1366981", "display_name": "Brighton Pier"}]


@ON
class GeocodeFunctionTests(SimpleTestCase):
    def test_returns_rounded_decimals_and_sends_query(self):
        fetch = mock.Mock(return_value=NOMINATIM_HIT)
        self.assertEqual(
            geocode("  Brighton   Pier ", fetch=fetch),
            (Decimal("50.819768"), Decimal("-0.136698")),
        )
        url, timeout, user_agent = fetch.call_args.args
        self.assertTrue(url.startswith("https://geo.example/search?q=Brighton+Pier&"))
        self.assertIn("limit=1", url)
        self.assertTrue(user_agent)

    def test_disabled_makes_no_request(self):
        fetch = mock.Mock()
        with override_settings(GEOCODING_ENABLED=False):
            self.assertIsNone(geocode("Brighton", fetch=fetch))
        fetch.assert_not_called()

    def test_refuses_non_https_url(self):
        fetch = mock.Mock()
        with override_settings(GEOCODING_URL="http://geo.example/search"):
            self.assertIsNone(geocode("Brighton", fetch=fetch))
        fetch.assert_not_called()

    def test_blank_query_makes_no_request(self):
        fetch = mock.Mock()
        self.assertIsNone(geocode("   ", fetch=fetch))
        fetch.assert_not_called()

    def test_bad_or_empty_results_return_none(self):
        for payload in ([], {}, [{"lat": "x", "lon": "1"}], [{"lat": "91", "lon": "0"}],
                        [{"lat": "1", "lon": "181"}], ["nope"], [{"lat": "NaN", "lon": "0"}]):
            with self.subTest(payload=payload):
                self.assertIsNone(geocode("Somewhere", fetch=mock.Mock(return_value=payload)))

    def test_errors_return_none(self):
        fetch = mock.Mock(side_effect=GeocodingError("boom"))
        self.assertIsNone(geocode("Somewhere", fetch=fetch))


class FetchJsonTests(SimpleTestCase):
    """The real fetcher, against a throwaway local server (no internet)."""

    def serve(self, body, status=200):
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                self.server.seen_agent = self.headers.get("User-Agent")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        server = HTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server, f"http://127.0.0.1:{server.server_port}/search"

    def test_reads_json_and_sends_user_agent(self):
        server, url = self.serve(json.dumps(NOMINATIM_HIT).encode())
        self.assertEqual(geocoding._fetch_json(url, 2, "UA-Test/1"), NOMINATIM_HIT)
        self.assertEqual(server.seen_agent, "UA-Test/1")

    def test_http_error_and_bad_json_raise(self):
        _, url = self.serve(b"{}", status=503)
        with self.assertRaises(GeocodingError):
            geocoding._fetch_json(url, 2, "UA")
        _, url = self.serve(b"not json")
        with self.assertRaises(GeocodingError):
            geocoding._fetch_json(url, 2, "UA")

    def test_oversized_response_is_rejected(self):
        _, url = self.serve(b"[" + b" " * (geocoding.MAX_RESPONSE_BYTES + 10) + b"]")
        with self.assertRaises(GeocodingError):
            geocoding._fetch_json(url, 2, "UA")


class GeocodingSyncTests(MediaTestCase):
    def test_place_name_gets_geocoded_coordinates(self):
        outing = Outing(title="x", owner=self.owner, location="Brighton Pier")
        with ON:
            status = outing.sync_location_data(geocoder=lambda q: (Decimal("50.8"), Decimal("-0.1")))
        self.assertEqual(status, "geocoded")
        self.assertEqual(outing.coordinates_source, Outing.COORDS_GEOCODED)
        self.assertEqual(outing.latitude, Decimal("50.8"))

    def test_not_found_and_disabled(self):
        outing = Outing(title="x", owner=self.owner, location="Nowhere-ville")
        with ON:
            self.assertEqual(outing.sync_location_data(geocoder=lambda q: None), "not_found")
        self.assertEqual(outing.sync_location_data(geocoder=lambda q: 1 / 0), "parsed")
        self.assertIsNone(outing.latitude)

    def test_coordinates_in_text_are_never_geocoded(self):
        outing = Outing(title="x", owner=self.owner, location="48.8584, 2.2945")
        geocoder = mock.Mock()
        with ON:
            outing.sync_location_data(geocoder=geocoder)
        geocoder.assert_not_called()
        self.assertEqual(outing.coordinates_source, Outing.COORDS_PARSED)

    @ON
    def test_form_save_geocodes_and_map_marks_it_approximate(self):
        self.blocked_geocode.side_effect = None
        self.blocked_geocode.return_value = NOMINATIM_HIT
        self.login(self.owner)
        self.client.post(reverse("outing_create"), {
            "title": "Pier walk", "proposed_date": future().isoformat(),
            "location": "Brighton Pier", "visibility": Outing.PUBLIC,
        })
        outing = Outing.objects.get(title="Pier walk")
        self.assertEqual(outing.latitude, Decimal("50.819768"))
        self.assertEqual(self.blocked_geocode.call_count, 1)

        points = self.client.get(reverse("outing_map")).context["points"]
        self.assertEqual([p["approximate"] for p in points], [True])

    @ON
    def test_unfound_place_warns_but_saves(self):
        self.login(self.owner)
        response = self.client.post(reverse("outing_create"), {
            "title": "Mystery", "proposed_date": future().isoformat(),
            "location": "Somewhere odd", "visibility": Outing.PRIVATE,
        }, follow=True)
        self.assertContains(response, "couldn&#x27;t find that place on the map")
        self.assertTrue(Outing.objects.filter(title="Mystery").exists())

    @ON
    def test_editing_other_fields_does_not_geocode_again(self):
        outing = self.make_outing(location="Brighton Pier")
        self.login(self.owner)
        self.client.post(reverse("outing_update", args=[outing.public_id]), {
            "title": "Renamed", "proposed_date": outing.proposed_date.isoformat(),
            "location": "Brighton Pier", "visibility": Outing.PRIVATE,
        })
        self.blocked_geocode.assert_not_called()


class SyncCommandGeocodeTests(MediaTestCase):
    def run_command(self, *args):
        out, err = StringIO(), StringIO()
        with mock.patch("outings.management.commands.sync_outing_locations.time.sleep"):
            call_command("sync_outing_locations", *args, stdout=out, stderr=err)
        return out.getvalue(), err.getvalue()

    def test_offline_pass_keeps_geocoded_coordinates(self):
        outing = self.make_outing(
            location="Brighton Pier", latitude=Decimal("50.8"), longitude=Decimal("-0.1"),
            coordinates_source=Outing.COORDS_GEOCODED,
        )
        out, _ = self.run_command()
        outing.refresh_from_db()
        self.assertEqual(outing.latitude, Decimal("50.8"))
        self.assertIn("kept geocoded: 1", out)

    def test_geocode_flag_needs_setting(self):
        self.make_outing(location="Brighton Pier")
        _, err = self.run_command("--geocode")
        self.assertIn("GEOCODING_ENABLED", err)

    @ON
    def test_geocode_flag_backfills(self):
        self.blocked_geocode.side_effect = None
        self.blocked_geocode.return_value = NOMINATIM_HIT
        outing = self.make_outing(location="Brighton Pier")
        out, _ = self.run_command("--geocode")
        outing.refresh_from_db()
        self.assertEqual(outing.coordinates_source, Outing.COORDS_GEOCODED)
        self.assertIn("geocoded: 1", out)
