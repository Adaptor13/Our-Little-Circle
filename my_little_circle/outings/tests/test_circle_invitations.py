"""Consent-based circle membership: invite, accept, decline, cancel, re-invite."""

from django.db import IntegrityError, transaction
from django.urls import reverse

from outings.models import (
    Circle,
    CircleInvitation,
    CircleMembership,
    Friendship,
    Notification,
    Outing,
)

from .helpers import MediaTestCase, User


class InvitationTestCase(MediaTestCase):
    def setUp(self):
        self.circle = Circle.objects.create(
            name="Book club", owner=self.owner, description="Monthly reads"
        )
        CircleMembership.objects.create(circle=self.circle, user=self.owner)
        CircleMembership.objects.create(circle=self.circle, user=self.friend)
        self.newbie = User.objects.create_user("newbie", password="x-pass-123")

    def login(self, user):
        # Flash messages live in a cookie: drop the previous user's toasts
        # when this one test client switches accounts.
        self.client.cookies.pop("messages", None)
        super().login(user)

    def url(self, name, *extra, circle=None):
        return reverse(name, args=[(circle or self.circle).public_id, *extra])

    def invite(self, username="newbie", as_user=None):
        self.login(as_user or self.owner)
        return self.client.post(self.url("circle_add_members"), {"username": username})

    def accept(self, user=None):
        self.login(user or self.newbie)
        return self.client.post(self.url("circle_invite_accept"))

    def decline(self, user=None):
        self.login(user or self.newbie)
        return self.client.post(self.url("circle_invite_decline"))

    def invitation(self, user=None):
        return CircleInvitation.objects.get(circle=self.circle, user=user or self.newbie)


class InviteTests(InvitationTestCase):
    def test_invite_creates_pending_invitation_not_membership(self):
        response = self.invite()
        self.assertRedirects(response, self.circle.get_absolute_url())
        invitation = self.invitation()
        self.assertEqual(invitation.status, CircleInvitation.PENDING)
        self.assertEqual(invitation.invited_by, self.owner)
        self.assertFalse(self.circle.is_member(self.newbie))
        messages = " ".join(str(m) for m in response.wsgi_request._messages)
        self.assertIn("once they accept", messages)

    def test_invitee_is_notified_with_link_to_circle_list(self):
        self.invite()
        note = Notification.objects.get(recipient=self.newbie)
        self.assertEqual(note.kind, Notification.CIRCLE_INVITED)
        self.assertEqual(note.actor, self.owner)
        self.assertEqual(note.url, reverse("circle_list") + "#invites")
        self.assertIn("Book club", note.message)

    def test_pending_invitee_has_no_member_access(self):
        self.invite()
        self.login(self.newbie)
        self.assertFalse(Circle.objects.for_member(self.newbie).exists())
        self.assertEqual(self.client.get(self.circle.get_absolute_url()).status_code, 404)
        self.assertEqual(
            self.client.post(self.url("circle_idea_create"), {"title": "Sneaky"}).status_code, 404
        )
        self.assertEqual(self.client.get(self.url("circle_outing_create")).status_code, 404)

    def test_duplicate_pending_invite_is_rejected(self):
        self.invite()
        response = self.invite()
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "already has an invitation waiting")
        self.assertEqual(CircleInvitation.objects.count(), 1)
        self.assertEqual(Notification.objects.filter(recipient=self.newbie).count(), 1)

    def test_pending_friends_are_not_offered_again(self):
        Friendship.objects.create(from_user=self.owner, to_user=self.newbie, status=Friendship.ACCEPTED)
        Friendship.objects.create(from_user=self.owner, to_user=self.stranger, status=Friendship.ACCEPTED)
        self.invite()
        form = self.client.get(self.url("circle_add_members")).context["form"]
        self.assertEqual(list(form.fields["friends"].queryset), [self.stranger])

    def test_one_row_per_user_per_circle(self):
        CircleInvitation.objects.create(circle=self.circle, user=self.newbie)
        with self.assertRaises(IntegrityError), transaction.atomic():
            CircleInvitation.objects.create(circle=self.circle, user=self.newbie)

    def test_existing_member_cannot_be_invited(self):
        response = self.invite("friend")
        self.assertContains(response, "already in this circle")
        self.assertFalse(CircleInvitation.objects.exists())

    def test_only_the_owner_can_invite(self):
        response = self.invite(as_user=self.friend)
        self.assertEqual(response.status_code, 404)
        self.assertFalse(CircleInvitation.objects.exists())


