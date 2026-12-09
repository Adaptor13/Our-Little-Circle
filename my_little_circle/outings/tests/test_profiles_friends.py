"""Member profiles, friend requests, and inviting friends."""

from django.db import IntegrityError
from django.urls import reverse

from outings.models import (
    Friendship,
    JoinRequest,
    Notification,
    Outing,
    Profile,
    are_friends,
    display_name,
    friends_of,
)

from .helpers import MediaTestCase, User


class ProfileTests(MediaTestCase):
    def test_every_new_user_gets_a_profile(self):
        user = User.objects.create_user("newbie", password="x" * 12)
        self.assertTrue(Profile.objects.filter(user=user).exists())
        self.assertEqual(display_name(user), "newbie")

    def test_display_name_prefers_profile_name(self):
        self.owner.profile.display_name = "Olly"
        self.owner.profile.save()
        self.assertEqual(display_name(User.objects.get(pk=self.owner.pk)), "Olly")

    def test_profile_pages_need_login(self):
        url = reverse("profile_detail", args=["friend"])
        self.assertRedirects(self.client.get(url), f"{reverse('login')}?next={url}")
        self.login(self.stranger)
        self.assertEqual(self.client.get(url).status_code, 200)
        self.assertEqual(self.client.get(reverse("profile_detail", args=["nobody"])).status_code, 404)

    def test_profile_lists_only_outings_the_viewer_can_see(self):
        self.make_outing(owner=self.friend, title="Open picnic", visibility=Outing.PUBLIC)
        self.make_outing(owner=self.friend, title="Secret party")
        self.login(self.stranger)
        response = self.client.get(reverse("profile_detail", args=["friend"]))
        self.assertContains(response, "Open picnic")
        self.assertNotContains(response, "Secret party")

    def test_edit_profile_and_email(self):
        self.login(self.owner)
        response = self.client.post(reverse("profile_edit"), {
            "display_name": "Olly", "home_area": "Leeds", "bio": "Hi!",
            "email": "olly@example.com", "email_notifications": "on",
        })
        self.assertRedirects(response, reverse("profile_detail", args=["owner"]))
        self.owner.refresh_from_db()
        self.assertEqual(self.owner.email, "olly@example.com")
        self.assertEqual(self.owner.profile.display_name, "Olly")
        self.assertTrue(self.owner.profile.email_notifications)

    def test_email_notifications_need_an_address(self):
        self.login(self.owner)
        response = self.client.post(reverse("profile_edit"), {"email_notifications": "on"})
        self.assertEqual(response.status_code, 200)
        self.assertFormError(response.context["form"], "email", "Add an email address to receive notification emails.")


