"""Ended outings (completed, or last day before today): never on the main list
(My outings has them), and closed to anyone new."""

from datetime import date
from urllib.parse import parse_qs, urlsplit

from django.urls import reverse
from django.utils import timezone

from outings.forms import OUTING_ENDED
from outings.models import Circle, CircleMembership, JoinRequest, Notification, Outing

from .helpers import MediaTestCase, future

ENDED_TEXT = "This outing has ended, so nobody new can join."


class EndedTestCase(MediaTestCase):
    #: title -> fields. "Completed" starts today, so only its status ends it.
    ENDED = {
        "Yesterday": dict(proposed_date=future(-1)),
        "Confirmed, ended": dict(proposed_date=future(-5), end_date=future(-1), status=Outing.CONFIRMED),
        "Completed": dict(proposed_date=future(0), status=Outing.COMPLETED),
    }
    CURRENT = {
        "Today": dict(proposed_date=future(0)),
        "Last day today": dict(proposed_date=future(-5), end_date=future(0)),
        "Next week": dict(proposed_date=future(7)),
        "No date": dict(proposed_date=None),
    }

    def public(self, title="Picnic", **kwargs):
        return self.make_outing(title=title, visibility=Outing.PUBLIC, **kwargs)

    def make_all(self):
        for title, kwargs in {**self.ENDED, **self.CURRENT}.items():
            self.public(title, **kwargs)

    def each_ended(self):
        for title, kwargs in self.ENDED.items():
            with self.subTest(title):
                yield self.public(title, **kwargs)

    def list(self, **params):
        return self.client.get(reverse("outing_list"), params)

    def titles(self, **params):
        return {outing.title for outing in self.list(**params).context["outings"]}


class DefinitionTests(EndedTestCase):
    def test_property_and_querysets_agree(self):
        self.make_all()
        self.assertEqual({o.title for o in Outing.objects.ended()}, set(self.ENDED))
        self.assertEqual({o.title for o in Outing.objects.not_ended()}, set(self.CURRENT))
        for outing in Outing.objects.all():
            ended = outing.title in self.ENDED
            self.assertEqual(outing.is_ended, ended, outing.title)
            self.assertEqual(outing.memories_unlocked, ended, outing.title)
            self.assertEqual(outing.can_archive(), ended, outing.title)
            self.assertEqual(outing.accepts_join_requests, not ended, outing.title)

    def test_completed_without_a_date_has_ended(self):
        self.public("Undated", proposed_date=None, status=Outing.COMPLETED)
        self.assertTrue(Outing.objects.ended().get().is_ended)


class FeedTests(EndedTestCase):
    def setUp(self):
        self.make_all()
        self.make_outing(title="Private soon")
        self.make_outing(title="Private over", proposed_date=future(-2))
        self.public("Archived", proposed_date=future(-60), archived_at=timezone.now())

    def test_default_lists_leave_ended_outings_out(self):
        self.assertEqual(self.titles(), set(self.CURRENT))  # signed out
        self.login(self.owner)
        self.assertEqual(self.titles(), {*self.CURRENT, "Private soon"})
        self.assertEqual(self.titles(visibility="public"), set(self.CURRENT))
        self.assertEqual(self.titles(visibility="private"), {"Private soon"})

    def test_status_and_show_cannot_bring_them_back(self):
        # Old links carry these; the main list no longer has either filter.
        self.login(self.owner)
        for params in ({"show": "ended"}, {"show": "archived"}, {"show": "all"}, {"status": "completed"}):
            response = self.list(**params)
            self.assertEqual({o.title for o in response.context["outings"]}, {*self.CURRENT, "Private soon"})
            self.assertFalse(response.context["is_filtered"], params)

    def test_confirmed_outings_stay_in_the_feed(self):
        self.public("Confirmed soon", status=Outing.CONFIRMED)
        self.assertIn("Confirmed soon", self.titles())

    def test_empty_search_points_to_my_history(self):
        self.login(self.owner)
        response = self.list(q="private over", expanded="x")
        self.assertContains(response, "See 1 match in Past / History")
        url = response.context["other_tab"]["url"]
        self.assertEqual(parse_qs(urlsplit(url).query),
                         {"q": ["private over"], "visibility": ["mine"], "when": ["past"]})
        self.assertEqual({o.title for o in self.client.get(url).context["outings"]}, {"Private over"})
        self.assertNotContains(self.list(q="zzz"), 'data-testid="other-tab"')

    def test_empty_search_reveals_nothing_to_others(self):
        for user in (None, self.stranger):
            if user:
                self.login(user)
            for q in ("private over", "yesterday"):
                self.assertNotContains(self.list(q=q), 'data-testid="other-tab"')

    def test_my_outings_still_has_both_halves(self):
        self.login(self.owner)
        self.assertEqual(self.titles(visibility="mine"), {*self.CURRENT, "Private soon"})
        past = {*self.ENDED, "Private over", "Archived"}
        self.assertEqual(self.titles(visibility="mine", when="past"), past)
        self.assertEqual(self.titles(visibility="mine", when="past", show="active"), past - {"Archived"})


