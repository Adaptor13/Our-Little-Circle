"""iCalendar (.ics) export."""

from datetime import date, datetime, timezone
from decimal import Decimal

from django.test import SimpleTestCase
from django.urls import reverse

from outings.calendar import build_outing_ics, escape_text, fold_line, ics_filename
from outings.models import Outing

from .helpers import MediaTestCase, User


def unfold(text):
    """Undo RFC 5545 line folding and split into content lines."""
    return text.replace("\r\n ", "").split("\r\n")


def properties(text):
    """{"SUMMARY": "...", "DTSTART;VALUE=DATE": "..."} from the VEVENT."""
    result = {}
    for line in unfold(text):
        if ":" in line:
            name, value = line.split(":", 1)
            result.setdefault(name, value)
    return result


class IcsFormattingTests(SimpleTestCase):
    def test_escape_text(self):
        self.assertEqual(
            escape_text("a,b;c\\d\nline2\r\nline3"),
            "a\\,b\\;c\\\\d\\nline2\\nline3",
        )

    def test_fold_line_limits_octets_and_keeps_utf8_intact(self):
        line = "DESCRIPTION:" + "Café ☕ " * 40
        folded = fold_line(line)
        physical = folded.split("\r\n")
        self.assertGreater(len(physical), 1)
        for part in physical:
            self.assertLessEqual(len(part.encode("utf-8")), 75)
        for part in physical[1:]:
            self.assertTrue(part.startswith(" "))
        self.assertEqual(folded.replace("\r\n ", ""), line)

    def test_short_line_untouched(self):
        self.assertEqual(fold_line("SUMMARY:Hi"), "SUMMARY:Hi")


class BuildIcsTests(MediaTestCase):
    def build(self, outing, **kwargs):
        return build_outing_ics(
            outing,
            url=f"http://testserver{outing.get_absolute_url()}",
            host="testserver:8000",
            now=datetime(2026, 12, 5, 9, 30, tzinfo=timezone.utc),
            **kwargs,
        )

    def test_single_day_all_day_event(self):
        outing = self.make_outing(
            title="Picnic, with friends; bring snacks",
            description="Line one\nLine two",
            proposed_date=date(2027, 1, 15),
            location="Central Park Boathouse, New York",
            latitude=Decimal("40.775"), longitude=Decimal("-73.9693"),
        )
        text = self.build(outing)
        props = properties(text)

        self.assertTrue(text.startswith("BEGIN:VCALENDAR\r\n"))
        self.assertTrue(text.endswith("END:VCALENDAR\r\n"))
        self.assertNotIn("\n", text.replace("\r\n", ""))  # CRLF only
        for raw_line in text.split("\r\n"):
            self.assertLessEqual(len(raw_line.encode("utf-8")), 75)

        self.assertEqual(props["VERSION"], "2.0")
        self.assertEqual(props["PRODID"], "-//Our Little Circle//Outings//EN")
        self.assertEqual(props["UID"], f"outing-{outing.public_id}@testserver")
        self.assertEqual(props["DTSTAMP"], "20261205T093000Z")
        self.assertEqual(props["DTSTART;VALUE=DATE"], "20270115")
        self.assertEqual(props["DTEND;VALUE=DATE"], "20270116")  # exclusive end
        self.assertEqual(props["SUMMARY"], "Picnic\\, with friends\\; bring snacks")
        self.assertEqual(props["LOCATION"], "Central Park Boathouse\\, New York")
        self.assertEqual(props["GEO"], "40.775000;-73.969300")
        self.assertEqual(props["URL"], f"http://testserver{outing.get_absolute_url()}")
        self.assertEqual(props["CLASS"], "PRIVATE")

        description = props["DESCRIPTION"]
        self.assertIn("Line one\\nLine two", description)
        self.assertIn("Organized by owner", description)
        self.assertIn("Meeting place: Central Park Boathouse\\, New York", description)
        self.assertIn("Directions: https://www.google.com/maps/dir/?api=1", description)
        self.assertIn(f"Outing page: http://testserver{outing.get_absolute_url()}", description)

    def test_multi_day_event_ends_after_last_day(self):
        outing = self.make_outing(
            proposed_date=date(2027, 3, 1), end_date=date(2027, 3, 3), visibility=Outing.PUBLIC
        )
        props = properties(self.build(outing))
        self.assertEqual(props["DTSTART;VALUE=DATE"], "20270301")
        self.assertEqual(props["DTEND;VALUE=DATE"], "20270304")
        self.assertEqual(props["CLASS"], "PUBLIC")

    def test_google_link_location_uses_readable_label(self):
        outing = self.make_outing(
            location="https://www.google.com/maps/place/Eiffel+Tower/@48.85,2.29,17z/data=!3d48.858370!4d2.294481"
        )
        outing.sync_location_data()
        props = properties(self.build(outing))
        self.assertEqual(props["LOCATION"], "Eiffel Tower")
        self.assertEqual(props["GEO"], "48.858370;2.294481")

    def test_no_location_omits_location_and_geo(self):
        props = properties(self.build(self.make_outing()))
        self.assertNotIn("LOCATION", props)
        self.assertNotIn("GEO", props)

    def test_requires_a_date(self):
        with self.assertRaises(ValueError):
            self.build(self.make_outing(proposed_date=None))

    def test_filename(self):
        self.assertEqual(ics_filename(Outing(title="Beach Day!")), "beach-day.ics")
        self.assertEqual(ics_filename(Outing(title="☕☕")), "outing.ics")


class IcsViewTests(MediaTestCase):
    def url(self, outing):
        return reverse("outing_ics", args=[outing.public_id])

    def test_download_response(self):
        outing = self.make_outing(visibility=Outing.PUBLIC, title="Beach Day", location="Brighton Pier")
        response = self.client.get(self.url(outing))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "text/calendar; charset=utf-8")
        self.assertEqual(response["Content-Disposition"], 'attachment; filename="beach-day.ics"')
        self.assertIn("no-store", response["Cache-Control"])
        props = properties(response.content.decode("utf-8"))
        self.assertEqual(props["SUMMARY"], "Beach Day")
        self.assertEqual(props["LOCATION"], "Brighton Pier")
        self.assertEqual(props["URL"], f"http://testserver{outing.get_absolute_url()}")

    def test_private_outing_permissions(self):
        outing = self.make_outing(title="Secret")
        self.assertEqual(self.client.get(self.url(outing)).status_code, 404)
        self.login(self.stranger)
        self.assertEqual(self.client.get(self.url(outing)).status_code, 404)
        outing.invited_members.add(self.friend)
        self.login(self.friend)
        self.assertEqual(self.client.get(self.url(outing)).status_code, 200)

    def test_outing_without_date_404(self):
        outing = self.make_outing(visibility=Outing.PUBLIC, proposed_date=None)
        self.assertEqual(self.client.get(self.url(outing)).status_code, 404)

    def test_detail_page_links_to_ics(self):
        outing = self.make_outing(visibility=Outing.PUBLIC)
        response = self.client.get(reverse("outing_detail", args=[outing.public_id]))
        self.assertContains(response, f'href="{self.url(outing)}"')
        self.assertContains(response, "Add to calendar (.ics)")
