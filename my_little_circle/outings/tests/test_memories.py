"""The shared Memories album: when it opens, who can do what, and its files."""

import importlib
import os

from django.apps import apps
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from my_little_circle.env import env_int
from outings.forms import MemoryUploadForm, OutingForm
from outings.memory_views import add_memories
from outings.models import JoinRequest, Outing, OutingImage

from .helpers import MediaTestCase, User, future, make_image
from .test_images import jpeg_with_exif

MIGRATION = importlib.import_module("outings.migrations.0026_memories_uploaded_by")


def past(days=1):
    return future(-days)


def media_path(name):
    return os.path.join(settings.MEDIA_ROOT, name)


class AlbumTestCase(MediaTestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.approved = User.objects.create_user("approved")

    def album(self, **kwargs):
        """A public outing with the organizer, an invited friend and an approved
        requester. Completed (so open) unless told otherwise."""
        kwargs.setdefault("proposed_date", future(0))
        kwargs.setdefault("status", Outing.COMPLETED)
        outing = self.make_outing(visibility=kwargs.pop("visibility", Outing.PUBLIC), **kwargs)
        outing.invited_members.add(self.friend)
        JoinRequest.objects.create(outing=outing, user=self.approved, status=JoinRequest.APPROVED)
        return outing

    def photo(self, outing, user=None, **kwargs):
        photo = OutingImage.objects.create(
            outing=outing, image=make_image(), uploaded_by=user or self.friend, **kwargs
        )
        photo.generate_thumbnail()
        return photo

    def upload(self, outing, *images, user=None, **data):
        self.login(user or self.friend)
        return self.client.post(
            reverse("outing_memory_add", args=[outing.public_id]),
            {"photos": list(images) or [make_image()], **data}, follow=True,
        )

    def page(self, outing, user):
        self.login(user)
        return self.client.get(outing.get_absolute_url())


class UnlockRuleTests(AlbumTestCase):
    def unlocked(self, **kwargs):
        return Outing(owner=self.owner, title="x", **kwargs).memories_unlocked

    def test_completed_status_opens_the_album_whatever_the_date(self):
        for when in (past(), future(0), future(5), None):
            with self.subTest(when):
                self.assertTrue(self.unlocked(status=Outing.COMPLETED, proposed_date=when))

    def test_date_opens_the_album_the_day_after_a_single_day_outing(self):
        for status in (Outing.PLANNED, Outing.CONFIRMED):
            self.assertFalse(self.unlocked(status=status, proposed_date=future(1)))
            self.assertFalse(self.unlocked(status=status, proposed_date=future(0)), "still today")
            self.assertTrue(self.unlocked(status=status, proposed_date=past(1)))

    def test_end_date_counts_when_there_is_one(self):
        self.assertFalse(self.unlocked(proposed_date=past(3), end_date=future(0)))
        self.assertTrue(self.unlocked(proposed_date=past(3), end_date=past(1)))

    def test_no_date_needs_the_status(self):
        self.assertFalse(self.unlocked(proposed_date=None))
        self.assertIsNone(Outing().memories_open_on)

    def test_open_on_is_the_day_after_the_last_day(self):
        self.assertEqual(Outing(proposed_date=future(1), end_date=future(3)).memories_open_on, future(4))

    def test_upload_works_on_a_past_outing_nobody_completed(self):
        outing = self.album(status=Outing.PLANNED, proposed_date=past())
        self.assertContains(self.upload(outing), "1 photo added to the album.")

    def test_locked_upload_is_refused(self):
        outing = self.album(status=Outing.CONFIRMED, proposed_date=future(2))
        response = self.upload(outing, user=self.owner)
        self.assertContains(response, "The album opens after the outing")
        self.assertFalse(OutingImage.objects.exists())

    def test_locked_page_says_when_it_opens_and_has_no_form(self):
        outing = self.album(status=Outing.PLANNED, proposed_date=future(2))
        response = self.page(outing, self.friend)
        self.assertContains(response, 'data-testid="memories-locked"')
        self.assertNotContains(response, 'data-testid="memory-form"')

    def test_marking_completed_from_the_page_opens_it(self):
        outing = self.album(status=Outing.CONFIRMED, proposed_date=future(0))
        self.assertNotContains(self.page(outing, self.friend), 'data-testid="memory-form"')
        self.login(self.owner)
        self.client.post(reverse("outing_set_status", args=[outing.public_id]), {"status": "completed"})
        self.assertContains(self.page(outing, self.friend), 'data-testid="memory-form"')


class RollbackTests(AlbumTestCase):
    """Going back to Planned closes the album and never loses a photo."""

    def assert_locked_with_photo(self, outing, photo, paths):
        outing.refresh_from_db()
        self.assertFalse(outing.memories_unlocked)
        self.assertEqual(list(outing.images.all()), [photo])
        for path in paths:
            self.assertTrue(os.path.exists(path), path)
        page = self.page(outing, self.friend)
        self.assertContains(page, photo.thumbnail.url)
        self.assertContains(page, 'data-testid="memories-locked"')
        self.assertNotContains(page, 'data-testid="memory-form"')
        self.upload(outing)
        self.assertEqual(outing.images.count(), 1)

    def start(self):
        # Mid-trip: started yesterday, ends in two days.
        outing = self.album(proposed_date=past(), end_date=future(2))
        self.upload(outing, caption="Day one")
        photo = outing.images.get()
        return outing, photo, [media_path(name) for name, _storage in photo.media_files()]

    def test_status_button(self):
        outing, photo, paths = self.start()
        self.login(self.owner)
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse("outing_set_status", args=[outing.public_id]), {"status": "planned"})
        self.assert_locked_with_photo(outing, photo, paths)

        self.login(self.owner)
        self.client.post(reverse("outing_set_status", args=[outing.public_id]), {"status": "completed"})
        self.assertContains(self.upload(outing), "1 photo added to the album.")
        self.assertEqual(outing.images.count(), 2)

    def test_edit_form_moving_the_date_into_the_future(self):
        outing, photo, paths = self.start()
        self.login(self.owner)
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(reverse("outing_update", args=[outing.public_id]), {
                "title": "Postponed", "proposed_date": future(10).isoformat(),
                "visibility": Outing.PUBLIC, "status": Outing.PLANNED,
            })
        self.assertEqual(response.status_code, 302)
        self.assert_locked_with_photo(outing, photo, paths)

    def test_future_dated_completed_outing_rolls_back_too(self):
        outing = self.album(proposed_date=future(5))
        self.upload(outing)
        photo = outing.images.get()
        paths = [media_path(name) for name, _storage in photo.media_files()]
        self.login(self.owner)
        self.client.post(reverse("outing_set_status", args=[outing.public_id]), {"status": "planned"})
        self.assert_locked_with_photo(outing, photo, paths)

    def test_uploader_can_still_fix_or_remove_a_photo_while_locked(self):
        outing, photo, _paths = self.start()
        Outing.objects.filter(pk=outing.pk).update(status=Outing.PLANNED)
        self.login(self.friend)
        self.client.post(reverse("outing_memory_caption", args=[outing.public_id, photo.pk]), {"alt_text": "New"})
        photo.refresh_from_db()
        self.assertEqual(photo.alt_text, "New")
        self.client.post(reverse("outing_memory_delete", args=[outing.public_id, photo.pk]))
        self.assertFalse(OutingImage.objects.exists())


