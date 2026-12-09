"""Meeting location: parsing, validation, rendering and create/edit flows."""

from html import unescape
from urllib.parse import parse_qs, urlsplit

from django.core.exceptions import ValidationError
from django.test import SimpleTestCase, override_settings
from django.urls import reverse

from outings.forms import OutingForm
from outings.maps import normalize_location, parse_location, validate_location
from outings.models import Outing

from .helpers import MediaTestCase, future

EIFFEL_PLACE_URL = (
    "https://www.google.com/maps/place/Eiffel+Tower/@48.8583701,2.2919064,17z/"
    "data=!3m1!4b1!4m6!3m5!1s0x47e66e2964e34e2d:0x8ddca9ee380ef7e0"
    "!8m2!3d48.8583701!4d2.2944813!16zL20vMDJqODE"
)


def query_of(url, param):
    return parse_qs(urlsplit(url).query)[param][0]


class ParseLocationTests(SimpleTestCase):
    def test_blank_is_none(self):
        self.assertIsNone(parse_location(""))
        self.assertIsNone(parse_location("   "))
        self.assertIsNone(parse_location(None))

    def test_place_name(self):
        loc = parse_location("Central Park Boathouse, New York")
        self.assertEqual(loc.kind, "place")
        self.assertEqual(loc.label, "Central Park Boathouse, New York")
        self.assertEqual(loc.query, "Central Park Boathouse, New York")
        self.assertFalse(loc.is_link)

    def test_plain_coordinates(self):
        loc = parse_location(" 48.8584 , 2.2945 ")
        self.assertEqual(loc.kind, "coordinates")
        self.assertEqual(loc.query, "48.8584,2.2945")
        self.assertEqual(loc.label, "48.8584, 2.2945")
        self.assertTrue(loc.has_coordinates)

    def test_out_of_range_coordinates_are_just_text(self):
        loc = parse_location("95.0, 200.0")
        self.assertEqual(loc.kind, "place")

    def test_google_place_url_prefers_exact_pin(self):
        loc = parse_location(EIFFEL_PLACE_URL)
        self.assertEqual(loc.kind, "google_maps")
        self.assertEqual(loc.label, "Eiffel Tower")
        self.assertEqual(loc.query, "48.85837,2.294481")
        self.assertEqual(loc.open_url, EIFFEL_PLACE_URL)  # keep the user's link

    def test_google_place_url_without_pin_uses_name(self):
        loc = parse_location("https://www.google.co.uk/maps/place/Big+Ben/")
        self.assertEqual(loc.kind, "google_maps")
        self.assertEqual(loc.query, "Big Ben")

    def test_google_query_parameter_styles(self):
        cases = {
            "https://www.google.com/maps/search/?api=1&query=Louvre+Museum": "Louvre Museum",
            "https://maps.google.com/?q=Golden+Gate+Bridge": "Golden Gate Bridge",
            "https://www.google.com/maps?q=Sydney+Opera+House": "Sydney Opera House",
            "https://www.google.com/maps/dir/?api=1&destination=Union+Station": "Union Station",
            "https://www.google.com/maps/search/coffee+near+Shibuya/": "coffee near Shibuya",
        }
        for url, expected in cases.items():
            with self.subTest(url=url):
                loc = parse_location(url)
                self.assertEqual(loc.kind, "google_maps")
                self.assertEqual(loc.query, expected)

    def test_google_dir_path_uses_destination(self):
        loc = parse_location(
            "https://www.google.com/maps/dir/Home/Big+Ben,+London/@51.5,-0.12,13z/data=!4m5"
        )
        self.assertEqual(loc.query, "Big Ben, London")

    def test_google_viewport_only(self):
        loc = parse_location("https://www.google.com/maps/@51.5007,-0.1246,15z")
        self.assertEqual(loc.query, "51.5007,-0.1246")
        self.assertEqual(loc.label, "51.5007, -0.1246")

    def test_short_share_link_has_no_preview_but_opens(self):
        loc = parse_location("https://maps.app.goo.gl/AbCdEf123")
        self.assertEqual(loc.kind, "short_link")
        self.assertEqual(loc.embed_url, "")
        self.assertEqual(loc.open_url, "https://maps.app.goo.gl/AbCdEf123")
        self.assertEqual(loc.directions_url, "https://maps.app.goo.gl/AbCdEf123")
        self.assertEqual(loc.apple_maps_url, "")

    def test_legacy_goo_gl_maps_link(self):
        self.assertEqual(parse_location("https://goo.gl/maps/xyz").kind, "short_link")

    def test_google_search_page_is_not_a_maps_link(self):
        loc = parse_location("https://www.google.com/search?q=pizza")
        self.assertEqual(loc.kind, "link")

    def test_apple_maps_and_openstreetmap_links(self):
        apple = parse_location("https://maps.apple.com/?q=Coit+Tower&ll=37.8024,-122.4058")
        self.assertEqual((apple.kind, apple.query), ("link", "Coit Tower"))
        self.assertEqual(apple.external_link, apple.link)

        osm = parse_location("https://www.openstreetmap.org/?mlat=48.8584&mlon=2.2945")
        self.assertEqual(osm.query, "48.8584,2.2945")
        osm_hash = parse_location("https://www.openstreetmap.org/#map=17/48.8584/2.2945")
        self.assertEqual(osm_hash.query, "48.8584,2.2945")

    def test_other_website_link(self):
        loc = parse_location("https://www.thevenue.com/visit")
        self.assertEqual(loc.kind, "link")
        self.assertEqual(loc.label, "www.thevenue.com")
        self.assertEqual(loc.embed_url, "")
        self.assertEqual(loc.directions_url, "")
        self.assertEqual(loc.open_url, "")
        self.assertEqual(loc.external_link, "https://www.thevenue.com/visit")

    def test_geo_uris(self):
        coords = parse_location("geo:37.786971,-122.399677")
        self.assertEqual((coords.kind, coords.query), ("coordinates", "37.786971,-122.399677"))
        search = parse_location("geo:0,0?q=Ferry+Building")
        self.assertEqual((search.kind, search.query), ("place", "Ferry Building"))

    def test_unsafe_scheme_never_becomes_a_link(self):
        loc = parse_location("javascript:alert(1)")
        self.assertEqual(loc.kind, "place")
        self.assertEqual(loc.link, "")
        self.assertTrue(loc.open_url.startswith("https://www.google.com/maps/"))
        self.assertTrue(loc.directions_url.startswith("https://www.google.com/maps/"))


