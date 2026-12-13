"""Outing list search and filters (OutingFilterForm + OutingQuerySet helpers)."""

from datetime import date, timedelta

from django.urls import reverse
from django.utils import timezone

from outings.models import Activity, Outing

from .helpers import MediaTestCase, future


class SearchFilterTests(MediaTestCase):
    def setUp(self):
        self.beach = self.make_outing(
            title="Beach day", visibility=Outing.PUBLIC, location="Brighton Pier",
            proposed_date=future(10),
        )
        self.museum = self.make_outing(
            title="Museum trip", visibility=Outing.PUBLIC, location="London",
            description="Dinosaurs!", proposed_date=future(30), end_date=future(32),
            status=Outing.CONFIRMED,
        )
        Activity.objects.create(outing=self.museum, name="Kayaking on the Thames")
        self.secret = self.make_outing(title="Secret beach", location="Brighton cove")

    def titles(self, **params):
        response = self.client.get(reverse("outing_list"), params)
        self.assertEqual(response.status_code, 200)
        return {outing.title for outing in response.context["outings"]}

    def test_no_filters_lists_visible_outings(self):
        self.assertEqual(self.titles(), {"Beach day", "Museum trip"})

    def test_text_search_matches_title_description_place_and_activity(self):
        self.assertEqual(self.titles(q="beach"), {"Beach day"})
        self.assertEqual(self.titles(q="dinosaur"), {"Museum trip"})
        self.assertEqual(self.titles(q="pier"), {"Beach day"})
        self.assertEqual(self.titles(q="kayak"), {"Museum trip"})

    def test_search_never_reveals_private_outings(self):
        self.assertEqual(self.titles(q="secret"), set())
        self.login(self.owner)
        self.assertEqual(self.titles(q="secret"), {"Secret beach"})

    def test_place_and_activity_filters(self):
        self.assertEqual(self.titles(place="brighton"), {"Beach day"})
        self.assertEqual(self.titles(activity="kayak"), {"Museum trip"})
        self.assertEqual(self.titles(activity="nothing-like-this"), set())

    def test_date_range_uses_overlap_with_multi_day_outings(self):
        self.assertEqual(self.titles(date_from=future(31).isoformat()), {"Museum trip"})
        self.assertEqual(self.titles(date_to=future(15).isoformat()), {"Beach day"})
        self.assertEqual(
            self.titles(date_from=future(5).isoformat(), date_to=future(30).isoformat()),
            {"Beach day", "Museum trip"},
        )

    def test_status_filter(self):
        self.login(self.owner)
        self.assertEqual(self.titles(visibility="mine", status=Outing.CONFIRMED), {"Museum trip"})

    def test_invalid_values_are_ignored_not_errors(self):
        self.assertEqual(self.titles(date_from="not-a-date", status="bogus", visibility="x"),
                         {"Beach day", "Museum trip"})

    def test_reversed_date_range_ignores_end(self):
        titles = self.titles(date_from=future(20).isoformat(), date_to=future(1).isoformat())
        self.assertEqual(titles, {"Museum trip"})

    def test_archived_hidden_and_filterable_on_my_outings(self):
        self.beach.archived_at = timezone.now()
        self.beach.save()
        self.assertEqual(self.titles(), {"Museum trip"})
        for show in ("archived", "all"):  # only My outings has this filter
            self.assertEqual(self.titles(show=show), {"Museum trip"})
        self.login(self.owner)
        self.assertEqual(self.titles(visibility="mine", show="archived"), {"Beach day"})

    def test_filters_combine_with_visibility(self):
        self.login(self.owner)
        self.assertEqual(self.titles(q="beach", visibility="private"), {"Secret beach"})
        self.assertEqual(self.titles(q="beach", visibility="mine"), {"Beach day", "Secret beach"})

    def test_empty_result_offers_to_clear_filters(self):
        response = self.client.get(reverse("outing_list"), {"q": "zzz"})
        self.assertContains(response, "No outings match these filters.")

    def test_advanced_panel_opens_when_used(self):
        response = self.client.get(reverse("outing_list"), {"place": "x"})
        self.assertTrue(response.context["show_advanced_filters"])
        response = self.client.get(reverse("outing_list"), {"q": "x"})
        self.assertFalse(response.context["show_advanced_filters"])


class QuerySetHelperTests(MediaTestCase):
    def test_past_and_upcoming_are_complementary(self):
        today = date.today()
        old = self.make_outing(title="Old", proposed_date=today - timedelta(days=3))
        ongoing = self.make_outing(
            title="Ongoing", proposed_date=today - timedelta(days=1), end_date=today
        )
        self.assertEqual(list(Outing.objects.past()), [old])
        self.assertEqual(list(Outing.objects.upcoming()), [ongoing])

    def test_search_with_blank_text_is_a_no_op(self):
        self.make_outing()
        self.assertEqual(Outing.objects.search("  ").count(), 1)
