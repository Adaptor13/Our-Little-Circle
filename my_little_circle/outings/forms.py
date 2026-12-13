from datetime import date

from django import forms
from django.db.models import Q
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import (
    AuthenticationForm,
    PasswordResetForm,
    SetPasswordForm,
    UserCreationForm,
)
from django.core.files.uploadedfile import UploadedFile
from django.core.validators import FileExtensionValidator
from django.utils.translation import gettext_lazy as _
from django.utils.translation import ngettext, ngettext_lazy, pgettext_lazy

from .images import ImageProcessingError, optimise_upload
from .maps import normalize_location
from .models import (
    Activity,
    ActivityComment,
    Circle,
    CircleIdea,
    JoinRequest,
    Outing,
    OutingImage,
    OutingMessage,
    Profile,
    friends_of,
)

MAX_IMAGE_BYTES = 5 * 1024 * 1024
ALLOWED_IMAGE_EXTENSIONS = ["jpg", "jpeg", "png", "gif", "webp"]
ACCEPT_ATTR = "image/jpeg,image/png,image/gif,image/webp"

validate_image_extension = FileExtensionValidator(ALLOWED_IMAGE_EXTENSIONS)

EMAIL_IN_USE = _(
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
        raise forms.ValidationError(_("Each image must be 5 MB or smaller."))


def optimise_or_error(image):
    """Downscale and strip metadata (outings/images.py); form error if it fails."""
    try:
        return optimise_upload(image)
    except ImageProcessingError:
        raise forms.ValidationError(_("That image couldn't be processed. Try another file."))


class MultipleImageInput(forms.ClearableFileInput):
    allow_multiple_selected = True


class MultipleImageField(forms.ImageField):
    """An ImageField that accepts several files and returns a list.

    Each file is checked for size and extension, then verified by Pillow
    through ``forms.ImageField.to_python``.
    """

    widget = MultipleImageInput
    default_validators = [validate_image_extension]

    def __init__(self, *args, max_files, **kwargs):
        self.max_files = max_files
        super().__init__(*args, **kwargs)

    def clean(self, data, initial=None):
        if not data:
            return []

        images = data if isinstance(data, (list, tuple)) else [data]
        images = [image for image in images if image]

        if len(images) > self.max_files:
            raise forms.ValidationError(
                ngettext_lazy(
                    "Choose no more than %(n)s image.", "Choose no more than %(n)s images.", "n"
                ) % {"n": self.max_files}
            )

        cleaned_images = []
        for image in images:
            validate_image_size(image)
            cleaned_images.append(optimise_or_error(super().clean(image, initial)))
        return cleaned_images


OUTING_ENDED = _("This outing has ended, so nobody new can join.")
OUTING_FULL = _("This outing is full. Raise its capacity or remove someone first.")


def capacity_widget():
    return forms.NumberInput(
        attrs={"class": "form-control", "min": Outing.MIN_CAPACITY, "inputmode": "numeric"}
    )


def check_capacity(capacity, going=1):
    """Field-level check: at least 2, and room for everyone already going."""
    if capacity is None:
        return None
    if capacity < Outing.MIN_CAPACITY:
        raise forms.ValidationError(Outing.CAPACITY_TOO_LOW)
    if capacity < going:
        raise forms.ValidationError(
            _("%(n)s people are already going, including you. Enter %(n)s or more, or remove someone first.")
            % {"n": going}
        )
    return capacity


def room_error(spots_left, picked):
    """Why ``picked`` more people don't fit, or "" if they do (None = no limit)."""
    if spots_left is None or picked <= spots_left:
        return ""
    if not spots_left:
        return OUTING_FULL
    return ngettext(
        "There's room for %(n)s more person, but you picked %(picked)s.",
        "There's room for %(n)s more people, but you picked %(picked)s.",
        spots_left,
    ) % {"n": spots_left, "picked": picked}


class OutingForm(forms.ModelForm):
    class Meta:
        model = Outing
        fields = [
            "title",
            "description",
            "proposed_date",
            "end_date",
            "start_time",
            "rsvp_deadline",
            "reminder_minutes",
            "max_participants",
            "location",
            "visibility",
            "status",
            "voting_mode",
            "banner_image",
            "circle",
            "auto_invite_circle_members",
        ]
        # The database's own minimum (0) reports through the same message.
        error_messages = {"max_participants": {"min_value": Outing.CAPACITY_TOO_LOW}}
        widgets = {
            "max_participants": capacity_widget(),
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
            "rsvp_deadline": forms.DateInput(
                attrs={"class": "form-control", "type": "date"},
                format="%Y-%m-%d",
            ),
            "reminder_minutes": forms.Select(attrs={"class": "form-select"}),
            "status": forms.Select(attrs={"class": "form-select"}),
            "voting_mode": forms.Select(attrs={"class": "form-select"}),
            "visibility": forms.Select(attrs={"class": "form-select"}),
            "circle": forms.Select(attrs={"class": "form-select"}),
            "auto_invite_circle_members": forms.CheckboxInput(attrs={"class": "form-check-input"}),
            "location": forms.TextInput(
                attrs={
                    "class": "form-control",
                    "aria-describedby": "location-help location-geo-status",
                    "placeholder": _("e.g. Central Park Boathouse, NYC — or paste a Google Maps link"),
                    "autocomplete": "off",
                    "inputmode": "text",
                }
            ),
        }

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["proposed_date"].required = True
        # Only circles the editor belongs to, plus the current one (it stays
        # valid if the organizer has since left that circle).
        circles = Circle.objects.for_member(user) if user is not None else Circle.objects.none()
        if self.instance.circle_id:
            circles = Circle.objects.filter(
                Q(pk__in=circles.values("pk")) | Q(pk=self.instance.circle_id)
            )
        circle_field = self.fields["circle"]
        circle_field.queryset = circles.order_by("name")
        circle_field.required = False
        circle_field.empty_label = _("No circle")
        circle_field.help_text = _(
            "Shows this outing on the circle's page. It doesn't invite anyone by itself."
        )
        # A new outing linked to a circle includes later joiners by default.
        if not self.instance.pk:
            self.initial.setdefault("auto_invite_circle_members", True)
        self.fields["reminder_minutes"].choices = [("", _("No reminder"))] + Outing.REMINDER_CHOICES
        self.fields["max_participants"].widget.attrs["min"] = Outing.MIN_CAPACITY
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
        # No browser min while a past deadline is kept, or the form couldn't submit.
        if not self.instance.rsvp_deadline or self.instance.rsvp_deadline >= date.today():
            self.fields["rsvp_deadline"].widget.attrs["min"] = today

    #: Set by save(): "empty", "parsed", "resolved", "unresolved", "skipped"
    #: or "unchanged". Views use it to warn about short links we couldn't follow.
    location_status = "unchanged"

    def save(self, commit=True):
        outing = super().save(commit=False)
        # A new time means the reminder hasn't been sent for it yet.
        if {"proposed_date", "start_time", "reminder_minutes"} & set(self.changed_data):
            outing.reminder_sent_at = None
        # A new deadline gets its own "RSVPs close tomorrow" notice.
        if "rsvp_deadline" in self.changed_data:
            outing.rsvp_reminder_sent_at = None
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

    #: Rendered next to the checkbox. An unticked checkbox sends nothing, so
    #: this marker tells "unticked" apart from "not on the page" (keep value).
    AUTO_INVITE_MARKER = "auto_invite_field_shown"

    def clean_auto_invite_circle_members(self):
        if self.AUTO_INVITE_MARKER not in self.data:
            return self.instance.auto_invite_circle_members
        return self.cleaned_data.get("auto_invite_circle_members", False)

    def clean_circle(self):
        # Omitted from the POST (older clients, or no circles to offer): keep it.
        if self.add_prefix("circle") not in self.data:
            return self.instance.circle if self.instance.pk else None
        return self.cleaned_data.get("circle")

    def clean_max_participants(self):
        # Blank removes the limit; leaving it out of the POST keeps it.
        if self.add_prefix("max_participants") not in self.data:
            return self.instance.max_participants
        return check_capacity(
            self.cleaned_data.get("max_participants"), self.instance.confirmed_count
        )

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
            raise forms.ValidationError(_("The proposed date cannot be in the past."))
        return proposed_date

    def clean_rsvp_deadline(self):
        # Like proposed_date: a deadline that has passed can be kept on edit
        # (the outing stays editable), but a new or changed one can't be past.
        original = self.instance.rsvp_deadline if self.instance.pk else None
        return check_rsvp_deadline(self.cleaned_data.get("rsvp_deadline"), original)

    def clean(self):
        cleaned_data = super().clean()
        proposed_date = cleaned_data.get("proposed_date")
        end_date = cleaned_data.get("end_date")

        if end_date and proposed_date and end_date < proposed_date:
            self.add_error(
                "end_date", _("The end date cannot be before the proposed date.")
            )
        check_rsvp_before_outing(self, cleaned_data)

        # Only circle outings can auto-include circle members.
        if not cleaned_data.get("circle"):
            cleaned_data["auto_invite_circle_members"] = False

        status = cleaned_data.get("status")
        if status and proposed_date and "status" in self.changed_data:
            error = self.instance.status_error(status, proposed_date=proposed_date)
            if error:
                self.add_error("status", error)
        return cleaned_data


class MemoryUploadForm(forms.Form):
    """Photos for the shared album, with one optional caption for the batch."""

    photos = MultipleImageField(
        required=False,  # clean_photos() gives a friendlier message
        max_files=0,
        label=_("Add photos"),
        widget=MultipleImageInput(attrs={"class": "filepond", "accept": ACCEPT_ATTR}),
    )
    caption = forms.CharField(
        required=False,
        max_length=OutingImage._meta.get_field("alt_text").max_length,
        label=_("Caption"),
        widget=forms.TextInput(attrs={"class": "form-control", "placeholder": _("Applies to the photos you add now")}),
    )

    def __init__(self, *args, outing, **kwargs):
        super().__init__(*args, **kwargs)
        limit = min(outing.remaining_memory_slots(), settings.MEMORIES_PER_UPLOAD)
        self.fields["photos"].max_files = limit
        self.fields["photos"].widget.attrs["data-max-files"] = limit

    def clean_photos(self):
        photos = self.cleaned_data["photos"]
        if not photos:
            raise forms.ValidationError(_("Choose at least one photo."))
        return photos

    def clean_caption(self):
        return " ".join(self.cleaned_data["caption"].split())


class MemoryCaptionForm(forms.ModelForm):
    class Meta:
        model = OutingImage
        fields = ["alt_text"]

    def clean_alt_text(self):
        return " ".join(self.cleaned_data["alt_text"].split())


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
            raise forms.ValidationError(_("Give the activity a name."))
        if self.outing.activities.filter(name__iexact=name).exists():
            raise forms.ValidationError(
                _("That activity has already been suggested for this outing.")
            )
        return name


class RegistrationForm(UserCreationForm):
    username = forms.CharField(
        widget=forms.TextInput(
            attrs={"class": "form-control", "autocomplete": "username"}
        )
    )
    email = forms.EmailField(
        label=_("Email"),
        max_length=254,
        help_text=_("Used to reset your password if you forget it. Never shown to other members."),
        widget=forms.EmailInput(attrs={"class": "form-control", "autocomplete": "email"}),
    )
    password1 = forms.CharField(
        label=_("Password"),
        widget=forms.PasswordInput(
            attrs={"class": "form-control", "autocomplete": "new-password"}
        ),
    )
    password2 = forms.CharField(
        label=_("Confirm password"),
        widget=forms.PasswordInput(
            attrs={"class": "form-control", "autocomplete": "new-password"}
        ),
    )

    class Meta(UserCreationForm.Meta):
        fields = ("username", "email")

    def clean_email(self):
        return clean_account_email(self.cleaned_data.get("email"))


class CircleAuthenticationForm(AuthenticationForm):
    """Log in with a username or an email address (outings.auth_backends)."""

    error_messages = {
        **AuthenticationForm.error_messages,
        "invalid_login": _(
            "That username or email and password didn’t match. Check them and try again."
        ),
    }

    def __init__(self, request=None, *args, **kwargs):
        super().__init__(request, *args, **kwargs)
        field = self.fields["username"]
        field.label = _("Username or email")
        # Emails can be longer than usernames (254 vs 150 characters).
        field.max_length = 254
        field.widget.attrs.update({
            "maxlength": 254,
            "autocomplete": "username",
            "autocapitalize": "none",
            "class": "form-control",
        })


class CirclePasswordResetForm(PasswordResetForm):
    """Django's reset form, styled. It never reveals whether an address has
    an account: the view shows the same "check your inbox" page either way."""

    email = forms.EmailField(
        label=_("Email"),
        max_length=254,
        widget=forms.EmailInput(
            attrs={"class": "form-control", "autocomplete": "email", "autofocus": True}
        ),
    )


class CircleSetPasswordForm(SetPasswordForm):
    """The "choose a new password" step, styled like the register form."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["new_password1"].label = _("New password")
        self.fields["new_password2"].label = _("Confirm new password")
        for field in self.fields.values():
            field.widget.attrs.update({"class": "form-control", "autocomplete": "new-password"})


class InviteMemberForm(forms.Form):
    """Invite by username and/or by ticking friends.

    ``cleaned_data["invitees"]`` lists every user to invite (deduplicated).
    ``cleaned_data["invited_user"]`` is kept for the username path.
    """

    username = forms.CharField(
        label=_("Member's username"),
        required=False,
        widget=forms.TextInput(
            attrs={"class": "form-control", "placeholder": _("Enter their username")}
        ),
    )
    friends = forms.ModelMultipleChoiceField(
        label=_("Invite friends"),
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
            raise forms.ValidationError(_("Enter a username or pick at least one friend."))
        if self.outing.is_ended:
            raise forms.ValidationError(OUTING_ENDED)
        # Everyone here is new: both fields turn away people already going.
        if error := room_error(self.outing.spots_left, len(invitees)):
            raise forms.ValidationError(error)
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
            raise forms.ValidationError(_("No account found with that username."))

        if invited_user == self.outing.owner:
            raise forms.ValidationError(_("You already own this outing."))
        if self.outing.invited_members.filter(pk=invited_user.pk).exists():
            raise forms.ValidationError(_("That person is already invited."))
        if self.outing.join_requests.filter(
            user=invited_user, status=JoinRequest.APPROVED
        ).exists():
            raise forms.ValidationError(_("That person is already a member."))

        self.cleaned_data["invited_user"] = invited_user
        return username


class OutingFilterForm(forms.Form):
    """GET filters for the outing list. Invalid values are simply ignored.

    All/Public/Private only ever list outings that are still on. Status and
    Show exist on My outings alone; elsewhere those parameters do nothing.
    """

    VISIBILITY_CHOICES = [
        ("all", _("All outings")),
        (Outing.PUBLIC, _("Public")),
        (Outing.PRIVATE, _("Private")),
        ("mine", _("My outings")),  # organized by you, or going
    ]
    SHOW_ACTIVE = "active"  # not archived
    SHOW_ARCHIVED = "archived"
    SHOW_ALL = "all"
    SHOW_CHOICES = [
        (SHOW_ACTIVE, _("Active")),
        (SHOW_ARCHIVED, _("Archived")),
        (SHOW_ALL, _("All")),
    ]
    MINE = "mine"
    UPCOMING = "upcoming"
    PAST = "past"
    WHEN_CHOICES = [(UPCOMING, _("Upcoming")), (PAST, _("Past / History"))]

    q = forms.CharField(
        label=_("Search"), required=False, max_length=100,
        widget=forms.TextInput(attrs={
            "class": "form-control", "type": "search",
            "placeholder": _("Search titles, places, activities…"),
        }),
    )
    place = forms.CharField(
        label=_("Place"), required=False, max_length=100,
        widget=forms.TextInput(attrs={"class": "form-control", "placeholder": _("e.g. Brighton")}),
    )
    activity = forms.CharField(
        label=_("Activity"), required=False, max_length=100,
        widget=forms.TextInput(attrs={"class": "form-control", "placeholder": _("e.g. kayaking")}),
    )
    date_from = forms.DateField(
        label=pgettext_lazy("date range", "From"), required=False,
        widget=forms.DateInput(attrs={"class": "form-control", "type": "date"}, format="%Y-%m-%d"),
    )
    date_to = forms.DateField(
        label=pgettext_lazy("date range", "To"), required=False,
        widget=forms.DateInput(attrs={"class": "form-control", "type": "date"}, format="%Y-%m-%d"),
    )
    status = forms.ChoiceField(
        label=_("Status"), required=False,
        choices=[("", _("Any status"))] + Outing.STATUS_CHOICES,
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    visibility = forms.ChoiceField(
        label=_("Visibility"), required=False, choices=VISIBILITY_CHOICES,
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    show = forms.ChoiceField(
        label=pgettext_lazy("filter", "Show"), required=False, choices=SHOW_CHOICES,
        widget=forms.Select(attrs={"class": "form-select"}),
    )

    # Which half of My outings to show. Ignored in the other views.
    when = forms.ChoiceField(required=False, choices=WHEN_CHOICES, widget=forms.HiddenInput())

    ADVANCED_FIELDS = ("place", "activity", "date_from", "date_to", "status", "show")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.data.get("visibility") != self.MINE:
            del self.fields["status"], self.fields["show"]
        else:
            # The default differs per tab: let the Show box say which applies.
            show = self.values()["show"]
            self.data = self.data.copy()
            self.data["show"] = show

    def clean(self):
        cleaned_data = super().clean()
        start, end = cleaned_data.get("date_from"), cleaned_data.get("date_to")
        if start and end and end < start:
            self.add_error("date_to", _("The end of the range is before its start."))
        return cleaned_data

    def values(self):
        """Cleaned values, with invalid fields dropped rather than failing."""
        self.is_valid()
        cleaned = getattr(self, "cleaned_data", {})
        data = {name: cleaned.get(name) for name in self.fields if name not in self.errors}
        data["visibility"] = data.get("visibility") or "all"
        if data["visibility"] != self.MINE:
            data["when"] = ""
        elif data.get("show") == self.SHOW_ARCHIVED or data.get("status") == Outing.COMPLETED:
            data["when"] = self.PAST  # that's where those always are
        else:
            data["when"] = data.get("when") or self.UPCOMING
        data["show"] = data.get("show") or self.default_show(data["when"])
        return data

    def default_show(self, when):
        # Old outings get archived automatically (archive_past_outings), so a
        # history without them would keep emptying itself.
        return self.SHOW_ALL if when == self.PAST else self.SHOW_ACTIVE

    @property
    def has_advanced_filters(self):
        values = self.values()
        return any(
            values.get(name)
            and not (name == "show" and values[name] == self.default_show(values["when"]))
            for name in self.ADVANCED_FIELDS
        )

    def filter(self, outings, user, when=None):
        """Apply every filter. ``when`` looks at the other half of My outings
        instead, the way its tab link opens it (see my_outings_tabs)."""
        values = self.values()
        if when:
            values["when"], values["show"] = when, self.default_show(when)
            if when == self.UPCOMING and values.get("status") == Outing.COMPLETED:
                values["status"] = ""
        visibility = values["visibility"]
        if visibility == self.MINE:
            # A subquery: joining here would disturb the list's annotations.
            outings = outings.filter(pk__in=Outing.objects.plannable_by(user).values("pk"))
            outings = outings.finished() if values["when"] == self.PAST else outings.unfinished()
            if values["show"] == self.SHOW_ACTIVE:
                outings = outings.active()
            elif values["show"] == self.SHOW_ARCHIVED:
                outings = outings.archived()
        else:
            outings = outings.unfinished()
            if visibility in (Outing.PUBLIC, Outing.PRIVATE):
                outings = outings.filter(visibility=visibility)

        if values.get("status"):
            outings = outings.filter(status=values["status"])
        outings = outings.search(values.get("q"))
        outings = outings.at_place(values.get("place"))
        outings = outings.with_activity(values.get("activity"))
        if values.get("date_from") or values.get("date_to"):
            outings = outings.in_date_range(values.get("date_from"), values.get("date_to"))
        return outings


class OutingMessageForm(forms.ModelForm):
    """One chat line. Also used by the JSON send endpoint (same validation)."""

    class Meta:
        model = OutingMessage
        fields = ["body"]
        labels = {"body": _("Message")}
        error_messages = {"body": {"required": _("Write something first.")}}
        widgets = {
            "body": forms.Textarea(attrs={
                "class": "form-control", "rows": 2,
                "maxlength": OutingMessage.MAX_LENGTH,
                "placeholder": _("Running late? Parked outside? Tell the group…"),
            }),
        }

    def clean_body(self):
        body = self.cleaned_data["body"].strip()
        if not body:
            raise forms.ValidationError(_("Write something first."))
        return body


class ActivityCommentForm(forms.ModelForm):
    class Meta:
        model = ActivityComment
        fields = ["body"]
        labels = {"body": _("Comment")}
        widgets = {
            "body": forms.Textarea(attrs={
                "class": "form-control form-control-sm", "rows": 2,
                "maxlength": ActivityComment.MAX_LENGTH,
                "placeholder": _("Add a comment…"),
            }),
        }

    def clean_body(self):
        body = self.cleaned_data["body"].strip()
        if not body:
            raise forms.ValidationError(_("Write something first."))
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
            raise forms.ValidationError(_("Choose a rank from the list."))
        if not 1 <= rank <= limit:
            raise forms.ValidationError(_("Ranks go from 1 to %(limit)s.") % {"limit": limit})
        if rank in used:
            raise forms.ValidationError(_("Give each choice a different rank."))
        used.add(rank)
        ranking[activity] = rank
    return ranking


class ProfileForm(forms.ModelForm):
    email = forms.EmailField(
        label=_("Email"),
        required=False,
        help_text=_(
            "Used to reset your password and, if you opt in, for notification emails. "
            "Never shown to other members."
        ),
        widget=forms.EmailInput(attrs={"class": "form-control", "autocomplete": "email"}),
    )

    class Meta:
        model = Profile
        fields = ["display_name", "home_area", "bio", "email_notifications"]
        labels = {"display_name": _("Display name")}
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
            self.add_error("email", _("Add an email address to receive notification emails."))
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
        label=_("Add a friend by username"),
        max_length=150,
        widget=forms.TextInput(attrs={"class": "form-control", "placeholder": _("Their username")}),
    )

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user

    def clean_username(self):
        username = self.cleaned_data["username"].strip().lstrip("@")
        target = find_member_by_username(username)
        if target.pk == self.user.pk:
            raise forms.ValidationError(_("You can't add yourself."))
        self.cleaned_data["target"] = target
        return username


def find_member_by_username(username):
    """The active user called ``username``, ignoring case, or ValidationError.

    Usernames are case-sensitive in Django, so "adapter" and "ADAPTER" can both
    exist: an exact match wins, and an ambiguous case-insensitive one asks for
    the exact spelling rather than failing with MultipleObjectsReturned.
    """
    active = get_user_model().objects.filter(is_active=True)
    target = active.filter(username=username).first()
    if target is not None:
        return target
    matches = list(active.filter(username__iexact=username)[:2])
    if not matches:
        raise forms.ValidationError(_("No account found with that username."))
    if len(matches) > 1:
        raise forms.ValidationError(
            _("More than one account matches that name in different capitals. "
              "Pick the right person from the search results.")
        )
    return matches[0]


def member_label(user):
    """Checkbox label for a person: "Display Name (@username)" or the username."""
    return (
        f"{user.profile.name} (@{user.username})"
        if user.profile.display_name else user.username
    )


def check_date_range(form, cleaned_data):
    proposed_date = cleaned_data.get("proposed_date")
    end_date = cleaned_data.get("end_date")
    if end_date and proposed_date and end_date < proposed_date:
        form.add_error("end_date", _("The end date cannot be before the proposed date."))


RSVP_PAST = _("The RSVP deadline cannot be in the past.")
RSVP_AFTER_OUTING = _("The RSVP deadline must be on or before the outing's date.")


def check_rsvp_deadline(deadline, original=None):
    """Field-level check: a new or changed deadline can't be in the past."""
    if deadline and deadline != original and deadline < date.today():
        raise forms.ValidationError(RSVP_PAST)
    return deadline


def check_rsvp_before_outing(form, cleaned_data):
    """Form-level check: RSVPs close on or before the (first) day of the outing."""
    deadline = cleaned_data.get("rsvp_deadline")
    proposed_date = cleaned_data.get("proposed_date")
    if deadline and proposed_date and deadline > proposed_date:
        form.add_error("rsvp_deadline", RSVP_AFTER_OUTING)


# --- Plan the next meetup ------------------------------------------------------


class NextMeetupForm(forms.Form):
    """Roll an outing over into a new one: new date, same people (editable).

    ``members`` offers the source's participants (and, for a circle outing the
    user still belongs to, the circle's current members). ``activities``
    offers the source's suggestions to carry over, none ticked by default.
    """

    title = forms.CharField(
        max_length=200, widget=forms.TextInput(attrs={"class": "form-control"})
    )
    proposed_date = forms.DateField(
        label=_("Date"),
        widget=forms.DateInput(attrs={"class": "form-control", "type": "date"}, format="%Y-%m-%d"),
    )
    end_date = forms.DateField(
        label=_("End date"),
        required=False,
        widget=forms.DateInput(attrs={"class": "form-control", "type": "date"}, format="%Y-%m-%d"),
    )
    start_time = forms.TimeField(
        label=_("Start time"),
        required=False,
        widget=forms.TimeInput(attrs={"class": "form-control", "type": "time"}, format="%H:%M"),
    )
    # Starts blank: the old deadline belonged to the old date, never carried over.
    rsvp_deadline = forms.DateField(
        label=_("RSVP by"),
        required=False,
        widget=forms.DateInput(attrs={"class": "form-control", "type": "date"}, format="%Y-%m-%d"),
    )
    max_participants = forms.IntegerField(
        label=_("Capacity"),
        required=False,
        widget=capacity_widget(),
    )
    keep_location = forms.BooleanField(
        label=_("Meet at the same place"),
        required=False,
        widget=forms.CheckboxInput(attrs={"class": "form-check-input"}),
    )
    members = forms.ModelMultipleChoiceField(
        label=_("Invite"),
        queryset=get_user_model().objects.none(),
        required=False,
        widget=forms.CheckboxSelectMultiple(attrs={"class": "form-check-input"}),
    )
    activities = forms.ModelMultipleChoiceField(
        label=_("Carry over ideas"),
        queryset=Activity.objects.none(),
        required=False,
        widget=forms.CheckboxSelectMultiple(attrs={"class": "form-check-input"}),
    )

    def __init__(self, *args, source, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.source, self.user = source, user
        User = get_user_model()
        participant_ids = [p.pk for p in source.participants() if p.pk != user.pk]
        candidate_ids = set(participant_ids)
        self.circle = None
        if source.circle_id and source.circle.is_member(user):
            self.circle = source.circle
            candidate_ids |= set(
                source.circle.memberships.exclude(user=user).values_list("user_id", flat=True)
            )
        self.fields["members"].queryset = (
            User.objects.filter(pk__in=candidate_ids, is_active=True)
            .select_related("profile")
            .order_by("username")
        )
        self.fields["members"].label_from_instance = member_label
        self.fields["activities"].queryset = source.activities.all()
        self.fields["proposed_date"].widget.attrs["min"] = date.today().isoformat()
        self.fields["rsvp_deadline"].widget.attrs["min"] = date.today().isoformat()

        self.initial.setdefault("title", source.title)
        self.initial.setdefault("start_time", source.start_time)
        self.initial.setdefault("max_participants", source.max_participants)
        self.initial.setdefault("keep_location", bool(source.location))
        self.initial.setdefault("members", participant_ids)
        if not source.location:
            self.fields["keep_location"].disabled = True

    def clean_title(self):
        title = self.cleaned_data["title"].strip()
        if not title:
            raise forms.ValidationError(_("Give the meetup a name."))
        return title

    def clean_proposed_date(self):
        proposed_date = self.cleaned_data["proposed_date"]
        if proposed_date < date.today():
            raise forms.ValidationError(_("The proposed date cannot be in the past."))
        return proposed_date

    def clean_rsvp_deadline(self):
        return check_rsvp_deadline(self.cleaned_data.get("rsvp_deadline"))

    def clean_max_participants(self):
        return check_capacity(self.cleaned_data.get("max_participants"))

    def clean(self):
        cleaned_data = super().clean()
        check_date_range(self, cleaned_data)
        check_rsvp_before_outing(self, cleaned_data)
        check_picked_members(self, cleaned_data.get("max_participants"))
        return cleaned_data


def check_picked_members(form, capacity):
    """Add an error to ``members`` if the ticked people plus the organizer are
    more than a new outing's ``capacity``. Returns True if they fit."""
    spots = None if capacity is None else capacity - 1
    error = room_error(spots, len(form.cleaned_data.get("members") or []))
    if error:
        form.add_error("members", error)
    return not error


# --- circles -------------------------------------------------------------------


class CircleForm(forms.ModelForm):
    class Meta:
        model = Circle
        fields = ["name", "description"]
        labels = {"name": _("Circle name"), "description": _("What's this group about?")}
        widgets = {
            "name": forms.TextInput(
                attrs={"class": "form-control", "placeholder": _("e.g. Sunday hikers")}
            ),
            "description": forms.Textarea(attrs={"class": "form-control", "rows": 3}),
        }

    def clean_name(self):
        name = " ".join(self.cleaned_data["name"].split())
        if not name:
            raise forms.ValidationError(_("Give the circle a name."))
        return name


class CircleMemberForm(forms.Form):
    """Invite people to a circle by ticking friends and/or by username.

    ``cleaned_data["new_members"]`` lists everyone to invite (deduplicated).
    Current members and people with a pending invitation are left out;
    anyone who declined, was cancelled or left can be invited again.
    """

    username = forms.CharField(
        label=_("Member's username"),
        required=False,
        max_length=150,
        widget=forms.TextInput(attrs={"class": "form-control", "placeholder": _("Their username")}),
    )
    friends = forms.ModelMultipleChoiceField(
        label=_("Invite friends"),
        queryset=get_user_model().objects.none(),
        required=False,
        widget=forms.CheckboxSelectMultiple(attrs={"class": "form-check-input"}),
    )

    def __init__(self, *args, circle, adder, **kwargs):
        super().__init__(*args, **kwargs)
        self.circle = circle
        member_ids = circle.memberships.values("user_id")
        pending_ids = circle.invitations.pending().values("user_id")
        self.fields["friends"].queryset = (
            friends_of(adder).exclude(pk__in=member_ids).exclude(pk__in=pending_ids)
        )
        self.fields["friends"].label_from_instance = member_label

    def clean_username(self):
        username = self.cleaned_data["username"].strip().lstrip("@")
        if not username:
            return ""
        person = find_member_by_username(username)
        if self.circle.memberships.filter(user=person).exists():
            raise forms.ValidationError(_("That person is already in this circle."))
        if self.circle.invitations.pending().filter(user=person).exists():
            raise forms.ValidationError(
                _("That person already has an invitation waiting. They need to accept it.")
            )
        self.cleaned_data["named_user"] = person
        return username

    def clean(self):
        cleaned_data = super().clean()
        people = list(cleaned_data.get("friends") or [])
        named = cleaned_data.get("named_user")
        if named and named not in people:
            people.append(named)
        if not people and not self.errors:
            raise forms.ValidationError(_("Enter a username or pick at least one friend."))
        cleaned_data["new_members"] = people
        return cleaned_data


class CircleIdeaForm(forms.ModelForm):
    class Meta:
        model = CircleIdea
        fields = ["title", "notes"]
        labels = {"title": _("Idea"), "notes": _("Notes")}
        widgets = {
            "title": forms.TextInput(
                attrs={"class": "form-control", "placeholder": _("e.g. Night market food crawl")}
            ),
            "notes": forms.Textarea(attrs={"class": "form-control", "rows": 2}),
        }

    def __init__(self, *args, circle, **kwargs):
        super().__init__(*args, **kwargs)
        self.circle = circle

    def clean_title(self):
        title = " ".join(self.cleaned_data["title"].split())
        if not title:
            raise forms.ValidationError(_("Write the idea first."))
        if self.circle.ideas.filter(title__iexact=title, done_at__isnull=True).exists():
            raise forms.ValidationError(_("That idea is already on the list."))
        return title


class CircleOutingOptionsForm(forms.Form):
    """Extra choices when planning an outing from a circle (prefix "circle")."""

    members = forms.ModelMultipleChoiceField(
        label=_("Invite circle members"),
        queryset=get_user_model().objects.none(),
        required=False,
        widget=forms.CheckboxSelectMultiple(attrs={"class": "form-check-input"}),
    )
    ideas = forms.ModelMultipleChoiceField(
        label=_("Add ideas from the bucket list as activities"),
        queryset=CircleIdea.objects.none(),
        required=False,
        widget=forms.CheckboxSelectMultiple(attrs={"class": "form-check-input"}),
    )
    mark_ideas_done = forms.BooleanField(
        label=_("Tick the chosen ideas off the bucket list"),
        required=False,
        widget=forms.CheckboxInput(attrs={"class": "form-check-input"}),
    )
    auto_invite = forms.BooleanField(
        label=_("Auto-include new circle members"),
        help_text=_(
            "People who join the circle later are invited while this outing is upcoming. "
            "Untick it for a smaller sub-group outing."
        ),
        required=False,
        initial=True,
        widget=forms.CheckboxInput(attrs={"class": "form-check-input"}),
    )

    def __init__(self, *args, circle, user, **kwargs):
        kwargs.setdefault("prefix", "circle")
        super().__init__(*args, **kwargs)
        others = (
            get_user_model()
            .objects.filter(circle_memberships__circle=circle, is_active=True)
            .exclude(pk=user.pk)
            .select_related("profile")
            .order_by("username")
        )
        self.fields["members"].queryset = others
        self.fields["members"].label_from_instance = member_label
        self.fields["ideas"].queryset = circle.ideas.filter(done_at__isnull=True)
        self.initial.setdefault("members", [u.pk for u in others])