class ElsewhereTests(EndedTestCase):
    def test_completed_outing_is_not_coming_up_anywhere(self):
        circle = Circle.objects.create(name="Club", owner=self.owner)
        CircleMembership.objects.create(circle=circle, user=self.owner)
        outing = self.public("Done early", proposed_date=future(0), circle=circle, status=Outing.COMPLETED,
                             latitude="1.3", longitude="103.8")
        self.login(self.owner)
        page = self.client.get(circle.get_absolute_url())
        self.assertNotIn(outing, page.context["upcoming"])
        self.assertIn(outing, page.context["past"])
        self.assertEqual(self.client.get(reverse("outing_map")).context["points"], [])
        profile = self.client.get(reverse("profile_detail", args=["owner"]))
        self.assertNotIn(outing, profile.context["organizing"])


class StatusNoticeTests(EndedTestCase):
    def test_badge_says_ended_or_completed(self):
        for title, label in (("Yesterday", "Ended"), ("Confirmed, ended", "Ended"), ("Completed", "Completed")):
            outing = self.public(title, **self.ENDED[title])
            response = self.client.get(outing.get_absolute_url())
            self.assertContains(response, f"</svg> {label}</span>")
            self.assertNotContains(response, "</svg> Planned</span>")

    def test_detail_page_replaces_request_to_join(self):
        for outing in self.each_ended():
            self.login(self.stranger)
            response = self.client.get(outing.get_absolute_url())
            self.assertContains(response, 'data-testid="ended-join"')
            self.assertNotContains(response, reverse("join_outing", args=[outing.public_id]))
            self.client.logout()
            response = self.client.get(outing.get_absolute_url())
            self.assertContains(response, 'data-testid="ended-join"')
            self.assertNotContains(response, "Log in to join")
            self.assertNotContains(response, "Join this outing to vote")
            self.assertNotContains(response, "sign up to join")

    def test_cards_offer_no_joining_or_inviting(self):
        outing = self.public(**self.ENDED["Yesterday"])
        outing.invited_members.add(self.friend)
        for user in (self.friend, self.owner):
            self.login(user)
            response = self.list(visibility="mine", when="past")
            self.assertContains(response, outing.title)
            self.assertNotContains(response, "Request to join")
            self.assertNotContains(response, 'data-bs-target="#inviteMemberModal')

    def test_organizer_sees_no_invite_buttons(self):
        outing = self.public(**self.ENDED["Completed"])
        self.login(self.owner)
        response = self.client.get(outing.get_absolute_url())
        self.assertNotContains(response, reverse("invite_member", args=[outing.public_id]))
        self.assertContains(response, 'data-testid="ended-owner"')

    def test_translated(self):
        outing = self.public(**self.ENDED["Yesterday"])
        self.login(self.stranger)
        for language, badge, text in (
            ("ms", "Tamat", "Acara ini telah tamat"), ("zh-hans", "已结束", "这次出游已结束"),
        ):
            self.client.cookies["django_language"] = language
            response = self.client.get(outing.get_absolute_url())
            self.assertContains(response, f"</svg> {badge}</span>")
            self.assertContains(response, text)
            response = self.client.post(reverse("join_outing", args=[outing.public_id]), follow=True)
            self.assertIn(text, str(list(response.context["messages"])[0]))


