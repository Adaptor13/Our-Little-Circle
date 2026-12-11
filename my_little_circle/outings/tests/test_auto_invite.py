"""Circle outings that auto-include people who join the circle later."""

from datetime import date, timedelta
from decimal import Decimal

from django.urls import reverse
from django.utils import timezone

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


class AutoInviteTestCase(MediaTestCase):
    def setUp(self):
        self.circle = Circle.objects.create(name="Climbers", owner=self.owner)
        CircleMembership.objects.create(circle=self.circle, user=self.owner)
        CircleMembership.objects.create(circle=self.circle, user=self.friend)
        self.newbie = User.objects.create_user("newbie", password="x-pass-123")
        self.outing = self.make_outing(
            title="Bouldering",
            circle=self.circle,
            auto_invite_circle_members=True,
            location="51.5, -0.12",
            latitude=Decimal("51.5"),
            longitude=Decimal("-0.12"),
            coordinates_source=Outing.COORDS_PARSED,
        )
        self.outing.invited_members.add(self.friend)

    def add_to_circle(self, *people, as_user=None):
        """Invite each person (as the owner), then accept as them.

        Membership needs consent now, so auto-invites run on accept. Ends
        logged in as the inviter again; returns the last accept response.
        """
        inviter = as_user or self.owner
        response = None
        for person in people:
            self.login(inviter)
            self.client.post(
                reverse("circle_add_members", args=[self.circle.public_id]),
                {"username": person.username},
            )
            self.login(person)
            response = self.client.post(
                reverse("circle_invite_accept", args=[self.circle.public_id])
            )
        self.login(inviter)
        return response

    def assert_invited(self, outing, user, expected=True):
        self.assertEqual(outing.invited_members.filter(pk=user.pk).exists(), expected)


class AutoInviteTriggerTests(AutoInviteTestCase):
    def test_new_member_is_invited_and_notified(self):
        response = self.add_to_circle(self.newbie)
        self.assert_invited(self.outing, self.newbie)
        note = Notification.objects.get(recipient=self.newbie, kind=Notification.INVITED)
        self.assertEqual(note.outing, self.outing)
        self.assertEqual(note.actor, self.owner)
        self.assertIn("everyone in Climbers", note.message)
        self.assertTrue(
            Notification.objects.filter(recipient=self.newbie, kind=Notification.CIRCLE_INVITED).exists()
        )
        # The owner only hears that the invitee joined.
        self.assertEqual(
            list(Notification.objects.filter(recipient=self.owner).values_list("kind", flat=True)),
            [Notification.CIRCLE_JOINED],
        )
        messages = [str(m) for m in response.wsgi_request._messages]
        self.assertIn("also invited to 1 upcoming circle outing", " ".join(messages))

    def test_nothing_happens_until_the_invitation_is_accepted(self):
        self.login(self.owner)
        self.client.post(
            reverse("circle_add_members", args=[self.circle.public_id]), {"username": "newbie"}
        )
        self.assertFalse(self.circle.is_member(self.newbie))
        self.assert_invited(self.outing, self.newbie, False)
        self.login(self.newbie)
        self.assertEqual(self.client.get(self.outing.get_absolute_url()).status_code, 404)
        self.client.post(reverse("circle_invite_decline", args=[self.circle.public_id]))
        self.assert_invited(self.outing, self.newbie, False)
        self.assertFalse(Notification.objects.filter(kind=Notification.INVITED).exists())

    def test_new_invitee_gets_page_ics_and_map_pin(self):
        self.add_to_circle(self.newbie)
        self.login(self.newbie)
        self.assertEqual(self.client.get(self.outing.get_absolute_url()).status_code, 200)
        self.assertEqual(
            self.client.get(reverse("outing_ics", args=[self.outing.public_id])).status_code, 200
        )
        ids = {p["id"] for p in self.client.get(reverse("outing_map")).context["points"]}
        self.assertIn(str(self.outing.public_id), ids)

    def test_opted_out_outing_is_left_alone(self):
        self.outing.auto_invite_circle_members = False
        self.outing.save()
        self.add_to_circle(self.newbie)
        self.assert_invited(self.outing, self.newbie, False)
        self.login(self.newbie)
        self.assertEqual(self.client.get(self.outing.get_absolute_url()).status_code, 404)

    def test_past_completed_and_archived_outings_are_skipped(self):
        past = self.make_outing(
            title="Past", circle=self.circle, auto_invite_circle_members=True,
            proposed_date=date.today() - timedelta(days=2),
        )
        completed = self.make_outing(
            title="Done", circle=self.circle, auto_invite_circle_members=True,
            status=Outing.COMPLETED,
        )
        archived = self.make_outing(
            title="Archived", circle=self.circle, auto_invite_circle_members=True,
            archived_at=timezone.now(),
        )
        self.add_to_circle(self.newbie)
        for outing in (past, completed, archived):
            self.assert_invited(outing, self.newbie, False)
        self.assert_invited(self.outing, self.newbie)

    def test_multi_day_outing_in_progress_still_counts(self):
        ongoing = self.make_outing(
            title="Trip", circle=self.circle, auto_invite_circle_members=True,
            proposed_date=date.today() - timedelta(days=1), end_date=future(2),
        )
        self.add_to_circle(self.newbie)
        self.assert_invited(ongoing, self.newbie)

    def test_other_circles_and_standalone_outings_untouched(self):
        other = Circle.objects.create(name="Other", owner=self.owner)
        other_outing = self.make_outing(title="Other", circle=other, auto_invite_circle_members=True)
        standalone = self.make_outing(title="Solo", auto_invite_circle_members=True)
        self.add_to_circle(self.newbie)
        self.assert_invited(other_outing, self.newbie, False)
        self.assert_invited(standalone, self.newbie, False)

    def test_outings_organized_by_a_member_are_included(self):
        by_friend = self.make_outing(
            title="Friend's", owner=self.friend, circle=self.circle, auto_invite_circle_members=True
        )
        self.add_to_circle(self.newbie)
        self.assert_invited(by_friend, self.newbie)

    def test_skipped_when_organizer_has_left_the_circle(self):
        by_friend = self.make_outing(
            title="Friend's", owner=self.friend, circle=self.circle, auto_invite_circle_members=True
        )
        CircleMembership.objects.filter(circle=self.circle, user=self.friend).delete()
        self.add_to_circle(self.newbie)
        self.assert_invited(by_friend, self.newbie, False)

    def test_already_invited_and_owner_are_not_reinvited(self):
        self.outing.invited_members.add(self.newbie)
        result = auto_invite_new_circle_members(
            self.circle, [self.newbie, self.owner], actor=self.owner
        )
        self.assertEqual(result, {})
        self.assertFalse(Notification.objects.exists())
        self.assertEqual(self.outing.invited_members.count(), 2)

    def test_pending_join_request_is_approved(self):
        self.outing.visibility = Outing.PUBLIC
        self.outing.save()
        request = JoinRequest.objects.create(outing=self.outing, user=self.newbie)
        self.add_to_circle(self.newbie)
        request.refresh_from_db()
        self.assertEqual(request.status, JoinRequest.APPROVED)

    def test_several_people_at_once(self):
        for person in (self.newbie, self.stranger):
            Friendship.objects.create(from_user=self.owner, to_user=person, status=Friendship.ACCEPTED)
        self.login(self.owner)
        self.client.post(
            reverse("circle_add_members", args=[self.circle.public_id]),
            {"friends": [self.newbie.pk, self.stranger.pk]},
        )
        for person in (self.newbie, self.stranger):
            self.login(person)
            self.client.post(reverse("circle_invite_accept", args=[self.circle.public_id]))
        self.assert_invited(self.outing, self.newbie)
        self.assert_invited(self.outing, self.stranger)
        self.assertEqual(
            Notification.objects.filter(kind=Notification.INVITED, outing=self.outing).count(), 2
        )


