"""Stored coordinates and the upcoming-outings map."""

from datetime import date, timedelta
from decimal import Decimal

from django.test import SimpleTestCase
from django.urls import reverse

from outings.maps import parse_location
from outings.models import Outing

from .helpers import MediaTestCase, future

EIFFEL = (
    "https://www.google.com/maps/place/Eiffel+Tower/@48.8583701,2.2919064,17z/"
    "data=!3m1!4b1!8m2!3d48.8583701!4d2.2944813"
)


class CoordinateExtractionTests(SimpleTestCase):
    def test_coordinates_per_input_type(self):
        cases = {
            "48.8584, 2.2945": "48.8584,2.2945",
            "geo:37.786971,-122.399677": "37.786971,-122.399677",
            EIFFEL: "48.85837,2.294481",                                     # exact pin
            "https://www.google.com/maps/place/Big+Ben/@51.5007,-0.1246,17z": "51.5007,-0.1246",  # viewport
            "https://www.google.com/maps/@40.7,-74.0,12z": "40.7,-74",
            "https://maps.google.com/?q=Pier+39&ll=37.8087,-122.4098": "37.8087,-122.4098",
            "https://maps.apple.com/?q=Coit+Tower&ll=37.8024,-122.4058": "37.8024,-122.4058",
            "https://www.openstreetmap.org/?mlat=48.8584&mlon=2.2945": "48.8584,2.2945",
        }
        for value, expected in cases.items():
            with self.subTest(value=value):
                self.assertEqual(parse_location(value).coordinates, expected)

    def test_no_coordinates_for_names_and_plain_links(self):
        for value in [
            "Central Park",
            "https://www.google.com/maps/place/Big+Ben/",
            "https://maps.app.goo.gl/AbC",
            "https://www.thevenue.com/visit",
        ]:
            with self.subTest(value=value):
                loc = parse_location(value)
                self.assertEqual(loc.coordinates, "")
                self.assertIsNone(loc.latitude)

    def test_latitude_longitude_floats(self):
        loc = parse_location("-33.8568, 151.2153")
        self.assertEqual((loc.latitude, loc.longitude), (-33.8568, 151.2153))


class CoordinateStorageTests(MediaTestCase):
    def test_form_save_stores_coordinates(self):
        self.login(self.owner)
        self.client.post(
            reverse("outing_create"),
            {
                "title": "Tower picnic",
                "proposed_date": future().isoformat(),
                "visibility": Outing.PUBLIC,
                "location": EIFFEL,
            },
        )
        outing = Outing.objects.get()
        self.assertEqual(outing.latitude, Decimal("48.858370"))
        self.assertEqual(outing.longitude, Decimal("2.294481"))
        self.assertTrue(outing.has_coordinates)

    def test_geolocation_style_value_is_stored(self):
        # What the "Use my current location" button writes into the field.
        self.login(self.owner)
        self.client.post(
            reverse("outing_create"),
            {
                "title": "Here",
                "proposed_date": future().isoformat(),
                "visibility": Outing.PRIVATE,
                "location": "51.507351, -0.127758",
            },
        )
        outing = Outing.objects.get()
        self.assertEqual((outing.latitude, outing.longitude), (Decimal("51.507351"), Decimal("-0.127758")))

    def test_place_name_has_no_coordinates_and_clearing_resets(self):
        outing = self.make_outing(location="48.8584, 2.2945")
        outing.sync_location_data()
        self.assertTrue(outing.has_coordinates)
        outing.location = "Somewhere nice"
        outing.sync_location_data()
        self.assertFalse(outing.has_coordinates)

    def test_form_shows_current_location_button(self):
        self.login(self.owner)
        response = self.client.get(reverse("outing_create"))
        self.assertContains(response, 'id="use-current-location"')
        self.assertContains(response, "navigator.geolocation")
        self.assertContains(response, 'id="location-geo-status"')


