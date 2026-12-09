"""End-to-end workflows through the views: media, membership and voting."""

import os

from django.conf import settings
from django.urls import reverse

from outings.models import Activity, ActivityVote, JoinRequest, Outing, OutingImage

from .helpers import PASSWORD, MediaTestCase, User, future, make_image


def media_path(name):
    return os.path.join(settings.MEDIA_ROOT, name)


class OutingMediaFlowTests(MediaTestCase):
    def create_outing(self, **extra):
        data = {
            "title": "Lake weekend",
            "description": "Cabins!",
            "proposed_date": future().isoformat(),
            "end_date": future(9).isoformat(),
            "visibility": Outing.PRIVATE,
            "banner_image": make_image("banner.png", color="blue"),
            "outing_images": [make_image("a.png"), make_image("b.jpg", fmt="JPEG")],
        }
        data.update(extra)
        return self.client.post(reverse("outing_create"), data)

    def test_create_with_banner_and_gallery(self):
        self.login(self.owner)
        response = self.create_outing()
        outing = Outing.objects.get()
        self.assertRedirects(response, reverse("outing_detail", args=[outing.public_id]))
        self.assertEqual(outing.owner, self.owner)
        self.assertTrue(outing.banner_image.name.startswith("outing_banners/"))
        self.assertTrue(os.path.exists(media_path(outing.banner_image.name)))

        photos = list(outing.images.all())
        self.assertEqual([p.position for p in photos], [0, 1])
        for photo in photos:
            self.assertTrue(photo.image.name.startswith(f"outing_images/{outing.id}/"))
            self.assertTrue(os.path.exists(media_path(photo.image.name)))

        detail = self.client.get(reverse("outing_detail", args=[outing.public_id]))
        self.assertContains(detail, photos[0].image.url)

    def test_invalid_create_saves_nothing(self):
        self.login(self.owner)
        response = self.create_outing(proposed_date="2000-01-01")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "cannot be in the past")
        self.assertFalse(Outing.objects.exists())
        self.assertFalse(OutingImage.objects.exists())

    def test_edit_replaces_banner_and_appends_photos(self):
        self.login(self.owner)
        with self.captureOnCommitCallbacks(execute=True):
            self.create_outing()
        outing = Outing.objects.get()
        old_banner = outing.banner_image.name

        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(
                reverse("outing_update", args=[outing.public_id]),
                {
                    "title": "Lake weekend v2",
                    "description": "",
                    "proposed_date": outing.proposed_date.isoformat(),
                    "end_date": "",
                    "visibility": Outing.PUBLIC,
                    "banner_image": make_image("new.png", color="red"),
                    "outing_images": [make_image("c.png")],
                },
            )
        self.assertRedirects(response, reverse("outing_detail", args=[outing.public_id]))
        outing.refresh_from_db()
        self.assertEqual(outing.title, "Lake weekend v2")
        self.assertNotEqual(outing.banner_image.name, old_banner)
        self.assertFalse(os.path.exists(media_path(old_banner)))
        self.assertTrue(os.path.exists(media_path(outing.banner_image.name)))
        self.assertEqual(
            list(outing.images.values_list("position", flat=True)), [0, 1, 2]
        )

    def test_edit_can_clear_banner(self):
        self.login(self.owner)
        with self.captureOnCommitCallbacks(execute=True):
            self.create_outing()
        outing = Outing.objects.get()
        old_banner = outing.banner_image.name
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(
                reverse("outing_update", args=[outing.public_id]),
                {
                    "title": outing.title,
                    "proposed_date": outing.proposed_date.isoformat(),
                    "visibility": outing.visibility,
                    "banner_image-clear": "on",
                },
            )
        outing.refresh_from_db()
        self.assertFalse(outing.banner_image)
        self.assertFalse(os.path.exists(media_path(old_banner)))

    def test_delete_single_photo_removes_file(self):
        self.login(self.owner)
        self.create_outing()
        photo = OutingImage.objects.first()
        path = media_path(photo.image.name)
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(
                reverse("outing_image_delete", args=[photo.outing.public_id, photo.id])
            )
        self.assertFalse(OutingImage.objects.filter(pk=photo.pk).exists())
        self.assertFalse(os.path.exists(path))

    def test_delete_outing_removes_all_files(self):
        self.login(self.owner)
        self.create_outing()
        outing = Outing.objects.get()
        paths = [media_path(name) for name, _ in outing.media_files()]
        # banner + 2 gallery photos + their 2 thumbnails
        self.assertEqual(len(paths), 5)

        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(reverse("outing_delete", args=[outing.public_id]))
        self.assertRedirects(response, reverse("outing_list"))
        self.assertFalse(Outing.objects.exists())
        for path in paths:
            self.assertFalse(os.path.exists(path), path)
        self.assertFalse(
            os.path.exists(media_path(f"outing_images/{outing.id}")),
            "empty gallery folder should be removed",
        )


