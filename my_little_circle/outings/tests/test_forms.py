from datetime import date, timedelta

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.utils.datastructures import MultiValueDict

from outings.forms import ActivityForm, InviteMemberForm, MemoryUploadForm, OutingForm
from outings.models import Activity, JoinRequest, Outing, OutingImage

from .helpers import MediaTestCase, future, make_image


def outing_data(**overrides):
    data = {
        "title": "Beach day",
        "description": "Sun and snacks",
        "proposed_date": future().isoformat(),
        "end_date": "",
        "visibility": Outing.PRIVATE,
    }
    data.update(overrides)
    return data


def files(banner=None, photos=()):
    result = MultiValueDict()
    if banner is not None:
        result["banner_image"] = banner
    if photos:
        result.setlist("photos", list(photos))
    return result


class OutingFormDateTests(MediaTestCase):
    def test_valid_minimal(self):
        self.assertTrue(OutingForm(outing_data()).is_valid())

    def test_proposed_date_required(self):
        form = OutingForm(outing_data(proposed_date=""))
        self.assertFalse(form.is_valid())
        self.assertIn("proposed_date", form.errors)

    def test_past_date_rejected_on_create(self):
        yesterday = (date.today() - timedelta(days=1)).isoformat()
        form = OutingForm(outing_data(proposed_date=yesterday))
        self.assertFalse(form.is_valid())
        self.assertIn("cannot be in the past", str(form.errors["proposed_date"]))

    def test_today_is_allowed(self):
        form = OutingForm(outing_data(proposed_date=date.today().isoformat()))
        self.assertTrue(form.is_valid(), form.errors)

    def test_unchanged_past_date_allowed_on_edit(self):
        past = date.today() - timedelta(days=10)
        outing = self.make_outing(proposed_date=past)
        form = OutingForm(
            outing_data(proposed_date=past.isoformat(), title="Renamed"),
            instance=outing,
        )
        self.assertTrue(form.is_valid(), form.errors)

    def test_changing_to_past_date_rejected_on_edit(self):
        outing = self.make_outing()
        past = (date.today() - timedelta(days=3)).isoformat()
        form = OutingForm(outing_data(proposed_date=past), instance=outing)
        self.assertFalse(form.is_valid())

    def test_end_before_start_rejected(self):
        form = OutingForm(
            outing_data(
                proposed_date=future(5).isoformat(),
                end_date=future(2).isoformat(),
            )
        )
        self.assertFalse(form.is_valid())
        self.assertIn("end_date", form.errors)

    def test_end_on_same_day_allowed(self):
        day = future(5).isoformat()
        form = OutingForm(outing_data(proposed_date=day, end_date=day))
        self.assertTrue(form.is_valid(), form.errors)

    def test_min_attribute_only_on_create(self):
        self.assertEqual(
            OutingForm().fields["proposed_date"].widget.attrs["min"],
            date.today().isoformat(),
        )
        edit_form = OutingForm(instance=self.make_outing())
        self.assertNotIn("min", edit_form.fields["proposed_date"].widget.attrs)


class OutingFormImageTests(MediaTestCase):
    def test_valid_banner(self):
        form = OutingForm(outing_data(), files(banner=make_image("b.png")))
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data["banner_image"].name, "b.png")

    def test_banner_rejects_non_image_bytes(self):
        fake = SimpleUploadedFile("evil.png", b"not an image", content_type="image/png")
        form = OutingForm(outing_data(), files(banner=fake))
        self.assertFalse(form.is_valid())
        self.assertIn("banner_image", form.errors)

    def test_banner_rejects_disallowed_extension(self):
        image = make_image("photo.bmp", fmt="BMP")
        form = OutingForm(outing_data(), files(banner=image))
        self.assertFalse(form.is_valid())
        self.assertIn("banner_image", form.errors)

    def test_banner_rejects_oversized_file(self):
        image = make_image("big.png")
        image.size = 5 * 1024 * 1024 + 1
        form = OutingForm(outing_data(), files(banner=image))
        self.assertFalse(form.is_valid())
        self.assertIn("5 MB", str(form.errors["banner_image"]))


class MemoryUploadFormTests(MediaTestCase):
    def form(self, photos, outing=None):
        return MemoryUploadForm({}, files(photos=photos), outing=outing or self.make_outing())

    def test_several_photos(self):
        form = self.form([make_image("1.png"), make_image("2.jpg", fmt="JPEG")])
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(len(form.cleaned_data["photos"]), 2)

    def test_rejects_non_image(self):
        fake = SimpleUploadedFile("x.jpg", b"text", content_type="image/jpeg")
        self.assertIn("photos", self.form([make_image(), fake]).errors)

    def test_rejects_oversized_file(self):
        image = make_image()
        image.size = 6 * 1024 * 1024
        self.assertIn("5 MB", str(self.form([image]).errors["photos"]))

    @override_settings(MEMORIES_MAX_PER_OUTING=5)
    def test_limit_counts_existing_photos(self):
        outing = self.make_outing()
        for i in range(4):
            OutingImage.objects.create(outing=outing, image=f"outing_images/{i}.png")
        form = self.form([make_image("a.png"), make_image("b.png")], outing)
        self.assertIn("no more than 1", str(form.errors["photos"]))


class ActivityFormTests(MediaTestCase):
    def test_duplicate_name_rejected_case_insensitively(self):
        outing = self.make_outing()
        Activity.objects.create(outing=outing, name="Kayaking")
        form = ActivityForm({"name": "  kayaking ", "description": ""}, outing=outing)
        self.assertFalse(form.is_valid())
        self.assertIn("already been suggested", str(form.errors["name"]))

    def test_same_name_allowed_on_other_outing(self):
        Activity.objects.create(outing=self.make_outing(), name="Kayaking")
        other = self.make_outing(title="Other")
        form = ActivityForm({"name": "Kayaking"}, outing=other)
        self.assertTrue(form.is_valid(), form.errors)

    def test_name_is_stripped(self):
        form = ActivityForm({"name": "  Picnic  "}, outing=self.make_outing())
        self.assertTrue(form.is_valid())
        self.assertEqual(form.cleaned_data["name"], "Picnic")


class InviteMemberFormTests(MediaTestCase):
    def setUp(self):
        self.outing = self.make_outing(visibility=Outing.PUBLIC)

    def form(self, username):
        return InviteMemberForm({"username": username}, outing=self.outing)

    def test_valid_case_insensitive(self):
        form = self.form("FRIEND")
        self.assertTrue(form.is_valid())
        self.assertEqual(form.cleaned_data["invited_user"], self.friend)

    def test_unknown_user(self):
        self.assertIn("No account", str(self.form("ghost").errors))

    def test_owner_cannot_invite_self(self):
        self.assertIn("already own", str(self.form("owner").errors))

    def test_already_invited(self):
        self.outing.invited_members.add(self.friend)
        self.assertIn("already invited", str(self.form("friend").errors))

    def test_already_approved_member(self):
        JoinRequest.objects.create(
            outing=self.outing, user=self.friend, status=JoinRequest.APPROVED
        )
        self.assertIn("already a member", str(self.form("friend").errors))
