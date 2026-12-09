from datetime import date

from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import PasswordResetForm, SetPasswordForm, UserCreationForm
from django.core.files.uploadedfile import UploadedFile
from django.core.validators import FileExtensionValidator

from .images import ImageProcessingError, optimise_upload
from .maps import normalize_location
from .models import Activity, ActivityComment, JoinRequest, Outing, Profile, friends_of

MAX_IMAGE_BYTES = 5 * 1024 * 1024
ALLOWED_IMAGE_EXTENSIONS = ["jpg", "jpeg", "png", "gif", "webp"]
ACCEPT_ATTR = "image/jpeg,image/png,image/gif,image/webp"

validate_image_extension = FileExtensionValidator(ALLOWED_IMAGE_EXTENSIONS)

EMAIL_IN_USE = (
    "Another account already uses that email address. "
    "If it's yours, use “Forgot your password?” on the login page."
)


def clean_account_email(value, user=None):
    """Normalise an account email and make sure no *other* account uses it,
    ignoring case.

    Password reset emails go to every active account with a matching address,
    so one address must belong to one account. auth.User has no unique
    constraint on email, so the forms enforce it. Returns "" for blank input.
    """
    User = get_user_model()
    email = User.objects.normalize_email((value or "").strip())
    if not email:
        return ""
    others = User.objects.filter(email__iexact=email)
    if user is not None and user.pk:
        others = others.exclude(pk=user.pk)
    if others.exists():
        raise forms.ValidationError(EMAIL_IN_USE)
    return email


def validate_image_size(image):
    if image and image.size > MAX_IMAGE_BYTES:
        raise forms.ValidationError("Each image must be 5 MB or smaller.")