class JoinLockTests(EndedTestCase):
    def join(self, outing, user=None):
        self.login(user or self.stranger)
        response = self.client.post(reverse("join_outing", args=[outing.public_id]), follow=True)
        return [str(message) for message in response.context["messages"]]

    def test_direct_post_is_refused(self):
        for outing in self.each_ended():
            self.assertEqual(self.join(outing), [ENDED_TEXT])
            self.assertFalse(outing.join_requests.exists())
        self.assertFalse(Notification.objects.exists())

    def test_last_day_still_takes_requests(self):
        outing = self.public(**self.CURRENT["Last day today"])
        self.assertEqual(self.join(outing), ["Join request sent to the organizer."])

    def test_ended_is_said_before_rsvp_and_full(self):
        outing = self.public(proposed_date=future(-1), rsvp_deadline=future(-3), max_participants=2)
        outing.invited_members.add(self.friend)
        self.assertEqual(self.join(outing), [ENDED_TEXT])

    def test_people_with_an_answer_keep_it(self):
        outing = self.public(**self.ENDED["Yesterday"])
        request = JoinRequest.objects.create(outing=outing, user=self.stranger)
        self.assertEqual(self.join(outing), [ENDED_TEXT])  # pending: nobody can approve it now
        for status, text in (
            (JoinRequest.APPROVED, "You're already a member of this outing."),
            (JoinRequest.REJECTED, "The organizer declined your request."),
        ):
            request.status = status
            request.save()
            self.assertEqual(self.join(outing), [text])

    def test_back_to_planned_takes_requests_again(self):
        outing = self.public(**self.ENDED["Completed"])
        self.login(self.owner)
        self.client.post(reverse("outing_set_status", args=[outing.public_id]), {"status": Outing.PLANNED})
        self.assertIn("Join request sent to the organizer.", self.join(outing))

    def test_permissions_are_unchanged(self):
        private = self.make_outing(proposed_date=future(-1))
        url = reverse("join_outing", args=[private.public_id])
        self.assertIn(reverse("login"), self.client.post(url)["Location"])
        self.login(self.stranger)
        self.assertEqual(self.client.post(url).status_code, 404)


class ApprovalLockTests(EndedTestCase):
    def test_approve_is_refused_but_decline_works(self):
        for outing in self.each_ended():
            request = JoinRequest.objects.create(outing=outing, user=self.stranger)
            self.login(self.owner)
            page = self.client.get(reverse("join_request_list", args=[outing.public_id]))
            self.assertContains(page, 'data-testid="ended-notice"')
            self.assertContains(page, 'disabled aria-describedby="closed-notice"')
            url = reverse("review_join_request", args=[outing.public_id, request.pk])
            response = self.client.post(url, {"action": "approve"}, follow=True)
            self.assertContains(response, "wasn&#x27;t approved because this outing has ended")
            request.refresh_from_db()
            self.assertEqual(request.status, JoinRequest.PENDING)
            self.client.post(url, {"action": "reject"})
            request.refresh_from_db()
            self.assertEqual(request.status, JoinRequest.REJECTED)


class InviteLockTests(EndedTestCase):
    def test_page_explains_and_direct_post_is_refused(self):
        self.login(self.owner)
        for outing in self.each_ended():
            url = reverse("invite_member", args=[outing.public_id])
            response = self.client.get(url)
            self.assertContains(response, 'data-testid="ended-notice"')
            self.assertNotContains(response, "Send invitations")
            response = self.client.post(url, {"username": "friend"})
            self.assertEqual(response.context["form"].non_field_errors(), [str(OUTING_ENDED)])
            self.assertContains(response, ENDED_TEXT, count=1)
            self.assertFalse(outing.is_invited(self.friend))
        self.assertFalse(Notification.objects.exists())

    def test_ended_comes_before_full(self):
        outing = self.public(proposed_date=future(-1), max_participants=2)
        outing.invited_members.add(self.friend)
        self.login(self.owner)
        response = self.client.get(reverse("invite_member", args=[outing.public_id]))
        self.assertContains(response, 'data-testid="ended-notice"')
        self.assertNotContains(response, 'data-testid="full-notice"')

    def test_moving_the_date_reopens_invitations(self):
        outing = self.public(proposed_date=future(-1))
        Outing.objects.filter(pk=outing.pk).update(proposed_date=date.today())
        self.login(self.owner)
        self.client.post(reverse("invite_member", args=[outing.public_id]), {"username": "friend"})
        self.assertTrue(outing.is_invited(self.friend))

    def test_only_the_organizer_reaches_the_page(self):
        outing = self.public(proposed_date=future(-1))
        outing.invited_members.add(self.friend)
        self.login(self.friend)
        self.assertEqual(self.client.post(reverse("invite_member", args=[outing.public_id])).status_code, 404)

    def test_members_can_still_be_removed(self):
        outing = self.public(proposed_date=future(-1))
        outing.invited_members.add(self.friend)
        self.login(self.owner)
        self.client.post(reverse("remove_member", args=[outing.public_id, self.friend.pk]))
        self.assertFalse(outing.is_invited(self.friend))