class AcceptTests(InvitationTestCase):
    def test_accept_creates_membership(self):
        self.invite()
        response = self.accept()
        self.assertRedirects(response, self.circle.get_absolute_url())
        self.assertTrue(self.circle.is_member(self.newbie))
        membership = CircleMembership.objects.get(circle=self.circle, user=self.newbie)
        self.assertEqual(membership.added_by, self.owner)
        invitation = self.invitation()
        self.assertEqual(invitation.status, CircleInvitation.ACCEPTED)
        self.assertIsNotNone(invitation.responded_at)
        self.assertEqual(self.client.get(self.circle.get_absolute_url()).status_code, 200)

    def test_owner_is_told_who_joined(self):
        self.invite()
        self.accept()
        note = Notification.objects.get(recipient=self.owner)
        self.assertEqual(note.kind, Notification.CIRCLE_JOINED)
        self.assertEqual(note.actor, self.newbie)
        self.assertEqual(note.url, self.circle.get_absolute_url())

    def test_accept_triggers_auto_invites(self):
        outing = self.make_outing(title="Reading picnic", circle=self.circle, auto_invite_circle_members=True)
        self.invite()
        self.assertFalse(outing.invited_members.filter(pk=self.newbie.pk).exists())
        response = self.accept()
        self.assertTrue(outing.invited_members.filter(pk=self.newbie.pk).exists())
        note = Notification.objects.get(recipient=self.newbie, kind=Notification.INVITED)
        self.assertEqual(note.actor, self.owner)
        messages = " ".join(str(m) for m in response.wsgi_request._messages)
        self.assertIn("You joined Book club", messages)
        self.assertIn("also invited to 1 upcoming circle outing", messages)

    def test_accept_without_invitation_is_404(self):
        self.login(self.newbie)
        self.assertEqual(self.client.post(self.url("circle_invite_accept")).status_code, 404)
        self.assertFalse(self.circle.is_member(self.newbie))

    def test_someone_elses_invitation_cannot_be_accepted(self):
        self.invite()
        response = self.accept(user=self.stranger)
        self.assertEqual(response.status_code, 404)
        self.assertFalse(self.circle.is_member(self.stranger))
        self.assertEqual(self.invitation().status, CircleInvitation.PENDING)

    def test_accept_twice_is_404_and_harmless(self):
        self.invite()
        self.accept()
        self.assertEqual(self.accept().status_code, 404)
        self.assertEqual(CircleMembership.objects.filter(user=self.newbie).count(), 1)

    def test_accept_and_decline_need_post(self):
        self.invite()
        self.login(self.newbie)
        self.assertEqual(self.client.get(self.url("circle_invite_accept")).status_code, 405)
        self.assertEqual(self.client.get(self.url("circle_invite_decline")).status_code, 405)

    def test_anonymous_is_sent_to_login(self):
        self.invite()
        self.client.logout()
        response = self.client.post(self.url("circle_invite_accept"))
        self.assertTrue(response["Location"].startswith(reverse("login")))
        self.assertFalse(self.circle.is_member(self.newbie))


class DeclineAndCancelTests(InvitationTestCase):
    def test_decline_is_quiet_and_grants_nothing(self):
        self.invite()
        response = self.decline()
        self.assertRedirects(response, reverse("circle_list"))
        self.assertEqual(self.invitation().status, CircleInvitation.DECLINED)
        self.assertFalse(self.circle.is_member(self.newbie))
        self.assertFalse(Notification.objects.filter(recipient=self.owner).exists())

    def test_owner_cancels_pending_invitation(self):
        self.invite()
        response = self.client.post(self.url("circle_invite_cancel", self.newbie.pk))
        self.assertRedirects(response, self.circle.get_absolute_url())
        self.assertEqual(self.invitation().status, CircleInvitation.CANCELLED)
        self.assertEqual(self.accept().status_code, 404)
        self.assertFalse(self.circle.is_member(self.newbie))

    def test_cancel_honours_safe_next(self):
        self.invite()
        response = self.client.post(
            self.url("circle_invite_cancel", self.newbie.pk),
            {"next": self.url("circle_add_members")},
        )
        self.assertRedirects(response, self.url("circle_add_members"))

    def test_only_owner_can_cancel(self):
        self.invite()
        for user in (self.friend, self.newbie, self.stranger):
            self.login(user)
            response = self.client.post(self.url("circle_invite_cancel", self.newbie.pk))
            self.assertEqual(response.status_code, 404, user.username)
        self.assertEqual(self.invitation().status, CircleInvitation.PENDING)

    def test_cancel_without_pending_invitation_is_404(self):
        self.login(self.owner)
        response = self.client.post(self.url("circle_invite_cancel", self.newbie.pk))
        self.assertEqual(response.status_code, 404)

    def test_deleting_the_circle_deletes_invitations(self):
        self.invite()
        self.client.post(self.url("circle_delete"))
        self.assertFalse(CircleInvitation.objects.exists())