def optimise_or_error(image):
    """Downscale and strip metadata (outings/images.py); form error if it fails."""
    try:
        return optimise_upload(image)
    except ImageProcessingError:
        raise forms.ValidationError("That image couldn't be processed. Try another file.")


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
            cleaned_images.append(optimise_or_error(super().clean(image, initial)))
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
            "start_time",
            "reminder_minutes",
            "location",
            "visibility",
            "status",
            "voting_mode",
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
            "start_time": forms.TimeInput(
                attrs={"class": "form-control", "type": "time"}, format="%H:%M"
            ),
            "reminder_minutes": forms.Select(attrs={"class": "form-select"}),
            "status": forms.Select(attrs={"class": "form-select"}),
            "voting_mode": forms.Select(attrs={"class": "form-select"}),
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
        self.fields["reminder_minutes"].choices = [("", "No reminder")] + Outing.REMINDER_CHOICES
        # Optional in POSTs (older clients/tests omit them): keep the current value.
        self.fields["status"].required = False
        self.fields["voting_mode"].required = False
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
        # A new time means the reminder hasn't been sent for it yet.
        if {"proposed_date", "start_time", "reminder_minutes"} & set(self.changed_data):
            outing.reminder_sent_at = None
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

    def clean_status(self):
        return self.cleaned_data.get("status") or self.instance.status or Outing.PLANNED

    def clean_voting_mode(self):
        return (
            self.cleaned_data.get("voting_mode")
            or self.instance.voting_mode
            or Outing.VOTE_SINGLE
        )

    def clean_banner_image(self):
        banner = self.cleaned_data.get("banner_image")
        if isinstance(banner, UploadedFile):
            return optimise_or_error(banner)
        return banner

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

        status = cleaned_data.get("status")
        if status and proposed_date and "status" in self.changed_data:
            error = self.instance.status_error(status, proposed_date=proposed_date)
            if error:
                self.add_error("status", error)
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
    email = forms.EmailField(
        label="Email",
        max_length=254,
        help_text="Used to reset your password if you forget it. Never shown to other members.",
        widget=forms.EmailInput(attrs={"class": "form-control", "autocomplete": "email"}),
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

    class Meta(UserCreationForm.Meta):
        fields = ("username", "email")

    def clean_email(self):
        return clean_account_email(self.cleaned_data.get("email"))


class CirclePasswordResetForm(PasswordResetForm):
    """Django's reset form, styled. It never reveals whether an address has
    an account: the view shows the same "check your inbox" page either way."""

    email = forms.EmailField(
        label="Email",
        max_length=254,
        widget=forms.EmailInput(
            attrs={"class": "form-control", "autocomplete": "email", "autofocus": True}
        ),
    )


class CircleSetPasswordForm(SetPasswordForm):
    """The "choose a new password" step, styled like the register form."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["new_password1"].label = "New password"
        self.fields["new_password2"].label = "Confirm new password"
        for field in self.fields.values():
            field.widget.attrs.update({"class": "form-control", "autocomplete": "new-password"})


class InviteMemberForm(forms.Form):
    """Invite by username and/or by ticking friends.

    ``cleaned_data["invitees"]`` lists every user to invite (deduplicated).
    ``cleaned_data["invited_user"]`` is kept for the username path.
    """

    username = forms.CharField(
        label="Member's username",
        required=False,
        widget=forms.TextInput(
            attrs={"class": "form-control", "placeholder": "Enter their username"}
        ),
    )
    friends = forms.ModelMultipleChoiceField(
        label="Invite friends",
        queryset=get_user_model().objects.none(),
        required=False,
        widget=forms.CheckboxSelectMultiple(attrs={"class": "form-check-input"}),
    )

    def __init__(self, *args, outing, inviter=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.outing = outing
        inviter = inviter or outing.owner
        member_ids = [user.pk for user in outing.participants()]
        self.fields["friends"].queryset = friends_of(inviter).exclude(pk__in=member_ids)
        self.fields["friends"].label_from_instance = lambda user: (
            f"{user.profile.name} (@{user.username})"
            if user.profile.display_name else user.username
        )

    def clean(self):
        cleaned_data = super().clean()
        invitees = list(cleaned_data.get("friends") or [])
        invited_user = cleaned_data.get("invited_user")
        if invited_user and invited_user not in invitees:
            invitees.append(invited_user)
        if not invitees and not self.errors:
            raise forms.ValidationError("Enter a username or pick at least one friend.")
        cleaned_data["invitees"] = invitees
        return cleaned_data

    def clean_username(self):
        username = self.cleaned_data["username"].strip()
        if not username:
            return ""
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


class OutingFilterForm(forms.Form):
    """GET filters for the outing list. Invalid values are simply ignored."""

    VISIBILITY_CHOICES = [
        ("all", "All outings"),
        (Outing.PUBLIC, "Public"),
        (Outing.PRIVATE, "Private"),
        ("mine", "My outings"),
    ]
    SHOW_ACTIVE = "active"
    SHOW_ARCHIVED = "archived"
    SHOW_ALL = "all"
    SHOW_CHOICES = [
        (SHOW_ACTIVE, "Current"),
        (SHOW_ARCHIVED, "Archived"),
        (SHOW_ALL, "Current and archived"),
    ]

    q = forms.CharField(
        label="Search", required=False, max_length=100,
        widget=forms.TextInput(attrs={
            "class": "form-control", "type": "search",
            "placeholder": "Search titles, places, activities…",
        }),
    )
    place = forms.CharField(
        required=False, max_length=100,
        widget=forms.TextInput(attrs={"class": "form-control", "placeholder": "e.g. Brighton"}),
    )
    activity = forms.CharField(
        required=False, max_length=100,
        widget=forms.TextInput(attrs={"class": "form-control", "placeholder": "e.g. kayaking"}),
    )
    date_from = forms.DateField(
        label="From", required=False,
        widget=forms.DateInput(attrs={"class": "form-control", "type": "date"}, format="%Y-%m-%d"),
    )
    date_to = forms.DateField(
        label="To", required=False,
        widget=forms.DateInput(attrs={"class": "form-control", "type": "date"}, format="%Y-%m-%d"),
    )
    status = forms.ChoiceField(
        required=False,
        choices=[("", "Any status")] + Outing.STATUS_CHOICES,
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    visibility = forms.ChoiceField(
        required=False, choices=VISIBILITY_CHOICES,
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    show = forms.ChoiceField(
        required=False, choices=SHOW_CHOICES,
        widget=forms.Select(attrs={"class": "form-select"}),
    )

    ADVANCED_FIELDS = ("place", "activity", "date_from", "date_to", "status", "show")

    def clean(self):
        cleaned_data = super().clean()
        start, end = cleaned_data.get("date_from"), cleaned_data.get("date_to")
        if start and end and end < start:
            self.add_error("date_to", "The end of the range is before its start.")
        return cleaned_data

    def values(self):
        """Cleaned values, with invalid fields dropped rather than failing."""
        self.is_valid()
        cleaned = getattr(self, "cleaned_data", {})
        data = {name: cleaned.get(name) for name in self.fields if name not in self.errors}
        data["visibility"] = data.get("visibility") or "all"
        data["show"] = data.get("show") or self.SHOW_ACTIVE
        return data

    @property
    def has_advanced_filters(self):
        values = self.values()
        return any(
            values.get(name) and not (name == "show" and values[name] == self.SHOW_ACTIVE)
            for name in self.ADVANCED_FIELDS
        )

    def filter(self, outings, user):
        values = self.values()
        visibility = values["visibility"]
        if visibility == "mine":
            outings = outings.filter(owner=user) if user.is_authenticated else outings.none()
        elif visibility in (Outing.PUBLIC, Outing.PRIVATE):
            outings = outings.filter(visibility=visibility)

        if values["show"] == self.SHOW_ACTIVE:
            outings = outings.active()
        elif values["show"] == self.SHOW_ARCHIVED:
            outings = outings.archived()

        if values.get("status"):
            outings = outings.filter(status=values["status"])
        outings = outings.search(values.get("q"))
        outings = outings.at_place(values.get("place"))
        outings = outings.with_activity(values.get("activity"))
        if values.get("date_from") or values.get("date_to"):
            outings = outings.in_date_range(values.get("date_from"), values.get("date_to"))
        return outings


class ActivityCommentForm(forms.ModelForm):
    class Meta:
        model = ActivityComment
        fields = ["body"]
        labels = {"body": "Comment"}
        widgets = {
            "body": forms.Textarea(attrs={
                "class": "form-control form-control-sm", "rows": 2,
                "maxlength": ActivityComment.MAX_LENGTH,
                "placeholder": "Add a comment…",
            }),
        }

    def clean_body(self):
        body = self.cleaned_data["body"].strip()
        if not body:
            raise forms.ValidationError("Write something first.")
        return body


def parse_ranking(data, activities, max_rank=Outing.MAX_RANK):
    """Read ``rank-<activity_id>`` fields into ``{activity: rank}``.

    Blank choices are skipped. Raises ValidationError for unknown or
    out-of-range ranks, and for two activities given the same rank.
    """
    limit = min(max_rank, len(activities))
    ranking, used = {}, set()
    for activity in activities:
        raw = (data.get(f"rank-{activity.pk}") or "").strip()
        if not raw:
            continue
        try:
            rank = int(raw)
        except ValueError:
            raise forms.ValidationError("Choose a rank from the list.")
        if not 1 <= rank <= limit:
            raise forms.ValidationError(f"Ranks go from 1 to {limit}.")
        if rank in used:
            raise forms.ValidationError("Give each choice a different rank.")
        used.add(rank)
        ranking[activity] = rank
    return ranking


class ProfileForm(forms.ModelForm):
    email = forms.EmailField(
        required=False,
        help_text=(
            "Used to reset your password and, if you opt in, for notification emails. "
            "Never shown to other members."
        ),
        widget=forms.EmailInput(attrs={"class": "form-control", "autocomplete": "email"}),
    )

    class Meta:
        model = Profile
        fields = ["display_name", "home_area", "bio", "email_notifications"]
        widgets = {
            "display_name": forms.TextInput(attrs={"class": "form-control"}),
            "home_area": forms.TextInput(attrs={"class": "form-control"}),
            "bio": forms.Textarea(attrs={"class": "form-control", "rows": 4}),
            "email_notifications": forms.CheckboxInput(attrs={"class": "form-check-input"}),
        }

    # Email sits just above the notification switch that depends on it.
    field_order = ["display_name", "home_area", "bio", "email", "email_notifications"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["email"].initial = self.instance.user.email

    def clean_email(self):
        return clean_account_email(self.cleaned_data.get("email"), user=self.instance.user)

    def clean(self):
        cleaned_data = super().clean()
        if cleaned_data.get("email_notifications") and not cleaned_data.get("email"):
            self.add_error("email", "Add an email address to receive notification emails.")
        return cleaned_data

    def save(self, commit=True):
        profile = super().save(commit=commit)
        user = profile.user
        user.email = self.cleaned_data.get("email", "")
        if commit:
            user.save(update_fields=["email"])
        return profile


class FriendRequestForm(forms.Form):
    username = forms.CharField(
        label="Add a friend by username",
        max_length=150,
        widget=forms.TextInput(attrs={"class": "form-control", "placeholder": "Their username"}),
    )

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user

    def clean_username(self):
        username = self.cleaned_data["username"].strip().lstrip("@")
        User = get_user_model()
        # Case doesn't matter, but usernames are case-sensitive in Django, so
        # "adapter" and "ADAPTER" can both exist: an exact match wins, and an
        # ambiguous case-insensitive one asks for the exact spelling.
        active = User.objects.filter(is_active=True)
        target = active.filter(username=username).first()
        if target is None:
            matches = list(active.filter(username__iexact=username)[:2])
            if not matches:
                raise forms.ValidationError("No account found with that username.")
            if len(matches) > 1:
                raise forms.ValidationError(
                    "More than one account matches that name in different capitals. "
                    "Pick the right person from the search results."
                )
            target = matches[0]
        if target.pk == self.user.pk:
            raise forms.ValidationError("You can't add yourself.")
        self.cleaned_data["target"] = target
        return username
