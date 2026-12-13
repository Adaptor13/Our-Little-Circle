"""My outings (visibility=mine): organized + attended, Upcoming and Past / History."""

import re
from datetime import date
from urllib.parse import parse_qs, urlsplit

from django.urls import reverse
from django.utils import timezone

from outings.models import Activity, JoinRequest, Outing, OutingImage

from .helpers import MediaTestCase, future, make_image


class MyOutingsTestCase(MediaTestCase):
    def setUp(self):
        self.login(self.friend)

    def going(self, title, **kwargs):
        """Organized by owner, with friend invited."""
        outing = self.make_outing(title=title, **kwargs)
        outing.invited_members.add(self.friend)
        return outing

    def get(self, **params):
        return self.client.get(reverse("outing_list"), {"visibility": "mine", **params})

    def titles(self, **params):
        response = self.get(**params)
        self.assertEqual(response.status_code, 200)
        return [outing.title for outing in response.context["outings"]]

    def counts(self, response):
        return [tab["count"] for tab in response.context["view_tabs"]]


class WhoIsIncludedTests(MyOutingsTestCase):
    def request_to_join(self, title, status, **kwargs):
        outing = self.make_outing(title=title, visibility=Outing.PUBLIC, **kwargs)
        JoinRequest.objects.create(outing=outing, user=self.friend, status=status)
        return outing

    def test_organized_invited_and_approved_but_nothing_else(self):
        self.make_outing(owner=self.friend, title="Organized")
        self.going("Invited")
        self.request_to_join("Approved", JoinRequest.APPROVED)
        self.request_to_join("Pending", JoinRequest.PENDING)
        self.request_to_join("Rejected", JoinRequest.REJECTED)
        self.make_outing(title="Just public", visibility=Outing.PUBLIC)
        self.make_outing(title="Someone's secret")
        self.assertCountEqual(self.titles(), ["Organized", "Invited", "Approved"])

    def test_same_rule_for_the_history(self):
        when = future(-3)
        self.make_outing(owner=self.friend, title="Organized", proposed_date=when)
        self.going("Invited", proposed_date=when)
        self.request_to_join("Approved", JoinRequest.APPROVED, proposed_date=when)
        self.request_to_join("Pending", JoinRequest.PENDING, proposed_date=when)
        self.assertCountEqual(self.titles(when="past"), ["Organized", "Invited", "Approved"])

    def test_approved_member_of_an_outing_turned_private_does_not_see_it(self):
        outing = self.request_to_join("Closed up", JoinRequest.APPROVED)
        outing.visibility = Outing.PRIVATE
        outing.save()
        self.assertEqual(self.titles(), [])

    def test_no_duplicates_and_counts_stay_right(self):
        outing = self.request_to_join("Both", JoinRequest.APPROVED)
        outing.invited_members.add(self.friend, self.stranger)
        for user in (self.stranger, self.owner):
            JoinRequest.objects.create(outing=outing, user=user)
        OutingImage.objects.create(outing=outing, image=make_image())
        OutingImage.objects.create(outing=outing, image=make_image())
        (listed,) = self.get().context["outings"]
        self.assertEqual(listed.pending_join_request_count, 2)
        self.assertEqual(listed.memory_count, 2)

    def test_role_badges(self):
        self.make_outing(owner=self.friend, title="Organized")
        response = self.get()
        self.assertContains(response, "</svg> Organizer</span>")
        self.assertNotContains(response, "</svg> Going</span>")
        Outing.objects.all().delete()
        self.going("Invited")
        self.going("Old", proposed_date=future(-2))
        for params in ({}, {"when": "past"}):
            response = self.get(**params)
            self.assertContains(response, "</svg> Going</span>", count=1)
            self.assertNotContains(response, "</svg> Organizer</span>")

    def test_attendee_gets_no_organizer_actions(self):
        outing = self.going("Invited")
        response = self.get()
        self.assertNotContains(response, reverse("outing_delete", args=[outing.public_id]))
        self.assertNotContains(response, reverse("outing_update", args=[outing.public_id]))


