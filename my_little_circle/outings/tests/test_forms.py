from datetime import date, timedelta

from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils.datastructures import MultiValueDict

from outings.forms import ActivityForm, InviteMemberForm, OutingForm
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


def files(banner=None, gallery=()):
    result = MultiValueDict()
    if banner is not None:
        result["banner_image"] = banner
    if gallery:
        result.setlist("outing_images", list(gallery))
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
    def test_valid_banner_and_gallery(self):
        form = OutingForm(
            outing_data(),
            files(banner=make_image("b.png"), gallery=[make_image("1.png"), make_image("2.jpg", fmt="JPEG")]),
        )
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(len(form.cleaned_data["outing_images"]), 2)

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

    def test_gallery_rejects_non_image(self):
        fake = SimpleUploadedFile("x.jpg", b"text", content_type="image/jpeg")
        form = OutingForm(outing_data(), files(gallery=[make_image(), fake]))
        self.assertFalse(form.is_valid())
        self.assertIn("outing_images", form.errors)

    def test_gallery_rejects_oversized_file(self):
        image = make_image()
        image.size = 6 * 1024 * 1024
        form = OutingForm(outing_data(), files(gallery=[image]))
        self.assertFalse(form.is_valid())

    def test_gallery_limit_of_five_on_create(self):
        images = [make_image(f"{i}.png") for i in range(6)]
        form = OutingForm(outing_data(), files(gallery=images))
        self.assertFalse(form.is_valid())
        self.assertIn("no more than 5", str(form.errors["outing_images"]))

    def test_gallery_limit_counts_existing_images_on_edit(self):
        outing = self.make_outing()
        for i in range(4):
            OutingImage.objects.create(outing=outing, image=f"outing_images/{i}.png")
        form = OutingForm(
            outing_data(proposed_date=outing.proposed_date.isoformat()),
            files(gallery=[make_image("a.png"), make_image("b.png")]),
            instance=outing,
        )
        self.assertFalse(form.is_valid())
        self.assertIn("no more than 1", str(form.errors["outing_images"]))

    def test_full_gallery_disables_field(self):
        outing = self.make_outing()
        for i in range(5):
            OutingImage.objects.create(outing=outing, image=f"outing_images/{i}.png")
        form = OutingForm(instance=outing)
        self.assertTrue(form.fields["outing_images"].disabled)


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