class MapUrlBuildingTests(SimpleTestCase):
    def test_embed_url_without_key_uses_keyless_endpoint(self):
        loc = parse_location("Café Central, Wien")
        url = loc.embed_url
        self.assertTrue(url.startswith("https://www.google.com/maps?"))
        self.assertEqual(query_of(url, "q"), "Café Central, Wien")
        self.assertEqual(query_of(url, "output"), "embed")

    @override_settings(GOOGLE_MAPS_EMBED_API_KEY="test-key-123")
    def test_embed_url_with_key_uses_embed_api(self):
        url = parse_location("Eiffel Tower").embed_url
        self.assertTrue(url.startswith("https://www.google.com/maps/embed/v1/place?"))
        self.assertEqual(query_of(url, "key"), "test-key-123")
        self.assertEqual(query_of(url, "q"), "Eiffel Tower")

    def test_directions_url_uses_google_maps_urls_api(self):
        url = parse_location("Union Station & Café, LA").directions_url
        self.assertTrue(url.startswith("https://www.google.com/maps/dir/?"))
        self.assertEqual(query_of(url, "api"), "1")
        self.assertEqual(query_of(url, "destination"), "Union Station & Café, LA")
        self.assertNotIn("origin", parse_qs(urlsplit(url).query))  # = current GPS

    def test_open_url_for_text_is_search(self):
        url = parse_location("Louvre").open_url
        self.assertTrue(url.startswith("https://www.google.com/maps/search/?"))
        self.assertEqual(query_of(url, "query"), "Louvre")

    def test_apple_maps_directions(self):
        url = parse_location("48.8584, 2.2945").apple_maps_url
        self.assertEqual(query_of(url, "daddr"), "48.8584,2.2945")