class UpcomingAndPastTests(MyOutingsTestCase):
    def test_finished_and_unfinished_cover_everything_once(self):
        finished = {
            "yesterday": dict(proposed_date=future(-1)),
            "ended yesterday": dict(proposed_date=future(-4), end_date=future(-1)),
            "completed today": dict(proposed_date=future(0), status=Outing.COMPLETED),
            "completed, ends later": dict(
                proposed_date=future(-1), end_date=future(3), status=Outing.COMPLETED),
            "completed, no date": dict(proposed_date=None, status=Outing.COMPLETED),
            "archived": dict(proposed_date=future(5), archived_at=timezone.now()),
        }
        unfinished = {
            "today": dict(proposed_date=future(0)),
            "last day today": dict(proposed_date=future(-4), end_date=future(0)),
            "confirmed": dict(proposed_date=future(9), status=Outing.CONFIRMED),
            "no date": dict(proposed_date=None),
        }
        for title, kwargs in {**finished, **unfinished}.items():
            self.going(title, **kwargs)
        self.assertCountEqual([o.title for o in Outing.objects.finished()], finished)
        self.assertCountEqual([o.title for o in Outing.objects.unfinished()], unfinished)
        self.assertCountEqual(self.titles(), unfinished)
        self.assertCountEqual(self.titles(when="past"), finished)
        # An active outing is in the history exactly when its album is open.
        for outing in Outing.objects.active():
            self.assertEqual(outing.memories_unlocked, outing.title in finished, outing.title)

    def test_rolling_back_to_planned_moves_it_back(self):
        outing = self.going("Trip", proposed_date=future(0), end_date=future(2),
                            status=Outing.COMPLETED)
        self.assertEqual(self.titles(when="past"), ["Trip"])
        self.login(self.owner)
        self.client.post(reverse("outing_set_status", args=[outing.public_id]),
                         {"status": Outing.PLANNED})
        self.login(self.friend)
        self.assertEqual(self.titles(), ["Trip"])
        self.assertEqual(self.titles(when="past"), [])

    def test_order(self):
        self.going("No date", proposed_date=None)
        self.going("Later", proposed_date=future(9))
        self.going("Sooner", proposed_date=future(2))
        self.going("Long ago", proposed_date=future(-90))
        self.going("Long trip", proposed_date=future(-30), end_date=future(-2))
        self.going("Last week", proposed_date=future(-7))
        self.assertEqual(self.titles(), ["Sooner", "Later", "No date"])
        self.assertEqual(self.titles(when="past"), ["Long trip", "Last week", "Long ago"])

    def test_dates_from_another_year_say_so(self):
        self.going("This year", proposed_date=date.today())
        self.going("Years ago", proposed_date=date(2019, 12, 14))
        self.going("Over new year", proposed_date=date(2018, 12, 31), end_date=date(2019, 1, 2))
        today = date.today()
        self.assertContains(self.get(), f"{today:%b} {today.day}")
        self.assertNotContains(self.get(), f"{today:%b} {today.day}, {today.year}")
        response = self.get(when="past")
        self.assertContains(response, "Sat, Dec 14, 2019")
        self.assertContains(response, "Mon, Dec 31 – Wed, Jan 2, 2019")

    def test_outing_without_a_date_says_so(self):
        self.going("Someday", proposed_date=None)
        self.assertContains(self.get(), "No date")

    def test_unknown_value_means_upcoming(self):
        self.going("Soon")
        self.assertEqual(self.titles(when="bogus"), ["Soon"])


