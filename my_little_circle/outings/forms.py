from datetime import date

from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import UserCreationForm
from django.core.validators import FileExtensionValidator

from .maps import normalize_location
from .models import Activity, JoinRequest, Outing

MAX_IMAGE_BYTES = 5 * 1024 * 1024
ALLOWED_IMAGE_EXTENSIONS = ["jpg", "jpeg", "png", "gif", "webp"]
ACCEPT_ATTR = "image/jpeg,image/png,image/gif,image/webp"

validate_image_extension = FileExtensionValidator(ALLOWED_IMAGE_EXTENSIONS)


def validate_image_size(image):
    if image and image.size > MAX_IMAGE_BYTES:
        raise forms.ValidationError("Each image must be 5 MB or smaller.")


class MultipleImageInput(forms.ClearableFileInput):
    allow_multiple_selected = True


class MultipleImageField(forms.ImageField):
    """An ImageField that accepts several files and returns a list.

    Each file is checked for size and extension, then verified by Pillow
    through ``forms.ImageField.to_python``.
    """

    widget = MultipleImageInput
    default_validators = [validate_image_extension]

    def __init__(self, *args, max_files=Outing.MAX_GALLERY_IMAGES, **kwargs):
        self.max_files = max_files
        super().__init__(*args, **kwargs)

    def clean(self, data, initial=None):
        if not data:
            return []

        images = data if isinstance(data, (list, tuple)) else [data]
        images = [image for image in images if image]

        if len(images) > self.max_files:
            raise forms.ValidationError(
                f"Choose no more than {self.max_files} images."
            )

        cleaned_images = []
        for image in images:
            validate_image_size(image)
            cleaned_images.append(super().clean(image, initial))
        return cleaned_images


class OutingForm(forms.ModelForm):
    outing_images = MultipleImageField(
        required=False,
        label="Gallery photos",
        widget=MultipleImageInput(
            attrs={"class": "filepond", "accept": ACCEPT_ATTR}
        ),
    )

    class Meta:
        model = Outing
        fields = [
            "title",
            "description",
            "proposed_date",
            "end_date",
            "location",
            "visibility",
            "banner_image",
        ]
        widgets = {
            "title": forms.TextInput(attrs={"class": "form-control"}),
            "description": forms.Textarea(
                attrs={"class": "form-control", "rows": 3}
            ),
            "banner_image": forms.ClearableFileInput(
                attrs={"class": "filepond", "accept": ACCEPT_ATTR}
            ),
            "proposed_date": forms.DateInput(
                attrs={"class": "form-control", "type": "date"},
                format="%Y-%m-%d",
            ),
            "end_date": forms.DateInput(
                attrs={"class": "form-control", "type": "date"},
                format="%Y-%m-%d",
            ),
            "visibility": forms.Select(attrs={"class": "form-select"}),
            "location": forms.TextInput(
                attrs={
                    "class": "form-control",
                    "aria-describedby": "location-help location-geo-status",
                    "placeholder": "e.g. Central Park Boathouse, NYC — or paste a Google Maps link",
                    "autocomplete": "off",
                    "inputmode": "text",
                }
            ),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["proposed_date"].required = True
        self.fields["banner_image"].validators += [
            validate_image_extension,
            validate_image_size,
        ]

        today = date.today().isoformat()
        if not self.instance.pk:
            self.fields["proposed_date"].widget.attrs["min"] = today

        slots = self.instance.remaining_gallery_slots()
        self.fields["outing_images"].max_files = slots
        self.fields["outing_images"].widget.attrs["data-max-files"] = slots
        if slots == 0:
            self.fields["outing_images"].disabled = True

    #: Set by save(): "empty", "parsed", "resolved", "unresolved", "skipped"
    #: or "unchanged". Views use it to warn about short links we couldn't follow.
    location_status = "unchanged"

    def save(self, commit=True):
        outing = super().save(commit=False)
        location_changed = "location" in self.changed_data or outing.pk is None
        if outing.needs_location_sync(location_changed):
            self.location_status = outing.sync_location_data()
        if commit:
            outing.save()
            self._save_m2m()
        return outing

    def clean_location(self):
        # Tidy first (trim, collapse whitespace, add https:// to "www." links);
        # the model's validate_location then checks the normalised value.
        return normalize_location(self.cleaned_data.get("location", ""))

    def clean_proposed_date(self):
        proposed_date = self.cleaned_data.get("proposed_date")
        original = self.instance.proposed_date if self.instance.pk else None

        # Only enforce "not in the past" when the date is new or changed, so
        # an outing that already happened can still be edited.
        if (
            proposed_date
            and proposed_date != original
            and proposed_date < date.today()
        ):
            raise forms.ValidationError("The proposed date cannot be in the past.")
        return proposed_date

    def clean(self):
        cleaned_data = super().clean()
        proposed_date = cleaned_data.get("proposed_date")
        end_date = cleaned_data.get("end_date")

        if end_date and proposed_date and end_date < proposed_date:
            self.add_error(
                "end_date", "The end date cannot be before the proposed date."
            )
        return cleaned_data


class ActivityForm(forms.ModelForm):
    class Meta:
        model = Activity
        fields = ["name", "description"]
        widgets = {
            "name": forms.TextInput(attrs={"class": "form-control"}),
            "description": forms.Textarea(
                attrs={"class": "form-control", "rows": 3}
            ),
        }

    def __init__(self, *args, outing, **kwargs):
        super().__init__(*args, **kwargs)
        self.outing = outing

    def clean_name(self):
        name = self.cleaned_data["name"].strip()
        if not name:
            raise forms.ValidationError("Give the activity a name.")
        if self.outing.activities.filter(name__iexact=name).exists():
            raise forms.ValidationError(
                "That activity has already been suggested for this outing."
            )
        return name


class RegistrationForm(UserCreationForm):
    username = forms.CharField(
        widget=forms.TextInput(
            attrs={"class": "form-control", "autocomplete": "username"}
        )
    )
    password1 = forms.CharField(
        label="Password",
        widget=forms.PasswordInput(
            attrs={"class": "form-control", "autocomplete": "new-password"}
        ),
    )
    password2 = forms.CharField(
        label="Confirm password",
        widget=forms.PasswordInput(
            attrs={"class": "form-control", "autocomplete": "new-password"}
        ),
    )


class InviteMemberForm(forms.Form):
    username = forms.CharField(
        label="Member's username",
        widget=forms.TextInput(
            attrs={"class": "form-control", "placeholder": "Enter their username"}
        ),
    )

    def __init__(self, *args, outing, **kwargs):
        super().__init__(*args, **kwargs)
        self.outing = outing

    def clean_username(self):
        username = self.cleaned_data["username"].strip()
        User = get_user_model()

        try:
            invited_user = User.objects.get(username__iexact=username)
        except User.DoesNotExist:
            raise forms.ValidationError("No account found with that username.")

        if invited_user == self.outing.owner:
            raise forms.ValidationError("You already own this outing.")
        if self.outing.invited_members.filter(pk=invited_user.pk).exists():
            raise forms.ValidationError("That person is already invited.")
        if self.outing.join_requests.filter(
            user=invited_user, status=JoinRequest.APPROVED
        ).exists():
            raise forms.ValidationError("That person is already a member.")

        self.cleaned_data["invited_user"] = invited_user
        return username