class LocationValidationTests(SimpleTestCase):
    def assertInvalid(self, value, fragment):
        with self.assertRaises(ValidationError) as ctx:
            validate_location(value)
        self.assertIn(fragment, ctx.exception.messages[0])

    def test_valid_values(self):
        for value in [
            "",
            "Central Park",
            "Room 5: Library",
            "48.8584, 2.2945",
            EIFFEL_PLACE_URL,
            "https://maps.app.goo.gl/AbCdEf123",
            "http://example.com/where",
            "geo:37.78,-122.39",
        ]:
            with self.subTest(value=value):
                validate_location(value)

    def test_rejects_unsafe_or_unknown_schemes(self):
        for value in ["javascript:alert(1)", "data:text/html,hi", "ftp://x.com/a"]:
            with self.subTest(value=value):
                self.assertInvalid(value, "Only web links")

    def test_rejects_broken_links(self):
        self.assertInvalid("https://", "valid link")
        self.assertInvalid("https://exa mple.com", "can't contain spaces")

    def test_rejects_unusable_geo(self):
        self.assertInvalid("geo:0,0", "no usable coordinates")

    def test_rejects_punctuation_only_and_line_breaks(self):
        self.assertInvalid("!!!", "Enter a place")
        self.assertInvalid("Line one\nLine two", "line breaks")

    def test_rejects_too_long(self):
        self.assertInvalid("a" * 501, "under 500")

    def test_normalize(self):
        self.assertEqual(normalize_location("  Cafe   Luna \n Rome "), "Cafe Luna Rome")
        self.assertEqual(
            normalize_location("www.google.com/maps/place/Foo"),
            "https://www.google.com/maps/place/Foo",
        )
        self.assertEqual(
            normalize_location("maps.app.goo.gl/abc"), "https://maps.app.goo.gl/abc"
        )
        self.assertEqual(normalize_location("Central Park"), "Central Park")


def outing_form_data(**overrides):
    data = {
        "title": "Picnic",
        "proposed_date": future().isoformat(),
        "visibility": Outing.PRIVATE,
        "location": "",
    }
    data.update(overrides)
    return data


class OutingFormLocationTests(MediaTestCase):
    def test_location_is_optional(self):
        form = OutingForm(outing_form_data())
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data["location"], "")

    def test_location_is_normalised(self):
        form = OutingForm(outing_form_data(location="  www.google.com/maps/place/Foo "))
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(
            form.cleaned_data["location"], "https://www.google.com/maps/place/Foo"
        )

    def test_unsafe_link_rejected(self):
        form = OutingForm(outing_form_data(location="javascript:alert(document.cookie)"))
        self.assertFalse(form.is_valid())
        self.assertIn("location", form.errors)

    def test_model_validator_applies_outside_the_form(self):
        outing = self.make_outing(location="javascript:alert(1)")
        with self.assertRaises(ValidationError):
            outing.full_clean()