class FriendshipFlowTests(MediaTestCase):
    def send(self, sender, username):
        self.login(sender)
        return self.client.post(reverse("friend_request_send"), {"username": username})

    def test_request_accept_and_notifications(self):
        self.send(self.owner, "friend")
        request = Friendship.objects.get()
        self.assertEqual(request.status, Friendship.PENDING)
        self.assertTrue(Notification.objects.filter(recipient=self.friend, kind=Notification.FRIEND_REQUEST).exists())
        self.assertFalse(are_friends(self.owner, self.friend))

        self.login(self.friend)
        self.client.post(reverse("friend_request_respond", args=[request.pk]), {"action": "accept"})
        self.assertTrue(are_friends(self.owner, self.friend))
        self.assertEqual(list(friends_of(self.owner)), [self.friend])
        self.assertEqual(list(friends_of(self.friend)), [self.owner])
        self.assertTrue(Notification.objects.filter(recipient=self.owner, kind=Notification.FRIEND_ACCEPTED).exists())

    def test_sending_back_a_request_accepts_it(self):
        self.send(self.owner, "friend")
        self.send(self.friend, "OWNER")  # case-insensitive username
        self.assertEqual(Friendship.objects.count(), 1)
        self.assertTrue(are_friends(self.owner, self.friend))

    def test_duplicate_and_self_requests(self):
        self.send(self.owner, "friend")
        self.send(self.owner, "friend")
        self.assertEqual(Friendship.objects.count(), 1)
        response = self.send(self.owner, "owner")
        self.assertEqual(Friendship.objects.count(), 1)
        response = self.client.get(reverse("friend_list"))
        self.assertEqual(response.status_code, 200)

    def test_only_recipient_can_accept_and_only_sender_can_cancel(self):
        self.send(self.owner, "friend")
        request = Friendship.objects.get()
        url = reverse("friend_request_respond", args=[request.pk])
        self.client.post(url, {"action": "accept"})  # owner can't accept own request
        self.assertFalse(are_friends(self.owner, self.friend))

        self.login(self.stranger)  # outsiders get 404
        self.assertEqual(self.client.post(url, {"action": "decline"}).status_code, 404)

        self.login(self.owner)
        self.client.post(url, {"action": "cancel"})
        self.assertFalse(Friendship.objects.exists())

    def test_decline_deletes_and_remove_unfriends(self):
        self.send(self.owner, "friend")
        request = Friendship.objects.get()
        self.login(self.friend)
        self.client.post(reverse("friend_request_respond", args=[request.pk]), {"action": "decline"})
        self.assertFalse(Friendship.objects.exists())

        Friendship.objects.create(from_user=self.owner, to_user=self.friend, status=Friendship.ACCEPTED)
        self.client.post(reverse("friend_remove", args=[self.owner.pk]))
        self.assertFalse(are_friends(self.owner, self.friend))

    def test_friend_views_require_post_and_login(self):
        self.assertEqual(self.client.get(reverse("friend_list")).status_code, 302)
        self.login(self.owner)
        self.assertEqual(self.client.get(reverse("friend_request_send")).status_code, 405)

    def test_database_blocks_self_friendship(self):
        with self.assertRaises(IntegrityError):
            Friendship.objects.create(from_user=self.owner, to_user=self.owner)


class InviteFriendsTests(MediaTestCase):
    def setUp(self):
        self.outing = self.make_outing()
        Friendship.objects.create(from_user=self.owner, to_user=self.friend, status=Friendship.ACCEPTED)
        self.third = User.objects.create_user("third", password="x" * 12)
        Friendship.objects.create(from_user=self.third, to_user=self.owner, status=Friendship.ACCEPTED)
        self.login(self.owner)
        self.url = reverse("invite_member", args=[self.outing.public_id])

    def test_form_offers_friends_who_are_not_members(self):
        self.outing.invited_members.add(self.third)
        response = self.client.get(self.url)
        choices = list(response.context["form"].fields["friends"].queryset)
        self.assertEqual(choices, [self.friend])

    def test_invite_several_friends_at_once(self):
        response = self.client.post(self.url, {"friends": [self.friend.pk, self.third.pk]})
        self.assertRedirects(response, reverse("outing_detail", args=[self.outing.public_id]))
        self.assertEqual(set(self.outing.invited_members.all()), {self.friend, self.third})
        self.assertEqual(
            Notification.objects.filter(kind=Notification.INVITED, outing=self.outing).count(), 2
        )

    def test_friends_plus_username_and_pending_request_approved(self):
        self.outing.visibility = Outing.PUBLIC
        self.outing.save()
        JoinRequest.objects.create(outing=self.outing, user=self.stranger)
        self.client.post(self.url, {"friends": [self.friend.pk], "username": "stranger"})
        self.assertEqual(set(self.outing.invited_members.all()), {self.friend, self.stranger})
        self.assertEqual(JoinRequest.objects.get().status, JoinRequest.APPROVED)

    def test_cannot_invite_non_friend_through_checkboxes(self):
        response = self.client.post(self.url, {"friends": [self.stranger.pk]})
        self.assertEqual(response.status_code, 200)
        self.assertFalse(self.outing.invited_members.exists())

    def test_empty_submission_is_an_error(self):
        response = self.client.post(self.url, {})
        self.assertContains(response, "Enter a username or pick at least one friend.")