class UploadPermissionTests(AlbumTestCase):
    def test_every_kind_of_participant_can_upload_and_is_credited(self):
        outing = self.album()
        for user in (self.owner, self.friend, self.approved):
            with self.subTest(user.username):
                response = self.upload(outing, user=user, caption="  By   the lake ")
                self.assertRedirects(response, outing.get_absolute_url() + "#memories")
                photo = outing.images.last()
                self.assertEqual(photo.uploaded_by, user)
                self.assertEqual(photo.alt_text, "By the lake")
                self.assertContains(response, f"Added by {user.username}")

    def test_everyone_else_gets_404(self):
        outing = self.album()
        declined = User.objects.create_user("declined")
        JoinRequest.objects.create(outing=outing, user=self.stranger)  # pending
        JoinRequest.objects.create(outing=outing, user=declined, status=JoinRequest.REJECTED)
        for user in (self.stranger, declined):
            self.login(user)
            response = self.client.post(
                reverse("outing_memory_add", args=[outing.public_id]), {"photos": [make_image()]}
            )
            self.assertEqual(response.status_code, 404)
        self.assertFalse(OutingImage.objects.exists())

    def test_approved_member_is_locked_out_if_the_outing_turns_private(self):
        outing = self.album(visibility=Outing.PRIVATE)
        self.login(self.approved)
        url = reverse("outing_memory_add", args=[outing.public_id])
        self.assertEqual(self.client.post(url, {"photos": [make_image()]}).status_code, 404)

    def test_anonymous_goes_to_login_and_get_is_refused(self):
        outing = self.album()
        photo = self.photo(outing)
        for name, args in (("add", []), ("caption", [photo.pk]), ("delete", [photo.pk])):
            url = reverse(f"outing_memory_{name}", args=[outing.public_id, *args])
            self.client.logout()
            self.assertEqual(self.client.post(url).status_code, 302)
            self.login(self.owner)
            self.assertEqual(self.client.get(url).status_code, 405)

    def test_archived_outing_takes_no_photos_or_captions_but_allows_removal(self):
        outing = self.album(archived_at=timezone.now())
        photo = self.photo(outing, alt_text="Old")
        self.assertContains(self.upload(outing), 'data-testid="memories-archived"')
        self.assertEqual(outing.images.count(), 1)
        self.client.post(reverse("outing_memory_caption", args=[outing.public_id, photo.pk]), {"alt_text": "New"})
        photo.refresh_from_db()
        self.assertEqual(photo.alt_text, "Old")
        self.client.post(reverse("outing_memory_delete", args=[outing.public_id, photo.pk]))
        self.assertFalse(outing.images.exists())