class LocationViewTests(MediaTestCase):
    def detail(self, outing):
        return self.client.get(reverse("outing_detail", args=[outing.public_id]))

    def test_create_and_edit_save_location(self):
        self.login(self.owner)
        self.client.post(
            reverse("outing_create"),
            outing_form_data(location="Eiffel Tower, Paris"),
        )
        outing = Outing.objects.get()
        self.assertEqual(outing.location, "Eiffel Tower, Paris")

        self.client.post(
            reverse("outing_update", args=[outing.public_id]),
            outing_form_data(
                title=outing.title,
                proposed_date=outing.proposed_date.isoformat(),
                location=EIFFEL_PLACE_URL,
            ),
        )
        outing.refresh_from_db()
        self.assertEqual(outing.location, EIFFEL_PLACE_URL)

        self.client.post(
            reverse("outing_update", args=[outing.public_id]),
            outing_form_data(
                title=outing.title,
                proposed_date=outing.proposed_date.isoformat(),
                location="",
            ),
        )
        outing.refresh_from_db()
        self.assertEqual(outing.location, "")

    def test_success_message_text_is_not_mojibake(self):
        # Regression: views.py was once re-saved with the wrong encoding,
        # turning “ ” into â€œ â€.
        self.login(self.owner)
        response = self.client.post(
            reverse("outing_create"), outing_form_data(location="Pier 39"), follow=True
        )
        self.assertContains(response, "“Picnic” has been created.")
        self.assertNotContains(response, "â€")

    def test_invalid_location_shows_error_and_saves_nothing(self):
        self.login(self.owner)
        response = self.client.post(
            reverse("outing_create"), outing_form_data(location="javascript:alert(1)")
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Only web links")
        self.assertFalse(Outing.objects.exists())

    def test_form_shows_location_input(self):
        self.login(self.owner)
        response = self.client.get(reverse("outing_create"))
        self.assertContains(response, 'name="location"')
        self.assertContains(response, "Meeting place")

    def test_detail_renders_map_and_buttons_for_place_name(self):
        outing = self.make_outing(visibility=Outing.PUBLIC, location="Central Park & Zoo, NYC")
        response = self.detail(outing)
        html = response.content.decode()

        self.assertContains(response, 'id="meeting-place"')
        self.assertContains(response, "Central Park &amp; Zoo, NYC")
        self.assertContains(response, "<iframe")
        self.assertContains(response, 'loading="lazy"')
        loc = outing.map_location
        # URLs are HTML-escaped in attributes (& -> &amp;) and decode back exactly.
        self.assertIn(f'src="{loc.embed_url.replace("&", "&amp;")}"', html)
        self.assertIn(f'href="{loc.directions_url.replace("&", "&amp;")}"', html)
        self.assertIn(f'href="{loc.open_url.replace("&", "&amp;")}"', html)
        self.assertContains(response, "Get directions")
        self.assertContains(response, "Open in Google Maps")
        self.assertContains(response, "Apple Maps")
        self.assertContains(response, 'rel="noopener noreferrer"')

    def test_detail_for_google_link_keeps_link_and_embeds_pin(self):
        outing = self.make_outing(visibility=Outing.PUBLIC, location=EIFFEL_PLACE_URL)
        response = self.detail(outing)
        html = unescape(response.content.decode())
        self.assertIn(f'href="{EIFFEL_PLACE_URL}"', html)
        self.assertIn("q=48.85837%2C2.294481", html)
        self.assertIn("Eiffel Tower", html)

    def test_detail_for_short_link_has_buttons_but_no_iframe(self):
        outing = self.make_outing(
            visibility=Outing.PUBLIC, location="https://maps.app.goo.gl/AbCdEf123"
        )
        response = self.detail(outing)
        self.assertNotContains(response, "<iframe")
        self.assertContains(response, "couldn't look up this short share link")
        self.assertContains(response, 'href="https://maps.app.goo.gl/AbCdEf123"', count=2)

    def test_detail_for_venue_website_shows_link_only(self):
        outing = self.make_outing(
            visibility=Outing.PUBLIC, location="https://www.thevenue.com/visit"
        )
        response = self.detail(outing)
        self.assertNotContains(response, "<iframe")
        self.assertNotContains(response, "Get directions")
        self.assertContains(response, "Open location link")

    def test_no_section_without_location(self):
        outing = self.make_outing(visibility=Outing.PUBLIC)
        response = self.detail(outing)
        self.assertNotContains(response, 'id="meeting-place"')
        self.assertNotContains(response, "<iframe")

    def test_location_text_is_escaped(self):
        outing = self.make_outing(
            visibility=Outing.PUBLIC, location='<script>alert("x")</script> Park'
        )
        response = self.detail(outing)
        self.assertNotContains(response, '<script>alert("x")</script>')
        self.assertContains(response, "&lt;script&gt;")

    def test_unsafe_scheme_stored_via_admin_is_not_linked(self):
        outing = self.make_outing(visibility=Outing.PUBLIC, location="javascript:alert(1)")
        response = self.detail(outing)
        self.assertNotContains(response, 'href="javascript:')
        self.assertNotContains(response, 'src="javascript:')

    def test_private_location_hidden_from_strangers(self):
        outing = self.make_outing(location="Secret Garden")
        self.login(self.stranger)
        self.assertEqual(self.detail(outing).status_code, 404)
        response = self.client.get(reverse("outing_list"))
        self.assertNotContains(response, "Secret Garden")

    def test_list_card_and_preview_show_location(self):
        self.make_outing(visibility=Outing.PUBLIC, location="Brighton Pier")
        response = self.client.get(reverse("outing_list"))
        self.assertContains(response, 'data-testid="card-location"')
        self.assertContains(response, "Brighton Pier")
        self.assertContains(response, "Meeting place:")
