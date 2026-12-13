"""Optional outing capacity: headcount, validation, Full badge, and every way
of adding someone to an outing."""

from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone, translation

from outings.forms import OutingForm
from outings.meetups import auto_invite_new_circle_members
from outings.models import (
    Circle,
    CircleMembership,
    Friendship,
    JoinRequest,
    Notification,
    Outing,
)

from .helpers import MediaTestCase, User, future

FULL_BADGE = 'data-testid="full-badge"'


class CapacityTestCase(MediaTestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.people = [User.objects.create_user(f"guest{n}") for n in range(4)]

    def outing(self, capacity=None, going=1, **kwargs):
        """A public outing with ``going`` people, organizer included."""
        kwargs.setdefault("visibility", Outing.PUBLIC)
        outing = self.make_outing(max_participants=capacity, **kwargs)
        outing.invited_members.add(*self.people[: going - 1])
        return outing

    def ask(self, outing, user=None, status=JoinRequest.PENDING):
        return JoinRequest.objects.create(outing=outing, user=user or self.stranger, status=status)

    def page(self, outing, user=None):
        self.client.logout()
        if user:
            self.login(user)
        return self.client.get(outing.get_absolute_url())

    def fresh(self, outing):
        return Outing.objects.get(pk=outing.pk)

    def form_data(self, outing=None, **overrides):
        data = {"title": "Padel", "proposed_date": future().isoformat(), "visibility": Outing.PUBLIC}
        if outing:
            data["proposed_date"] = outing.proposed_date.isoformat()
        return {**data, **overrides}


class HeadcountTests(CapacityTestCase):
    def test_counts_each_confirmed_person_once(self):
        outing = self.outing()
        self.assertEqual(outing.confirmed_count, 1)
        outing.invited_members.add(self.friend, self.people[0], self.owner)  # owner twice
        self.ask(outing, self.people[0], JoinRequest.APPROVED)  # invited and approved
        self.ask(outing, self.people[1], JoinRequest.APPROVED)
        self.ask(outing, self.people[2], JoinRequest.PENDING)
        self.ask(outing, self.people[3], JoinRequest.REJECTED)
        self.outing(going=4, title="Noise")
        self.assertEqual(outing.confirmed_count, 4)
        self.assertEqual(outing.confirmed_count, len(outing.participants()))
        annotated = Outing.objects.with_headcount().get(pk=outing.pk)
        self.assertEqual(annotated.headcount, 4)
        with self.assertNumQueries(0):
            self.assertEqual(annotated.confirmed_count, 4)

    def test_unsaved_outing_is_just_the_organizer(self):
        self.assertEqual(Outing().confirmed_count, 1)
        self.assertFalse(Outing(max_participants=2).is_full)

    def test_full_and_spots_left(self):
        for capacity, going, left, full in (
            (None, 5, None, False), (4, 2, 2, False), (3, 3, 0, True), (2, 4, 0, True),
        ):
            with self.subTest(capacity=capacity, going=going):
                outing = self.outing(capacity, going)
                self.assertEqual(outing.spots_left, left)
                self.assertEqual(outing.is_full, full)
                self.assertEqual(outing.accepts_join_requests, not full)

    def test_unlimited_outing_costs_no_query(self):
        outing = self.outing()
        with self.assertNumQueries(0):
            self.assertFalse(outing.is_full)


class ValidationTests(CapacityTestCase):
    def error(self, value, outing=None):
        form = OutingForm(self.form_data(outing, max_participants=value), instance=outing, user=self.owner)
        return form.errors.get("max_participants", [""])[0]

    def test_blank_means_no_limit(self):
        self.login(self.owner)
        self.client.post(reverse("outing_create"), self.form_data(max_participants=""))
        self.assertIsNone(Outing.objects.get().max_participants)

    def test_create_saves_the_capacity(self):
        self.login(self.owner)
        self.client.post(reverse("outing_create"), self.form_data(max_participants="6"))
        self.assertEqual(Outing.objects.get().max_participants, 6)

    def test_must_be_a_whole_number_of_at_least_two(self):
        self.assertEqual(self.error("2"), "")
        for value in ("1", "0", "-3"):
            self.assertEqual(self.error(value), "Capacity must be at least 2: you and one other person.")
        for value in ("2.5", "lots"):
            self.assertEqual(self.error(value), "Enter a whole number.")

    def test_not_below_the_people_already_going(self):
        outing = self.outing(going=3)
        self.ask(outing)  # pending people don't count
        self.assertIn("3 people are already going, including you", self.error("2", outing))
        self.assertEqual(self.error("3", self.fresh(outing)), "")
        self.assertEqual(self.error("", self.fresh(outing)), "")

    def test_can_be_lowered_after_removing_someone(self):
        outing = self.outing(4, going=3)
        self.login(self.owner)
        self.client.post(reverse("remove_member", args=[outing.public_id, self.people[0].pk]))
        self.assertEqual(self.error("2", self.fresh(outing)), "")

    def test_edit_can_clear_it_and_omitting_it_keeps_it(self):
        outing = self.outing(5)
        self.login(self.owner)
        url = reverse("outing_update", args=[outing.public_id])
        self.client.post(url, self.form_data(outing))
        self.assertEqual(self.fresh(outing).max_participants, 5)
        self.client.post(url, self.form_data(outing, max_participants=""))
        self.assertIsNone(self.fresh(outing).max_participants)

    def test_both_forms_say_it_includes_the_organizer(self):
        outing = self.outing(5)
        self.login(self.owner)
        for url in (reverse("outing_create"), reverse("outing_update", args=[outing.public_id])):
            response = self.client.get(url)
            self.assertContains(response, 'name="max_participants"')
            self.assertContains(response, "The most people who can go, including you. Leave blank for no limit.")
        self.assertContains(response, 'value="5"')


class DisplayTests(CapacityTestCase):
    def test_count_and_badge_on_cards_and_detail(self):
        outing = self.outing(4, going=3)
        listing = reverse("outing_list")
        for response in (self.client.get(listing), self.page(outing)):
            self.assertContains(response, "3 / 4 going")
            self.assertNotContains(response, FULL_BADGE)
        outing.invited_members.add(self.friend)
        for response in (self.client.get(listing), self.page(outing)):
            self.assertContains(response, "4 / 4 going")
            self.assertContains(response, FULL_BADGE)

    def test_nothing_shown_without_a_limit(self):
        outing = self.outing(going=3)
        for response in (self.client.get(reverse("outing_list")), self.page(outing)):
            self.assertNotContains(response, 'data-testid="spots-badge"')
            self.assertNotContains(response, FULL_BADGE)

    def test_listing_more_limited_outings_costs_no_extra_queries(self):
        self.login(self.owner)
        self.outing(2, going=2)
        with CaptureQueriesContext(connection) as one:
            self.client.get(reverse("outing_list"))
        for _n in range(3):
            self.outing(2, going=2)
        with self.assertNumQueries(len(one)):
            self.client.get(reverse("outing_list"))

    def test_full_outing_replaces_request_to_join(self):
        outing = self.outing(2, going=2)
        self.assertContains(self.page(outing, self.stranger), 'data-testid="full-join"')
        self.assertNotContains(self.page(outing, self.stranger), reverse("join_outing", args=[outing.public_id]))
        self.assertNotContains(self.client.get(reverse("outing_list")), "Request to join")
        self.assertContains(self.page(outing), "Every spot on this outing is taken right now.")
        self.assertNotContains(self.client.get(reverse("outing_list")), "to ask to join")

    def test_organizer_is_told_how_to_make_room(self):
        outing = self.outing(2, going=2)
        self.assertContains(self.page(outing, self.owner), 'data-testid="full-owner"')
        self.assertNotContains(self.page(outing, self.people[0]), 'data-testid="full-owner"')

    def test_translated(self):
        outing = self.outing(2, going=2)
        for language, text in (("ms", "Penuh"), ("zh-hans", "已满")):
            self.client.cookies["django_language"] = language
            self.assertContains(self.client.get(outing.get_absolute_url()), f'{FULL_BADGE}>{text}</span>')
            with translation.override(language):
                self.assertNotEqual(str(Outing.CAPACITY_TOO_LOW), "Capacity must be at least 2: you and one other person.")


class JoinRequestTests(CapacityTestCase):
    def join(self, outing, user=None):
        self.login(user or self.stranger)
        return self.client.post(reverse("join_outing", args=[outing.public_id]), follow=True)

    def review(self, outing, request, action="approve"):
        self.login(self.owner)
        return self.client.post(
            reverse("review_join_request", args=[outing.public_id, request.pk]), {"action": action}, follow=True)

    def test_direct_post_is_refused_when_full(self):
        outing = self.outing(2, going=2)
        self.assertContains(self.join(outing), "This outing is full, so it isn&#x27;t taking join requests")
        self.assertFalse(outing.join_requests.exists())
        self.assertFalse(Notification.objects.filter(kind=Notification.JOIN_REQUESTED).exists())

    def test_requests_already_sent_keep_their_own_message(self):
        outing = self.outing(2, going=2)
        request = self.ask(outing)
        self.assertContains(self.join(outing), "Your join request is still pending.")
        self.assertContains(self.page(outing, self.stranger), 'data-testid="full-pending"')
        request.status = JoinRequest.REJECTED
        request.save()
        self.assertContains(self.join(outing), "The organizer declined your request.")

    def test_the_last_spot_can_be_approved_but_not_one_more(self):
        outing = self.outing(2)
        first, second = self.ask(outing), self.ask(outing, self.friend)
        self.assertContains(self.review(outing, first), "request was approved")
        response = self.review(outing, second)
        self.assertContains(response, "wasn&#x27;t approved because this outing is full")
        second.refresh_from_db()
        self.assertEqual(second.status, JoinRequest.PENDING)
        self.assertEqual(outing.confirmed_count, 2)
        self.assertFalse(Notification.objects.filter(recipient=self.friend).exists())

    def test_review_page_explains_and_disables_approve(self):
        outing = self.outing(2, going=2)
        request = self.ask(outing)
        self.login(self.owner)
        url = reverse("join_request_list", args=[outing.public_id])
        response = self.client.get(url)
        self.assertContains(response, 'data-testid="full-notice"')
        self.assertContains(response, 'class="btn btn-primary btn-sm" disabled aria-describedby="closed-notice"')
        Outing.objects.filter(pk=outing.pk).update(max_participants=3)
        response = self.client.get(url)
        self.assertNotContains(response, 'data-testid="full-notice"')
        self.assertNotContains(response, 'btn-sm" disabled')
        self.review(outing, request)
        self.assertTrue(outing.is_approved(self.stranger))

    def test_declining_still_works_when_full(self):
        outing = self.outing(2, going=2)
        request = self.ask(outing)
        self.review(outing, request, "reject")
        request.refresh_from_db()
        self.assertEqual(request.status, JoinRequest.REJECTED)

    def test_removing_someone_reopens_the_outing(self):
        outing = self.outing(2, going=2)
        self.login(self.owner)
        self.client.post(reverse("remove_member", args=[outing.public_id, self.people[0].pk]))
        self.assertNotContains(self.page(outing, self.stranger), FULL_BADGE)
        self.assertContains(self.join(outing), "Join request sent to the organizer.")

    def test_raising_or_clearing_the_capacity_reopens_it(self):
        for value in ("3", ""):
            with self.subTest(value):
                outing = self.outing(2, going=2)
                self.login(self.owner)
                self.client.post(reverse("outing_update", args=[outing.public_id]),
                                 self.form_data(outing, max_participants=value))
                self.assertFalse(self.fresh(outing).is_full)
                self.assertContains(self.join(outing), "Join request sent to the organizer.")

    def test_private_outings_stay_hidden_whether_full_or_not(self):
        outing = self.outing(2, going=2, visibility=Outing.PRIVATE)
        self.login(self.stranger)
        self.assertEqual(self.client.get(outing.get_absolute_url()).status_code, 404)
        self.assertEqual(self.client.post(reverse("join_outing", args=[outing.public_id])).status_code, 404)


class InvitationTests(CapacityTestCase):
    def invite(self, outing, **data):
        self.login(self.owner)
        return self.client.post(reverse("invite_member", args=[outing.public_id]), data, follow=True)

    def test_full_outing_refuses_invitations(self):
        outing = self.outing(2, going=2)
        response = self.invite(outing, username="friend")
        self.assertIn("This outing is full. Raise its capacity or remove someone first.",
                      response.context["form"].non_field_errors())
        self.assertContains(response, 'data-testid="full-notice"')
        self.assertFalse(outing.is_invited(self.friend))
        self.assertFalse(Notification.objects.exists())

    def test_full_invite_page_explains_instead_of_offering_the_form(self):
        outing = self.outing(2, going=2)
        self.login(self.owner)
        response = self.client.get(reverse("invite_member", args=[outing.public_id]))
        self.assertContains(response, "This outing is full (2 / 2).")
        self.assertContains(response, reverse("outing_update", args=[outing.public_id]) + "#id_max_participants")
        self.assertNotContains(response, "Send invitations")

    def test_full_card_links_to_that_page_instead_of_the_pop_up(self):
        outing = self.outing(2, going=2)
        self.login(self.owner)
        response = self.client.get(reverse("outing_list"))
        self.assertNotContains(response, f'data-bs-target="#inviteMemberModal{outing.public_id}"')

    def test_all_or_nothing_when_too_many_are_picked(self):
        outing = self.outing(3)
        for person in self.people[:3]:
            Friendship.objects.create(from_user=self.owner, to_user=person, status=Friendship.ACCEPTED)
        picks = [person.pk for person in self.people[:3]]
        response = self.invite(outing, friends=picks)
        self.assertContains(response, "There&#x27;s room for 2 more people, but you picked 3.")
        self.assertContains(response, "2 spots left of 3.")
        self.assertEqual(outing.confirmed_count, 1)
        self.invite(outing, friends=picks[:2])
        self.assertTrue(outing.is_full)

    def test_inviting_someone_with_a_pending_request_takes_one_spot(self):
        outing = self.outing(2)
        self.ask(outing)
        self.invite(outing, username="stranger")
        self.assertEqual(outing.confirmed_count, 2)

    def test_invite_again_after_removal_or_a_higher_capacity(self):
        outing = self.outing(2, going=2)
        self.invite(outing, username="friend")
        self.client.post(reverse("remove_member", args=[outing.public_id, self.people[0].pk]))
        self.invite(outing, username="friend")
        self.assertTrue(outing.is_invited(self.friend))
        self.invite(outing, username="stranger")
        self.assertFalse(outing.is_invited(self.stranger))
        Outing.objects.filter(pk=outing.pk).update(max_participants=3)
        self.invite(outing, username="stranger")
        self.assertTrue(outing.is_invited(self.stranger))

    def test_unlimited_outing_is_unaffected(self):
        outing = self.outing(going=5)
        self.assertNotContains(self.invite(outing, username="friend"), "full")
        self.assertTrue(outing.is_invited(self.friend))


class PlanNextTests(CapacityTestCase):
    def plan(self, source, **data):
        self.login(self.owner)
        data = {"title": "Again", "proposed_date": future(14).isoformat(), **data}
        return self.client.post(reverse("outing_plan_next", args=[source.public_id]), data)

    def test_capacity_is_offered_again_and_checked(self):
        source = self.outing(4, going=3)
        self.login(self.owner)
        page = self.client.get(reverse("outing_plan_next", args=[source.public_id]))
        self.assertEqual(page.context["form"]["max_participants"].value(), 4)
        members = [person.pk for person in self.people[:2]]
        response = self.plan(source, max_participants="2", members=members)
        self.assertContains(response, "There&#x27;s room for 1 more person, but you picked 2.")
        self.assertContains(self.plan(source, max_participants="1"), "Capacity must be at least 2")
        self.plan(source, max_participants="3", members=members)
        outing = Outing.objects.get(title="Again")
        self.assertEqual((outing.max_participants, outing.confirmed_count), (3, 3))


class CircleTests(CapacityTestCase):
    def setUp(self):
        self.circle = Circle.objects.create(name="Padel club", owner=self.owner)
        for user in (self.owner, self.friend, self.stranger):
            CircleMembership.objects.create(circle=self.circle, user=user)

    def test_planning_from_a_circle_must_fit_the_people_ticked(self):
        self.login(self.owner)
        url = reverse("circle_outing_create", args=[self.circle.public_id])
        data = self.form_data(max_participants="2", **{"circle-members": [self.friend.pk, self.stranger.pk]})
        response = self.client.post(url, data)
        self.assertContains(response, "There&#x27;s room for 1 more person, but you picked 2.")
        self.assertFalse(Outing.objects.exists())
        self.client.post(url, {**data, "circle-members": [self.friend.pk]})
        self.assertTrue(Outing.objects.get().is_full)

    def auto(self, capacity, going=1):
        return self.outing(capacity, going, title="Court 3", circle=self.circle, auto_invite_circle_members=True)

    def test_auto_invite_fills_the_last_spot_then_tells_the_organizer(self):
        outing = self.auto(3, going=2)
        auto_invite_new_circle_members(self.circle, [self.friend, self.stranger], actor=self.owner)
        self.assertTrue(outing.is_invited(self.friend))
        self.assertFalse(outing.is_invited(self.stranger))
        note = Notification.objects.get(recipient=self.owner)
        self.assertIn("stranger joined Padel club, but Court 3 is full", note.text)
        self.assertFalse(Notification.objects.filter(recipient=self.stranger).exists())

    def test_auto_invite_leaves_a_pending_request_pending_when_full(self):
        outing = self.auto(2, going=2)
        request = self.ask(outing)
        self.assertEqual(auto_invite_new_circle_members(self.circle, [self.stranger]), {})
        request.refresh_from_db()
        self.assertEqual(request.status, JoinRequest.PENDING)

    def test_someone_already_approved_needs_no_spot(self):
        outing = self.auto(2)
        self.ask(outing, status=JoinRequest.APPROVED)
        auto_invite_new_circle_members(self.circle, [self.stranger], actor=self.owner)
        self.assertTrue(outing.is_invited(self.stranger))
        self.assertEqual(outing.confirmed_count, 2)

    def test_circle_page_shows_it(self):
        self.auto(2, going=2)
        self.login(self.owner)
        self.assertContains(self.client.get(self.circle.get_absolute_url()), FULL_BADGE)


class ArchivedTests(CapacityTestCase):
    def test_archived_message_comes_before_the_full_one(self):
        outing = self.outing(2, going=2, archived_at=timezone.now())
        self.login(self.stranger)
        response = self.client.post(reverse("join_outing", args=[outing.public_id]), follow=True)
        self.assertContains(response, "This outing is archived")