class FilterTests(MyOutingsTestCase):
    def setUp(self):
        super().setUp()
        self.going("Beach soon", location="Brighton")
        self.going("Museum soon")
        self.going("Beach before", proposed_date=future(-5), location="Brighton")
        self.going("Beach archived", proposed_date=future(-60), archived_at=timezone.now())

    def test_search_and_filters_work_on_both_sides(self):
        self.assertEqual(self.titles(q="beach"), ["Beach soon"])
        self.assertEqual(self.titles(q="beach", when="past"), ["Beach before", "Beach archived"])
        self.assertEqual(self.titles(place="brighton", when="past"), ["Beach before"])
        self.assertEqual(self.titles(date_from=future(-10).isoformat(), when="past"), ["Beach before"])
        self.assertEqual(self.titles(status=Outing.CONFIRMED, when="past"), [])

    def select(self, response, name):
        """(values offered, value selected) of a filter's <select>."""
        html = str(response.context["filter_form"][name])
        return re.findall(r'value="(\w*)"', html), re.findall(r'value="(\w*)" selected', html)

    def test_status_and_show_are_only_offered_here(self):
        for params, default in (({}, "active"), ({"when": "past"}, "all")):
            response = self.get(**params)
            self.assertEqual(self.select(response, "status"), (["", "planned", "confirmed", "completed"], [""]))
            self.assertEqual(self.select(response, "show"), (["active", "archived", "all"], [default]))
            self.assertContains(response, 'id="id_status"')
            self.assertContains(response, 'id="id_show"')
        for visibility in ("all", "public", "private"):
            response = self.client.get(reverse("outing_list"), {"visibility": visibility})
            self.assertNotContains(response, 'id="id_status"')
            self.assertNotContains(response, 'id="id_show"')
            for name in ("place", "activity", "date_from", "date_to"):
                self.assertContains(response, f'id="id_{name}"')

    def test_status_on_each_tab(self):
        self.going("Confirmed soon", status=Outing.CONFIRMED)
        self.going("Confirmed before", status=Outing.CONFIRMED, proposed_date=future(-2))
        self.going("Done", status=Outing.COMPLETED, proposed_date=future(0))
        self.assertEqual(self.titles(status="confirmed"), ["Confirmed soon"])
        self.assertEqual(self.titles(status="confirmed", when="past"), ["Confirmed before"])
        self.assertCountEqual(self.titles(status="planned"), ["Beach soon", "Museum soon"])
        self.assertEqual(self.titles(status="planned", when="past", show="active"), ["Beach before"])

    def test_completed_opens_the_history_and_upcoming_leads_back(self):
        self.going("Done", status=Outing.COMPLETED, proposed_date=future(0))
        response = self.get(status="completed", show="active")  # what the form on Upcoming sends
        self.assertEqual(response.context["selected_when"], "past")
        self.assertEqual([o.title for o in response.context["outings"]], ["Done"])
        self.assertEqual(self.counts(response), [2, 1])
        back = self.client.get(response.context["view_tabs"][0]["url"])
        self.assertEqual(back.context["selected_when"], "upcoming")
        self.assertEqual(len(back.context["outings"]), 2)

    def test_show_all_covers_the_tab_you_are_on(self):
        self.assertCountEqual(self.titles(show="all"), ["Beach soon", "Museum soon"])
        self.assertEqual(self.titles(show="all", when="past"), ["Beach before", "Beach archived"])
        self.assertFalse(self.get(show="all", when="past").context["is_filtered"])

    def test_unknown_status_and_show_are_ignored(self):
        for when in ("upcoming", "past"):
            self.assertEqual(self.titles(when=when, show="ended", status="bogus"), self.titles(when=when))

    def test_history_includes_archived_unless_asked_not_to(self):
        response = self.get(when="past")
        self.assertEqual(len(response.context["outings"]), 2)
        self.assertFalse(response.context["is_filtered"])
        self.assertEqual(self.titles(when="past", show=""), ["Beach before", "Beach archived"])
        self.assertEqual(self.titles(when="past", show="active"), ["Beach before"])
        self.assertTrue(self.get(when="past", show="active").context["is_filtered"])

    def test_choosing_archived_opens_the_history(self):
        for params in ({}, {"when": "upcoming"}):
            response = self.get(show="archived", **params)
            self.assertEqual([o.title for o in response.context["outings"]], ["Beach archived"])
            self.assertEqual(response.context["selected_when"], "past")

    def test_tabs_keep_the_filters_and_count_matches(self):
        response = self.get(q="beach", show="active", expanded="x")
        upcoming, past = response.context["view_tabs"]
        self.assertTrue(upcoming["is_current"])
        self.assertEqual(self.counts(response), [1, 2])
        query = parse_qs(urlsplit(past["url"]).query)
        self.assertEqual(query, {"visibility": ["mine"], "q": ["beach"], "when": ["past"]})
        followed = self.client.get(past["url"])
        self.assertEqual(len(followed.context["outings"]), 2)
        self.assertEqual(self.counts(followed), [1, 2])
        self.assertNotIn("when", parse_qs(urlsplit(followed.context["view_tabs"][0]["url"]).query))

    def test_switcher_markup_and_the_form_remembers_the_tab(self):
        response = self.get(when="past")
        self.assertContains(response, 'data-testid="when-switch"')
        self.assertContains(response, 'class="btn" aria-current="page">Past / History')
        self.assertContains(response, '<input type="hidden" name="when" value="past">')
        self.assertNotContains(self.get(), '<input type="hidden" name="when" value="past">')

    def test_no_match_here_points_to_the_other_side(self):
        response = self.get(q="before")
        self.assertContains(response, "No outings match these filters.")
        self.assertContains(response, "See 1 match in Past / History")

    def test_clearing_filters_stays_on_the_same_tab(self):
        self.assertEqual(self.get(q="x").context["clear_url"], "/?visibility=mine")
        self.assertEqual(self.get(q="x", when="past").context["clear_url"], "/?visibility=mine&when=past")
        other = self.client.get(reverse("outing_list"), {"q": "x"})
        self.assertEqual(other.context["clear_url"], "/")


