"""Upload processing (resize, EXIF stripping, thumbnails), captions and reordering."""

import os
from io import BytesIO
from io import StringIO

from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import SimpleTestCase
from django.urls import reverse
from PIL import Image

from outings.images import MAX_DIMENSION, THUMBNAIL_SIZE, make_thumbnail, optimise_upload
from outings.models import Outing, OutingImage

from .helpers import MediaTestCase, future, make_image


def jpeg_with_exif(size=(40, 20), orientation=6):
    """A JPEG with a GPS-ish EXIF block and a rotate-90 orientation tag."""
    image = Image.new("RGB", size, "red")
    exif = Image.Exif()
    exif[0x0112] = orientation  # Orientation
    exif[0x010F] = "SpyCam"  # Make
    buffer = BytesIO()
    image.save(buffer, "JPEG", exif=exif.tobytes())
    return SimpleUploadedFile("photo.jpg", buffer.getvalue(), content_type="image/jpeg")


def animated_gif():
    frames = [Image.new("RGB", (10, 10), color) for color in ("red", "green", "blue")]
    buffer = BytesIO()
    frames[0].save(buffer, "GIF", save_all=True, append_images=frames[1:], duration=100, loop=0)
    return SimpleUploadedFile("anim.gif", buffer.getvalue(), content_type="image/gif")


class OptimiseUploadTests(SimpleTestCase):
    def test_large_images_are_downscaled(self):
        result = optimise_upload(make_image("big.png", size=(MAX_DIMENSION * 2, 100)))
        with Image.open(result) as image:
            self.assertEqual(image.size, (MAX_DIMENSION, 50))
            self.assertEqual(image.format, "PNG")
        self.assertEqual(result.name, "big.png")

    def test_exif_is_applied_then_removed(self):
        result = optimise_upload(jpeg_with_exif())
        with Image.open(result) as image:
            self.assertEqual(image.size, (20, 40))  # rotated upright
            self.assertEqual(dict(image.getexif()), {})

    def test_animated_gif_is_left_untouched(self):
        upload = animated_gif()
        original = upload.read()
        result = optimise_upload(upload)
        self.assertIs(result, upload)
        self.assertEqual(result.read(), original)

    def test_thumbnail_sizes_and_formats(self):
        content, extension = make_thumbnail(make_image(size=(1600, 800)))
        self.assertEqual(extension, ".png")
        with Image.open(content) as image:
            self.assertLessEqual(max(image.size), max(THUMBNAIL_SIZE))
        _, extension = make_thumbnail(animated_gif())
        self.assertEqual(extension, ".png")
        _, extension = make_thumbnail(make_image("x.jpg", fmt="JPEG"))
        self.assertEqual(extension, ".jpg")


def media_path(name):
    return os.path.join(settings.MEDIA_ROOT, name)


class UploadFlowTests(MediaTestCase):
    def create(self, **files):
        self.login(self.owner)
        data = {"title": "Trip", "proposed_date": future().isoformat(), "visibility": Outing.PRIVATE}
        data.update(files)
        self.client.post(reverse("outing_create"), data)
        return Outing.objects.get(title="Trip")

    def test_gallery_upload_creates_thumbnails_next_to_photos(self):
        outing = self.create(outing_images=[make_image("a.png", size=(1200, 900))])
        photo = outing.images.get()
        self.assertTrue(photo.thumbnail.name.startswith(f"outing_images/{outing.pk}/"))
        self.assertTrue(photo.thumbnail.name.endswith("_thumb.png"))
        self.assertTrue(os.path.exists(media_path(photo.thumbnail.name)))
        self.assertEqual(photo.thumbnail_url, photo.thumbnail.url)

    def test_uploaded_banner_has_no_exif(self):
        outing = self.create(banner_image=jpeg_with_exif())
        with Image.open(media_path(outing.banner_image.name)) as image:
            self.assertEqual(dict(image.getexif()), {})

    def test_deleting_photo_removes_thumbnail_and_empty_folder(self):
        outing = self.create(outing_images=[make_image()])
        photo = outing.images.get()
        thumb = media_path(photo.thumbnail.name)
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse("outing_image_delete", args=[outing.public_id, photo.pk]))
        self.assertFalse(os.path.exists(thumb))
        self.assertFalse(os.path.exists(media_path(f"outing_images/{outing.pk}")))

    def test_list_card_uses_thumbnail(self):
        outing = self.create(outing_images=[make_image()])
        response = self.client.get(reverse("outing_list"))
        self.assertContains(response, outing.images.get().thumbnail.url)

    def test_thumbnail_falls_back_to_full_image(self):
        outing = self.make_outing()
        photo = OutingImage.objects.create(outing=outing, image=make_image())
        self.assertEqual(photo.thumbnail_url, photo.image.url)

    def test_generate_thumbnails_command_backfills(self):
        outing = self.make_outing()
        photo = OutingImage.objects.create(outing=outing, image=make_image())
        out = StringIO()
        call_command("generate_thumbnails", stdout=out)
        photo.refresh_from_db()
        self.assertTrue(photo.thumbnail)
        self.assertIn("made: 1", out.getvalue())


class GalleryCaptionOrderTests(MediaTestCase):
    def setUp(self):
        self.outing = self.make_outing(visibility=Outing.PUBLIC)
        self.photos = [
            OutingImage.objects.create(outing=self.outing, image=make_image(), position=i)
            for i in range(3)
        ]
        self.url = reverse("outing_gallery_update", args=[self.outing.public_id])

    def test_owner_saves_captions_and_order(self):
        a, b, c = self.photos
        self.login(self.owner)
        response = self.client.post(self.url, {
            f"alt_text-{a.pk}": "  Sunset   over the bay ",
            f"position-{a.pk}": "3", f"position-{b.pk}": "1", f"position-{c.pk}": "2",
        })
        self.assertRedirects(response, f"{reverse('outing_update', args=[self.outing.public_id])}#gallery",
                             fetch_redirect_response=False)
        self.assertEqual(list(self.outing.images.all()), [b, c, a])
        self.assertEqual([p.position for p in self.outing.images.all()], [0, 1, 2])
        a.refresh_from_db()
        self.assertEqual(a.alt_text, "Sunset over the bay")

        detail = self.client.get(reverse("outing_detail", args=[self.outing.public_id]))
        self.assertContains(detail, 'alt="Sunset over the bay"')
        self.assertContains(detail, 'data-testid="photo-caption"')

    def test_blank_or_bad_positions_keep_current_order(self):
        a, b, c = self.photos
        self.login(self.owner)
        self.client.post(self.url, {f"position-{a.pk}": "oops", f"position-{c.pk}": "1"})
        self.assertEqual(list(self.outing.images.all()), [c, a, b])

    def test_captions_are_truncated(self):
        self.login(self.owner)
        self.client.post(self.url, {f"alt_text-{self.photos[0].pk}": "x" * 500})
        self.photos[0].refresh_from_db()
        self.assertEqual(len(self.photos[0].alt_text), 200)

    def test_only_owner_and_post(self):
        self.login(self.friend)
        self.assertEqual(self.client.post(self.url, {}).status_code, 404)
        self.login(self.owner)
        self.assertEqual(self.client.get(self.url).status_code, 405)

    def test_edit_page_shows_caption_inputs(self):
        self.login(self.owner)
        response = self.client.get(reverse("outing_update", args=[self.outing.public_id]))
        self.assertContains(response, f'name="alt_text-{self.photos[0].pk}"')
        self.assertContains(response, 'id="galleryGrid"')