class MembershipFlowTests(MediaTestCase):
    def setUp(self):
        self.outing = self.make_outing(visibility=Outing.PUBLIC)

    def test_join_approve_then_participate(self):
        self.login(self.friend)
        self.client.post(reverse("join_outing", args=[self.outing.public_id]))
        join_request = JoinRequest.objects.get()
        self.assertEqual(join_request.status, JoinRequest.PENDING)

        # A second click does not create a duplicate.
        self.client.post(reverse("join_outing", args=[self.outing.public_id]))
        self.assertEqual(JoinRequest.objects.count(), 1)

        self.login(self.owner)
        pending_page = self.client.get(reverse("join_request_list", args=[self.outing.public_id]))
        self.assertContains(pending_page, "friend")
        self.client.post(
            reverse("review_join_request", args=[self.outing.public_id, join_request.id]),
            {"action": "approve"},
        )
        join_request.refresh_from_db()
        self.assertEqual(join_request.status, JoinRequest.APPROVED)

        self.login(self.friend)
        response = self.client.post(
            reverse("activity_create", args=[self.outing.public_id]),
            {"name": "Sunset swim", "description": ""},
        )
        self.assertRedirects(response, reverse("outing_detail", args=[self.outing.public_id]))
        activity = Activity.objects.get()
        self.assertEqual(activity.suggested_by, self.friend)

        self.client.post(reverse("vote_activity", args=[activity.id]))
        self.assertTrue(ActivityVote.objects.filter(user=self.friend).exists())

    def test_rejected_user_cannot_participate_or_rerequest(self):
        join_request = JoinRequest.objects.create(outing=self.outing, user=self.friend)
        self.login(self.owner)
        self.client.post(
            reverse("review_join_request", args=[self.outing.public_id, join_request.id]),
            {"action": "reject"},
        )
        self.login(self.friend)
        self.assertEqual(
            self.client.get(reverse("activity_create", args=[self.outing.public_id])).status_code,
            404,
        )
        self.client.post(reverse("join_outing", args=[self.outing.public_id]))
        join_request.refresh_from_db()
        self.assertEqual(join_request.status, JoinRequest.REJECTED)

    def test_unknown_review_action_changes_nothing(self):
        join_request = JoinRequest.objects.create(outing=self.outing, user=self.friend)
        self.login(self.owner)
        self.client.post(
            reverse("review_join_request", args=[self.outing.public_id, join_request.id]),
            {"action": "maybe"},
        )
        join_request.refresh_from_db()
        self.assertEqual(join_request.status, JoinRequest.PENDING)

    def test_invite_approves_pending_request(self):
        JoinRequest.objects.create(outing=self.outing, user=self.friend)
        self.login(self.owner)
        response = self.client.post(
            reverse("invite_member", args=[self.outing.public_id]), {"username": "friend"}
        )
        self.assertRedirects(response, reverse("outing_detail", args=[self.outing.public_id]))
        self.assertTrue(self.outing.invited_members.filter(pk=self.friend.pk).exists())
        self.assertEqual(JoinRequest.objects.get().status, JoinRequest.APPROVED)

    def test_invalid_invite_rerenders_form_with_error(self):
        self.login(self.owner)
        response = self.client.post(
            reverse("invite_member", args=[self.outing.public_id]), {"username": "ghost"}
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "No account found")

    def test_invited_member_can_view_private_outing(self):
        private = self.make_outing(title="Surprise party")
        self.login(self.owner)
        self.client.post(reverse("invite_member", args=[private.public_id]), {"username": "friend"})
        self.login(self.friend)
        self.assertContains(
            self.client.get(reverse("outing_detail", args=[private.public_id])),
            "Surprise party",
        )

    def test_remove_member_revokes_access_and_votes(self):
        self.outing.invited_members.add(self.friend)
        JoinRequest.objects.create(
            outing=self.outing, user=self.friend, status=JoinRequest.APPROVED
        )
        activity = Activity.objects.create(outing=self.outing, name="Hike")
        ActivityVote.objects.create(activity=activity, user=self.friend)

        self.login(self.owner)
        self.client.post(reverse("remove_member", args=[self.outing.public_id, self.friend.id]))

        self.assertFalse(self.outing.is_participant(self.friend))
        self.assertFalse(ActivityVote.objects.exists())

    def test_owner_cannot_remove_self(self):
        self.login(self.owner)
        self.client.post(reverse("remove_member", args=[self.outing.public_id, self.owner.id]))
        self.assertTrue(Outing.objects.filter(pk=self.outing.pk).exists())