class NavigationTests(MyOutingsTestCase):
    def test_all_public_and_private_stay_on_the_main_list(self):
        self.going("Private past", proposed_date=future(-5))
        self.going("Private soon")
        self.make_outing(title="Public past", visibility=Outing.PUBLIC, proposed_date=future(-5))
        self.make_outing(title="Public soon", visibility=Outing.PUBLIC)
        self.make_outing(title="Public archived", visibility=Outing.PUBLIC, archived_at=timezone.now())
        expected = {
            "all": {"Private soon", "Public soon"},
            "public": {"Public soon"},
            "private": {"Private soon"},
        }
        for visibility, titles in expected.items():
            # Switching from the Past tab also submits its hidden fields.
            for extra in ({}, {"when": "past", "show": "all", "status": "planned"}):
                with self.subTest(visibility, extra=extra):
                    response = self.client.get(
                        reverse("outing_list"), {"visibility": visibility, **extra})
                    self.assertEqual({o.title for o in response.context["outings"]}, titles)
                    self.assertContains(response, '<h1 class="page-title">Outings</h1>')
                    self.assertNotContains(response, 'data-testid="when-switch"')
                    self.assertNotContains(response, 'name="when"')

    def test_mine_opens_my_outings_on_upcoming(self):
        response = self.get()
        self.assertContains(response, '<h1 class="page-title">My outings</h1>')
        self.assertContains(response, 'id="vis-mine"')
        self.assertEqual(response.context["selected_when"], "upcoming")

    def test_signed_out_has_no_switcher_and_leaks_nothing(self):
        self.going("Old", proposed_date=future(-5), visibility=Outing.PUBLIC)
        self.client.logout()
        for params in ({}, {"when": "past"}):
            response = self.get(**params)
            self.assertEqual(list(response.context["outings"]), [])
            self.assertNotContains(response, 'data-testid="when-switch"')
            self.assertContains(response, "No outings are available yet.")

    def test_empty_states(self):
        self.assertContains(self.get(), "Plan your first outing")
        self.assertContains(self.get(when="past"), "No past outings yet.")
        self.going("Old", proposed_date=future(-5))
        response = self.get()
        self.assertContains(response, "Nothing coming up.")
        self.assertNotContains(response, "Plan your first outing")

    def test_voting_from_a_past_card_returns_to_the_history(self):
        outing = self.going("Old", proposed_date=future(-5))
        activity = Activity.objects.create(outing=outing, name="Hike")
        self.assertContains(self.get(when="past"), '<input type="hidden" name="when" value="past">', count=2)
        response = self.client.post(
            reverse("vote_activity", args=[activity.pk]), {"visibility": "mine", "when": "past"}, follow=True)
        self.assertEqual(response.context["selected_when"], "past")
        self.assertEqual([o.title for o in response.context["outings"]], ["Old"])


class MemoriesShortcutTests(MyOutingsTestCase):
    def photo(self, outing):
        OutingImage.objects.create(outing=outing, image=make_image())

    def test_past_card_links_to_its_album(self):
        outing = self.going("Old", proposed_date=future(-5))
        link = f'href="{outing.get_absolute_url()}#memories"'
        response = self.get(when="past")
        self.assertContains(response, link)
        self.assertContains(response, "Add photos")
        self.photo(outing)
        self.assertContains(self.get(when="past"), "Memories (1)")

    def test_archived_card_links_only_when_there_is_something_to_see(self):
        outing = self.going("Old", proposed_date=future(-60), archived_at=timezone.now())
        self.assertNotContains(self.get(when="past"), 'data-testid="card-memories"')
        self.photo(outing)
        self.assertContains(self.get(when="past"), "Memories (1)")

    def test_upcoming_card_has_no_shortcut(self):
        self.photo(self.going("Soon"))
        self.assertNotContains(self.get(), 'data-testid="card-memories"')

    def test_non_participants_never_see_it(self):
        for archived_at in (None, timezone.now()):
            self.photo(self.make_outing(title="Old", visibility=Outing.PUBLIC,
                                        proposed_date=future(-5), archived_at=archived_at))
        for user in (self.stranger, None):
            self.client.logout()
            if user:
                self.login(user)
            response = self.client.get(reverse("outing_list"))
            self.assertEqual(len(response.context["outings"]), 0)
            self.assertNotContains(response, 'data-testid="card-memories"')
