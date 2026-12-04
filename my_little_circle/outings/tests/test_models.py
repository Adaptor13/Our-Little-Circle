from django.contrib.auth.models import AnonymousUser
from django.db import IntegrityError, transaction

from outings.models import (
    Activity,
    ActivityVote,
    JoinRequest,
    Outing,
    OutingImage,
    outing_image_upload_to,
)

from .helpers import MediaTestCase


class OutingQuerySetTests(MediaTestCase):
    def setUp(self):
        self.private = self.make_outing(title="Private")
        self.public = self.make_outing(title="Public", visibility=Outing.PUBLIC)

    def test_anonymous_sees_only_public(self):
        visible = Outing.objects.visible_to(AnonymousUser())
        self.assertQuerySetEqual(visible, [self.public])

    def test_owner_sees_private_and_public(self):
        visible = set(Outing.objects.visible_to(self.owner))
        self.assertEqual(visible, {self.private, self.public})

    def test_invited_user_sees_private(self):
        self.private.invited_members.add(self.friend)
        self.assertIn(self.private, Outing.objects.visible_to(self.friend))

    def test_stranger_does_not_see_private(self):
        self.assertNotIn(self.private, Outing.objects.visible_to(self.stranger))

    def test_visible_to_has_no_duplicates(self):
        self.public.invited_members.add(self.friend)
        visible = list(Outing.objects.visible_to(self.friend))
        self.assertEqual(visible.count(self.public), 1)

    def test_participating(self):
        JoinRequest.objects.create(
            outing=self.public, user=self.friend, status=JoinRequest.APPROVED
        )
        JoinRequest.objects.create(outing=self.public, user=self.stranger)
        self.assertIn(self.public, Outing.objects.participating(self.friend))
        self.assertNotIn(self.public, Outing.objects.participating(self.stranger))
        self.assertFalse(Outing.objects.participating(AnonymousUser()).exists())


class OutingHelperTests(MediaTestCase):
    def test_permission_helpers(self):
        outing = self.make_outing(visibility=Outing.PUBLIC)
        outing.invited_members.add(self.friend)

        self.assertTrue(outing.is_owner(self.owner))
        self.assertTrue(outing.is_participant(self.owner))
        self.assertTrue(outing.is_participant(self.friend))
        self.assertFalse(outing.is_participant(self.stranger))
        self.assertFalse(outing.is_participant(AnonymousUser()))
        self.assertTrue(outing.can_view(AnonymousUser()))

        JoinRequest.objects.create(
            outing=outing, user=self.stranger, status=JoinRequest.APPROVED
        )
        self.assertTrue(outing.is_participant(self.stranger))

    def test_private_can_view(self):
        outing = self.make_outing()
        self.assertFalse(outing.can_view(AnonymousUser()))
        self.assertFalse(outing.can_view(self.stranger))
        outing.invited_members.add(self.stranger)
        self.assertTrue(outing.can_view(self.stranger))

    def test_participants_lists_owner_first_without_duplicates(self):
        outing = self.make_outing(visibility=Outing.PUBLIC)
        outing.invited_members.add(self.friend)
        JoinRequest.objects.create(
            outing=outing, user=self.friend, status=JoinRequest.APPROVED
        )
        JoinRequest.objects.create(outing=outing, user=self.stranger)  # pending
        self.assertEqual(outing.participants(), [self.owner, self.friend])

    def test_remaining_gallery_slots(self):
        outing = self.make_outing()
        self.assertEqual(outing.remaining_gallery_slots(), 5)
        OutingImage.objects.create(outing=outing, image="outing_images/x.png")
        self.assertEqual(outing.remaining_gallery_slots(), 4)
        self.assertEqual(Outing().remaining_gallery_slots(), 5)


class ConstraintTests(MediaTestCase):
    def test_one_vote_per_user_per_activity(self):
        outing = self.make_outing()
        activity = Activity.objects.create(outing=outing, name="Hike")
        ActivityVote.objects.create(activity=activity, user=self.owner)
        with self.assertRaises(IntegrityError), transaction.atomic():
            ActivityVote.objects.create(activity=activity, user=self.owner)

    def test_one_join_request_per_user_per_outing(self):
        outing = self.make_outing(visibility=Outing.PUBLIC)
        JoinRequest.objects.create(outing=outing, user=self.friend)
        with self.assertRaises(IntegrityError), transaction.atomic():
            JoinRequest.objects.create(outing=outing, user=self.friend)

    def test_activity_suggester_set_null_on_user_delete(self):
        outing = self.make_outing()
        activity = Activity.objects.create(
            outing=outing, name="Hike", suggested_by=self.friend
        )
        self.friend.delete()
        activity.refresh_from_db()
        self.assertIsNone(activity.suggested_by)


class UploadPathTests(MediaTestCase):
    def test_gallery_upload_path_is_per_outing_and_unique(self):
        photo = OutingImage(outing_id=42)
        first = outing_image_upload_to(photo, "Holiday.JPG")
        second = outing_image_upload_to(photo, "Holiday.JPG")
        self.assertTrue(first.startswith("outing_images/42/"))
        self.assertTrue(first.endswith(".jpg"))
        self.assertNotEqual(first, second)
