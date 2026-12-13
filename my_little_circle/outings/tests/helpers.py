"""Shared fixtures for the outings test suite."""

import shutil
import tempfile
from datetime import date, timedelta
from io import BytesIO
from unittest import mock

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.utils import translation
from PIL import Image

from outings.geocoding import GeocodingError
from outings.maps import ShortLinkError
from outings.models import Outing

User = get_user_model()
PASSWORD = "circle-pass-123"


def make_image(name="photo.png", size=(20, 20), color="green", fmt="PNG"):
    buffer = BytesIO()
    Image.new("RGB", size, color).save(buffer, format=fmt)
    content_type = f"image/{fmt.lower()}"
    return SimpleUploadedFile(name, buffer.getvalue(), content_type=content_type)


def future(days=7):
    return date.today() + timedelta(days=days)


class MediaTestCase(TestCase):
    """Gives every test its own throwaway MEDIA_ROOT and standard users.

    A fresh folder per test matters: SQLite reuses primary keys after each
    test's rollback, so a shared folder would mix files from different tests
    under the same ``outing_images/<id>/`` path.
    """

    def _pre_setup(self):
        # Runs before every test's setUp(), even when a subclass overrides
        # setUp() without calling super().
        super()._pre_setup()
        # A request leaves its language active on the thread; don't let one
        # test's Malay page decide the next test's messages.
        translation.activate(settings.LANGUAGE_CODE)
        media_root = tempfile.mkdtemp(prefix="olc-test-media-")
        media_override = override_settings(MEDIA_ROOT=media_root)
        media_override.enable()
        self.addCleanup(shutil.rmtree, media_root, ignore_errors=True)
        self.addCleanup(media_override.disable)

        # Tests must never touch the network: any short-link fetch that a test
        # doesn't explicitly fake fails like an offline network would.
        network_guard = mock.patch(
            "outings.maps._fetch_redirect", side_effect=ShortLinkError("network disabled in tests")
        )
        self.blocked_fetch = network_guard.start()
        self.addCleanup(network_guard.stop)

        # Same for geocoding: tests that want a result set
        # self.blocked_geocode.return_value (and enable GEOCODING_ENABLED).
        geocode_guard = mock.patch(
            "outings.geocoding._fetch_json", side_effect=GeocodingError("network disabled in tests")
        )
        self.blocked_geocode = geocode_guard.start()
        self.addCleanup(geocode_guard.stop)

    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user("owner", password=PASSWORD)
        cls.friend = User.objects.create_user("friend", password=PASSWORD)
        cls.stranger = User.objects.create_user("stranger", password=PASSWORD)

    def make_outing(self, owner=None, visibility=Outing.PRIVATE, **kwargs):
        kwargs.setdefault("title", "Picnic")
        kwargs.setdefault("proposed_date", future())
        return Outing.objects.create(
            owner=owner or self.owner, visibility=visibility, **kwargs
        )

    def login(self, user):
        self.client.force_login(user)