class ManagePermissionTests(AlbumTestCase):
    def setUp(self):
        self.outing = self.album()
        self.mine = self.photo(self.outing, user=self.friend, alt_text="Friend's")

    def caption(self, user, photo, text="Changed"):
        self.login(user)
        return self.client.post(
            reverse("outing_memory_caption", args=[self.outing.public_id, photo.pk]), {"alt_text": text}
        )

    def delete(self, user, photo, outing=None):
        self.login(user)
        return self.client.post(
            reverse("outing_memory_delete", args=[(outing or self.outing).public_id, photo.pk])
        )

    def test_uploader_and_organizer_can_edit_and_delete(self):
        for user in (self.friend, self.owner):
            with self.subTest(user.username):
                photo = self.photo(self.outing, user=self.friend)
                self.assertEqual(self.caption(user, photo, "  A   new one ").status_code, 302)
                photo.refresh_from_db()
                self.assertEqual(photo.alt_text, "A new one")
                self.assertEqual(photo.uploaded_by, self.friend)
                self.assertEqual(self.delete(user, photo).status_code, 302)
                self.assertFalse(OutingImage.objects.filter(pk=photo.pk).exists())

    def test_other_participants_and_strangers_cannot(self):
        for user in (self.approved, self.stranger):
            with self.subTest(user.username):
                self.assertEqual(self.caption(user, self.mine).status_code, 404)
                self.assertEqual(self.delete(user, self.mine).status_code, 404)
        self.mine.refresh_from_db()
        self.assertEqual(self.mine.alt_text, "Friend's")

    def test_uploader_cannot_touch_the_organizers_photo(self):
        theirs = self.photo(self.outing, user=self.owner)
        self.assertEqual(self.caption(self.friend, theirs).status_code, 404)
        self.assertEqual(self.delete(self.friend, theirs).status_code, 404)

    def test_photo_id_must_belong_to_the_outing_in_the_url(self):
        other = self.make_outing(owner=self.stranger, visibility=Outing.PUBLIC)
        self.assertEqual(self.delete(self.stranger, self.mine, outing=other).status_code, 404)
        self.assertTrue(OutingImage.objects.filter(pk=self.mine.pk).exists())

    def test_buttons_show_only_where_they_work(self):
        url = reverse("outing_memory_delete", args=[self.outing.public_id, self.mine.pk])
        for user, shown in ((self.owner, True), (self.friend, True), (self.approved, False)):
            with self.subTest(user.username):
                self.assertEqual(url in self.page(self.outing, user).content.decode(), shown)

    def test_too_long_caption_is_refused(self):
        self.caption(self.friend, self.mine, "x" * 201)
        self.mine.refresh_from_db()
        self.assertEqual(self.mine.alt_text, "Friend's")

    def test_photo_outlives_its_uploaders_account(self):
        self.friend.delete()
        self.mine.refresh_from_db()
        self.assertIsNone(self.mine.uploaded_by)
        self.assertContains(self.page(self.outing, self.owner), "Added by a former member")

    def test_removing_a_member_keeps_their_photos(self):
        self.login(self.owner)
        self.client.post(reverse("remove_member", args=[self.outing.public_id, self.friend.pk]))
        self.assertTrue(OutingImage.objects.filter(pk=self.mine.pk).exists())