class UpcomingQuerysetTests(MediaTestCase):
    def test_upcoming_uses_end_date_when_present(self):
        today = date(2026, 12, 5)
        past = self.make_outing(title="Past", proposed_date=today - timedelta(days=3))
        ongoing = self.make_outing(
            title="Ongoing", proposed_date=today - timedelta(days=2), end_date=today
        )
        future_one = self.make_outing(title="Future", proposed_date=today + timedelta(days=1))
        undated = self.make_outing(title="Undated", proposed_date=None)
        upcoming = set(Outing.objects.upcoming(today))
        self.assertEqual(upcoming, {ongoing, future_one})
        self.assertNotIn(past, upcoming)
        self.assertNotIn(undated, upcoming)


class OutingMapViewTests(MediaTestCase):
    def setUp(self):
        coords = {"latitude": Decimal("48.8584"), "longitude": Decimal("2.2945")}
        self.public = self.make_outing(
            title="Public <b>picnic</b>", visibility=Outing.PUBLIC, location="48.8584, 2.2945", **coords
        )
        self.private = self.make_outing(title="Private dinner", location="48.8584, 2.2945", **coords)
        self.others_private = self.make_outing(
            owner=self.friend, title="Friend secret", location="1, 1",
            latitude=Decimal("1"), longitude=Decimal("1"),
        )
        self.past = self.make_outing(
            title="Old trip", visibility=Outing.PUBLIC,
            proposed_date=date.today() - timedelta(days=30),
            location="2, 2", latitude=Decimal("2"), longitude=Decimal("2"),
        )
        self.unmapped = self.make_outing(title="Somewhere TBD", visibility=Outing.PUBLIC, location="The usual pub")

    def test_anonymous_sees_public_upcoming_with_coordinates_only(self):
        response = self.client.get(reverse("outing_map"))
        titles = [p["title"] for p in response.context["points"]]
        self.assertEqual(titles, ["Public <b>picnic</b>"])
        self.assertEqual(response.context["unmapped_count"], 1)

    def test_owner_also_sees_own_private(self):
        self.login(self.owner)
        response = self.client.get(reverse("outing_map"))
        titles = {p["title"] for p in response.context["points"]}
        self.assertEqual(titles, {"Public <b>picnic</b>", "Private dinner"})

    def test_invited_member_sees_that_private_outing(self):
        self.others_private.invited_members.add(self.stranger)
        self.login(self.stranger)
        titles = {p["title"] for p in self.client.get(reverse("outing_map")).context["points"]}
        self.assertIn("Friend secret", titles)
        self.assertNotIn("Private dinner", titles)

    def test_point_payload(self):
        response = self.client.get(reverse("outing_map"))
        point = response.context["points"][0]
        self.assertEqual(point["lat"], 48.8584)
        self.assertEqual(point["lng"], 2.2945)
        self.assertEqual(point["url"], reverse("outing_detail", args=[self.public.public_id]))
        self.assertTrue(point["directions_url"].startswith("https://www.google.com/maps/dir/?api=1"))
        self.assertEqual(point["place"], "48.8584, 2.2945")

    def test_json_is_embedded_safely(self):
        response = self.client.get(reverse("outing_map"))
        html = response.content.decode()
        self.assertIn('id="outing-map-points"', html)
        self.assertNotIn("<b>picnic</b>", html)  # escaped in both list and JSON
        self.assertIn("\\u003Cb\\u003Epicnic", html)
        self.assertIn("leaflet@1.9.4", html)
        # Regression: without a referrer OSM answers every tile with
        # "403 Access blocked" (the site default policy is same-origin).
        self.assertIn('referrerPolicy: "strict-origin-when-cross-origin"', html)

    def test_empty_state(self):
        Outing.objects.update(latitude=None, longitude=None)
        response = self.client.get(reverse("outing_map"))
        self.assertContains(response, "No upcoming outings with map coordinates yet")
        self.assertNotContains(response, "leaflet.js")

    def test_nav_links_to_map(self):
        self.assertContains(self.client.get(reverse("outing_list")), f'href="{reverse("outing_map")}"')
