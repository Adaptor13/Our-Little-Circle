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

    def test_thumbnail_is_stored_next_to_the_photo(self):
        outing = self.make_outing()
        photo = OutingImage.objects.create(outing=outing, image=make_image("a.png", size=(1200, 900)))
        self.assertTrue(photo.generate_thumbnail())
        self.assertTrue(photo.thumbnail.name.startswith(f"outing_images/{outing.pk}/"))
        self.assertTrue(photo.thumbnail.name.endswith("_thumb.png"))
        self.assertTrue(os.path.exists(media_path(photo.thumbnail.name)))
        self.assertEqual(photo.thumbnail_url, photo.thumbnail.url)

    def test_uploaded_banner_has_no_exif(self):
        outing = self.create(banner_image=jpeg_with_exif())
        with Image.open(media_path(outing.banner_image.name)) as image:
            self.assertEqual(dict(image.getexif()), {})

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