class ValidationTests(AlbumTestCase):
    def assert_refused(self, response, text):
        self.assertContains(response, text)
        self.assertFalse(OutingImage.objects.exists())

    def test_bad_files_are_refused_and_nothing_is_saved(self):
        outing = self.album()
        fake = SimpleUploadedFile("evil.png", b"not an image", content_type="image/png")
        self.assert_refused(self.upload(outing, make_image(), fake), "Upload a valid image")
        self.assert_refused(self.upload(outing, make_image("x.bmp", fmt="BMP")), "bmp")
        big = SimpleUploadedFile("big.png", b"0" * (5 * 1024 * 1024 + 1), content_type="image/png")
        self.assert_refused(self.upload(outing, big), "5 MB or smaller")

    def test_empty_upload(self):
        outing = self.album()
        self.login(self.friend)
        response = self.client.post(reverse("outing_memory_add", args=[outing.public_id]), {}, follow=True)
        self.assert_refused(response, "Choose at least one photo.")

    def test_location_data_is_stripped_and_a_thumbnail_made(self):
        outing = self.album()
        self.upload(outing, jpeg_with_exif())
        photo = outing.images.get()
        with Image.open(media_path(photo.image.name)) as image:
            self.assertEqual(dict(image.getexif()), {})
        self.assertTrue(os.path.exists(media_path(photo.thumbnail.name)))

    def test_one_upload_takes_at_most_ten(self):
        images = [make_image(f"{i}.png") for i in range(settings.MEMORIES_PER_UPLOAD + 1)]
        self.assert_refused(self.upload(self.album(), *images), "no more than 10")

    @override_settings(MEMORIES_MAX_PER_OUTING=3)
    def test_album_limit_counts_everyones_photos(self):
        outing = self.album()
        self.photo(outing, user=self.owner)
        self.photo(outing, user=self.friend)
        self.assertEqual(outing.remaining_memory_slots(), 1)
        self.assertContains(self.upload(outing, make_image(), make_image()), "no more than 1 image")
        self.assertContains(self.upload(outing), 'data-testid="memories-full"')
        self.assertContains(self.upload(outing, user=self.owner), "This album is full.")
        self.assertEqual(outing.images.count(), 3)

    @override_settings(MEMORIES_MAX_PER_OUTING=2)
    def test_limit_is_checked_again_when_saving(self):
        outing = self.album()
        form = MemoryUploadForm({}, {}, outing=outing)
        self.assertEqual(form.fields["photos"].max_files, 2)
        self.photo(outing)  # someone else got there first
        self.assertEqual(add_memories(outing, self.friend, [make_image(), make_image()]), 1)
        self.assertEqual(outing.images.count(), 2)

    @override_settings(MEMORIES_MAX_PER_OUTING=1)
    def test_lowering_the_limit_keeps_existing_photos(self):
        outing = self.album()
        self.photo(outing)
        self.photo(outing)
        self.assertEqual(outing.remaining_memory_slots(), 0)
        self.assertContains(self.page(outing, self.friend), 'data-testid="memories-full"')
        self.assertEqual(outing.images.count(), 2)


class FileCleanupTests(AlbumTestCase):
    def test_deleting_a_photo_removes_its_files_and_empty_folder(self):
        outing = self.album()
        first, second = self.photo(outing), self.photo(outing)
        for photo, folder_left in ((first, True), (second, False)):
            paths = [media_path(name) for name, _storage in photo.media_files()]
            self.assertEqual(len(paths), 2)
            self.login(self.friend)
            with self.captureOnCommitCallbacks(execute=True):
                self.client.post(reverse("outing_memory_delete", args=[outing.public_id, photo.pk]))
            self.assertFalse(any(os.path.exists(path) for path in paths))
            self.assertEqual(os.path.exists(media_path(f"outing_images/{outing.pk}")), folder_left)

    def test_deleting_the_outing_removes_everyones_files(self):
        outing = self.album(banner_image=make_image())
        self.photo(outing, user=self.owner)
        self.photo(outing, user=self.friend)
        paths = [media_path(name) for name, _storage in outing.media_files()]
        self.assertEqual(len(paths), 5)  # banner, 2 photos, 2 thumbnails
        self.login(self.owner)
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse("outing_delete", args=[outing.public_id]))
        self.assertFalse(any(os.path.exists(path) for path in paths))
        self.assertFalse(os.path.exists(media_path(f"outing_images/{outing.pk}")))