class ManualRemovalTests(AutoInviteTestCase):
    def remove_from_outing(self, user):
        self.login(self.owner)
        self.client.post(reverse("remove_member", args=[self.outing.public_id, user.pk]))

    def test_removed_member_stays_removed_after_rejoining_circle(self):
        self.remove_from_outing(self.friend)
        self.assertTrue(self.outing.excluded_members.filter(pk=self.friend.pk).exists())
        # Leaves the circle and is added back: no automatic re-invite.
        CircleMembership.objects.filter(circle=self.circle, user=self.friend).delete()
        self.add_to_circle(self.friend)
        self.assert_invited(self.outing, self.friend, False)
        self.assertFalse(
            Notification.objects.filter(recipient=self.friend, kind=Notification.INVITED).exists()
        )

    def test_direct_invite_lifts_the_exclusion(self):
        self.remove_from_outing(self.friend)
        self.client.post(
            reverse("invite_member", args=[self.outing.public_id]), {"username": "friend"}
        )
        self.assert_invited(self.outing, self.friend)
        self.assertFalse(self.outing.excluded_members.exists())

    def test_approved_join_request_lifts_the_exclusion(self):
        self.outing.visibility = Outing.PUBLIC
        self.outing.save()
        self.remove_from_outing(self.friend)
        request = JoinRequest.objects.create(outing=self.outing, user=self.friend)
        self.client.post(
            reverse("review_join_request", args=[self.outing.public_id, request.pk]),
            {"action": "approve"},
        )
        self.assertFalse(self.outing.excluded_members.exists())
        self.assertTrue(self.outing.is_participant(self.friend))

    def test_exclusion_is_per_outing(self):
        second = self.make_outing(title="Second", circle=self.circle, auto_invite_circle_members=True)
        self.remove_from_outing(self.friend)
        CircleMembership.objects.filter(circle=self.circle, user=self.friend).delete()
        self.add_to_circle(self.friend)
        self.assert_invited(self.outing, self.friend, False)
        self.assert_invited(second, self.friend)

    def test_removed_member_loses_access_to_private_outing(self):
        self.remove_from_outing(self.friend)
        self.login(self.friend)
        self.assertEqual(self.client.get(self.outing.get_absolute_url()).status_code, 404)
        self.assertEqual(
            self.client.get(reverse("outing_ics", args=[self.outing.public_id])).status_code, 404
        )