class VotingFlowTests(MediaTestCase):
    def setUp(self):
        self.outing = self.make_outing()
        self.outing.invited_members.add(self.friend)
        self.hike = Activity.objects.create(outing=self.outing, name="Hike")
        self.swim = Activity.objects.create(outing=self.outing, name="Swim")
        self.login(self.friend)

    def vote(self, activity, **data):
        return self.client.post(reverse("vote_activity", args=[activity.id]), data)

    def test_switching_vote_keeps_one_vote_per_outing(self):
        self.vote(self.hike)
        self.vote(self.swim)
        votes = ActivityVote.objects.filter(user=self.friend)
        self.assertEqual(list(votes.values_list("activity", flat=True)), [self.swim.id])

    def test_voting_again_withdraws_vote(self):
        self.vote(self.hike)
        self.vote(self.hike)
        self.assertFalse(ActivityVote.objects.exists())

    def test_votes_in_other_outings_are_independent(self):
        other = self.make_outing(title="Other")
        other.invited_members.add(self.friend)
        other_activity = Activity.objects.create(outing=other, name="Bowling")
        self.vote(self.hike)
        self.vote(other_activity)
        self.assertEqual(ActivityVote.objects.filter(user=self.friend).count(), 2)

    def test_vote_counts_shown_on_detail(self):
        self.vote(self.hike)
        self.client.force_login(self.owner)
        self.vote(self.hike)
        response = self.client.get(reverse("outing_detail", args=[self.outing.public_id]))
        hike = next(a for a in response.context["outing"].activities.all() if a.name == "Hike")
        self.assertEqual(hike.vote_count, 2)
        self.assertTrue(hike.user_has_voted)

    def test_redirect_preserves_filter_and_expanded(self):
        response = self.vote(self.hike, visibility="mine")
        self.assertEqual(
            response["Location"],
            f"{reverse('outing_list')}?expanded={self.outing.public_id}&visibility=mine",
        )
        listing = self.client.get(response["Location"])
        self.assertEqual(listing.context["expanded_outing_id"], str(self.outing.public_id))

    def test_redirect_to_next_from_detail(self):
        detail = reverse("outing_detail", args=[self.outing.public_id])
        response = self.vote(self.hike, next=detail)
        self.assertEqual(response["Location"], detail)


class RegistrationFlowTests(MediaTestCase):
    def test_register_logs_in_and_redirects(self):
        response = self.client.post(
            reverse("register"),
            {"username": "newbie", "email": "newbie@example.com", "password1": PASSWORD, "password2": PASSWORD},
        )
        self.assertRedirects(response, reverse("outing_list"))
        self.assertTrue(User.objects.filter(username="newbie").exists())
        self.assertEqual(
            int(self.client.session["_auth_user_id"]),
            User.objects.get(username="newbie").pk,
        )

    def test_login_page_renders(self):
        self.assertEqual(self.client.get(reverse("login")).status_code, 200)