class VisibilityTests(AlbumTestCase):
    def test_only_participants_see_the_album(self):
        outing = self.album()
        photo = self.photo(outing, alt_text="Group hug")
        for user in (self.owner, self.friend, self.approved):
            self.assertContains(self.page(outing, user), photo.thumbnail.url)
        page = self.page(outing, self.stranger)
        self.assertNotContains(page, 'id="memories"')
        self.assertNotContains(page, "Group hug")
        self.client.logout()
        self.assertNotContains(self.client.get(outing.get_absolute_url()), photo.image.url)

    def test_cards_and_page_cover_use_the_banner_never_a_memory(self):
        plain, with_banner = self.album(title="Plain"), self.album(title="Bannered", banner_image=make_image())
        photos = [self.photo(plain), self.photo(with_banner)]
        self.login(self.owner)
        response = self.client.get(reverse("outing_list"), {"visibility": "mine", "when": "past"})
        self.assertContains(response, with_banner.banner_image.url)
        for photo in photos:
            self.assertNotContains(response, photo.thumbnail.url)
        self.assertContains(self.page(plain, self.owner), "detail-cover-placeholder")

    def test_photo_without_caption_still_has_alt_text(self):
        outing = self.album()
        self.photo(outing)
        self.assertContains(self.page(outing, self.owner), 'alt="Photo added by friend"')

    def test_caption_is_escaped(self):
        outing = self.album()
        self.photo(outing, alt_text='"><script>x</script>')
        self.assertNotContains(self.page(outing, self.owner), "<script>x</script>")


class PlanningFormTests(AlbumTestCase):
    """Create and edit are about the plan: banner only."""

    def test_form_has_a_banner_and_no_gallery(self):
        form = OutingForm()
        self.assertIn("banner_image", form.fields)
        self.assertNotIn("outing_images", form.fields)
        self.login(self.owner)
        outing = self.album()
        for url in (reverse("outing_create"), reverse("outing_update", args=[outing.public_id])):
            response = self.client.get(url)
            self.assertContains(response, 'name="banner_image"')
            self.assertNotContains(response, 'name="outing_images"')
            self.assertNotContains(response, 'name="photos"')

    def test_gallery_files_posted_to_create_or_edit_are_ignored(self):
        self.login(self.owner)
        data = {"title": "Trip", "proposed_date": future().isoformat(), "visibility": Outing.PRIVATE}
        self.client.post(reverse("outing_create"), {**data, "outing_images": [make_image()]})
        outing = Outing.objects.get(title="Trip")
        self.client.post(
            reverse("outing_update", args=[outing.public_id]), {**data, "outing_images": [make_image()]}
        )
        self.assertFalse(OutingImage.objects.exists())


class MigrationTests(AlbumTestCase):
    def test_existing_photos_are_credited_to_the_organizer(self):
        mine = OutingImage.objects.create(outing=self.album(), image="outing_images/1/a.png")
        theirs = OutingImage.objects.create(
            outing=self.make_outing(owner=self.stranger), image="outing_images/2/b.png"
        )
        known = OutingImage.objects.create(
            outing=mine.outing, image="outing_images/1/c.png", uploaded_by=self.friend
        )
        MIGRATION.credit_organizers(apps, None)
        for photo, user in ((mine, self.owner), (theirs, self.stranger), (known, self.friend)):
            photo.refresh_from_db()
            self.assertEqual(photo.uploaded_by, user)


class SettingTests(SimpleTestCase):
    def test_default_and_environment(self):
        self.assertEqual(env_int("X", 20, minimum=1, environ={}), 20)
        self.assertEqual(env_int("X", 20, minimum=1, environ={"X": " "}), 20)
        self.assertEqual(env_int("X", 20, minimum=1, environ={"X": "35"}), 35)
        for bad in ("0", "-3", "many", "2.5"):
            with self.subTest(bad), self.assertRaises(ImproperlyConfigured):
                env_int("X", 20, minimum=1, environ={"X": bad})

    def test_raw_file_cap_leaves_room_for_a_friendly_error(self):
        self.assertGreater(settings.DATA_UPLOAD_MAX_NUMBER_FILES, settings.MEMORIES_PER_UPLOAD)