class CircleRemovalTests(AutoInviteTestCase):
    def test_leaving_the_circle_keeps_existing_outing_access(self):
        self.add_to_circle(self.newbie)
        self.login(self.newbie)
        self.client.post(
            reverse("circle_remove_member", args=[self.circle.public_id, self.newbie.pk])
        )
        self.assertFalse(self.circle.is_member(self.newbie))
        self.assert_invited(self.outing, self.newbie)
        self.assertEqual(self.client.get(self.outing.get_absolute_url()).status_code, 200)
        # Not treated as a manual removal from the outing.
        self.assertFalse(self.outing.excluded_members.exists())

    def test_owner_removing_from_circle_keeps_outing_access(self):
        self.add_to_circle(self.newbie)
        self.client.post(
            reverse("circle_remove_member", args=[self.circle.public_id, self.newbie.pk])
        )
        self.assert_invited(self.outing, self.newbie)

    def test_readding_does_not_duplicate_invites_or_notifications(self):
        self.add_to_circle(self.newbie)
        CircleMembership.objects.filter(circle=self.circle, user=self.newbie).delete()
        self.add_to_circle(self.newbie)
        self.assertEqual(
            Notification.objects.filter(recipient=self.newbie, kind=Notification.INVITED).count(), 1
        )


class AutoInviteSettingTests(AutoInviteTestCase):
    def outing_data(self, **overrides):
        data = {
            "title": "Crag day",
            "proposed_date": future(10).isoformat(),
            "visibility": Outing.PRIVATE,
        }
        data.update(overrides)
        return data

    def test_circle_outing_form_defaults_on(self):
        self.login(self.owner)
        response = self.client.get(reverse("circle_outing_create", args=[self.circle.public_id]))
        self.assertTrue(response.context["circle_options_form"]["auto_invite"].value())
        self.assertContains(response, "Auto-include new circle members")

    def test_circle_outing_create_saves_choice(self):
        self.login(self.owner)
        url = reverse("circle_outing_create", args=[self.circle.public_id])
        self.client.post(url, self.outing_data(title="Everyone", **{"circle-auto_invite": "on"}))
        self.client.post(url, self.outing_data(title="Sub-group"))
        self.assertTrue(Outing.objects.get(title="Everyone").auto_invite_circle_members)
        self.assertFalse(Outing.objects.get(title="Sub-group").auto_invite_circle_members)

    def test_outing_form_checkbox_with_circle(self):
        form = OutingForm(
            self.outing_data(circle=self.circle.pk, auto_invite_field_shown="1",
                             auto_invite_circle_members="on"),
            user=self.owner,
        )
        self.assertTrue(form.is_valid(), form.errors)
        self.assertTrue(form.cleaned_data["auto_invite_circle_members"])
        self.assertTrue(OutingForm(user=self.owner).initial["auto_invite_circle_members"])

    def test_outing_form_unticked_turns_it_off(self):
        self.login(self.owner)
        self.client.post(
            reverse("outing_update", args=[self.outing.public_id]),
            self.outing_data(title="Bouldering", circle=self.circle.pk, auto_invite_field_shown="1"),
        )
        self.outing.refresh_from_db()
        self.assertFalse(self.outing.auto_invite_circle_members)

    def test_outing_form_without_marker_keeps_value(self):
        self.login(self.owner)
        self.client.post(
            reverse("outing_update", args=[self.outing.public_id]),
            self.outing_data(title="Bouldering"),
        )
        self.outing.refresh_from_db()
        self.assertTrue(self.outing.auto_invite_circle_members)

    def test_no_circle_means_no_auto_invite(self):
        form = OutingForm(
            self.outing_data(auto_invite_field_shown="1", auto_invite_circle_members="on", circle=""),
            user=self.owner,
        )
        self.assertTrue(form.is_valid(), form.errors)
        self.assertFalse(form.cleaned_data["auto_invite_circle_members"])

    def test_detail_note_for_circle_members(self):
        self.login(self.friend)
        self.assertContains(self.client.get(self.outing.get_absolute_url()), 'data-testid="auto-invite-note"')

    def test_plan_next_carries_the_setting_with_the_circle(self):
        self.outing.proposed_date = date.today() - timedelta(days=1)
        self.outing.save()
        self.login(self.owner)
        data = {"title": "Bouldering again", "proposed_date": future(20).isoformat()}
        self.client.post(reverse("outing_plan_next", args=[self.outing.public_id]), data)
        self.assertTrue(Outing.objects.get(title="Bouldering again").auto_invite_circle_members)
        # The friend left the circle: their roll-over loses circle and setting.
        CircleMembership.objects.filter(circle=self.circle, user=self.friend).delete()
        self.login(self.friend)
        data["title"] = "Friend's roll-over"
        self.client.post(reverse("outing_plan_next", args=[self.outing.public_id]), data)
        follow = Outing.objects.get(title="Friend's roll-over")
        self.assertIsNone(follow.circle)
        self.assertFalse(follow.auto_invite_circle_members)