class ReinviteTests(InvitationTestCase):
    def assert_pending_again(self):
        invitation = self.invitation()
        self.assertEqual(invitation.status, CircleInvitation.PENDING)
        self.assertIsNone(invitation.responded_at)
        self.assertEqual(CircleInvitation.objects.filter(user=self.newbie).count(), 1)

    def test_reinvite_after_decline(self):
        self.invite()
        self.decline()
        response = self.invite()
        self.assertRedirects(response, self.circle.get_absolute_url())
        self.assert_pending_again()
        self.assertEqual(
            Notification.objects.filter(recipient=self.newbie, kind=Notification.CIRCLE_INVITED).count(), 2
        )
        self.accept()
        self.assertTrue(self.circle.is_member(self.newbie))

    def test_reinvite_after_cancel(self):
        self.invite()
        self.client.post(self.url("circle_invite_cancel", self.newbie.pk))
        self.invite()
        self.assert_pending_again()

    def test_reinvite_after_leaving(self):
        self.invite()
        self.accept()
        self.client.post(self.url("circle_remove_member", self.newbie.pk))
        self.assertFalse(self.circle.is_member(self.newbie))
        self.invite()
        self.assert_pending_again()
        self.assertFalse(self.circle.is_member(self.newbie))
        self.accept()
        self.assertTrue(self.circle.is_member(self.newbie))

    def test_legacy_members_without_invitation_rows_keep_working(self):
        # Members added before invitations existed have no CircleInvitation.
        self.login(self.friend)
        self.assertEqual(self.client.get(self.circle.get_absolute_url()).status_code, 200)
        self.assertFalse(CircleInvitation.objects.filter(user=self.friend).exists())


class InvitationPagesTests(InvitationTestCase):
    def test_circle_list_shows_pending_invitations_to_the_invitee(self):
        self.invite()
        self.login(self.newbie)
        response = self.client.get(reverse("circle_list"))
        self.assertContains(response, 'data-testid="circle-invitations"')
        self.assertContains(response, "Book club")
        self.assertContains(response, "Monthly reads")
        self.assertContains(response, "owner invited you")
        self.assertContains(response, "2 members so far")
        self.assertContains(response, self.url("circle_invite_accept"))
        self.assertContains(response, self.url("circle_invite_decline"))

    def test_no_invitation_section_without_pending_invites(self):
        self.invite()
        self.decline()
        response = self.client.get(reverse("circle_list"))
        self.assertNotContains(response, 'data-testid="circle-invitations"')

    def test_others_never_see_the_invitation(self):
        self.invite()
        self.login(self.stranger)
        self.assertNotContains(self.client.get(reverse("circle_list")), "Book club")

    def test_owner_sees_pending_invites_with_cancel(self):
        self.invite()
        response = self.client.get(self.circle.get_absolute_url())
        self.assertContains(response, 'data-testid="circle-pending-invites"')
        self.assertContains(response, self.url("circle_invite_cancel", self.newbie.pk))
        response = self.client.get(self.url("circle_add_members"))
        self.assertContains(response, 'data-testid="pending-invites"')

    def test_members_do_not_see_pending_invites(self):
        self.invite()
        self.login(self.friend)
        response = self.client.get(self.circle.get_absolute_url())
        self.assertNotContains(response, 'data-testid="circle-pending-invites"')
        self.assertNotContains(response, "newbie")

    def test_notification_page_renders_new_kinds(self):
        self.invite()
        self.accept()
        self.login(self.owner)
        self.assertContains(self.client.get(reverse("notification_list")), "joined your circle")
        self.login(self.newbie)
        self.assertContains(self.client.get(reverse("notification_list")), "invited you to join")

    def test_invite_page_copy(self):
        self.login(self.owner)
        response = self.client.get(self.url("circle_add_members"))
        self.assertContains(response, "Invite people")
        self.assertContains(response, "Send invitations")


class InvitationOutingAccessTests(InvitationTestCase):
    def test_pending_invitee_gets_no_outing_access(self):
        outing = self.make_outing(title="Members only", circle=self.circle, auto_invite_circle_members=True)
        self.invite()
        self.login(self.newbie)
        self.assertEqual(self.client.get(outing.get_absolute_url()).status_code, 404)
        self.assertFalse(Outing.objects.plannable_by(self.newbie).exists())
