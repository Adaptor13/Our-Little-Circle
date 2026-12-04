from datetime import date
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import models
from django.db.models import Q

from .maps import (
    MAX_LOCATION_LENGTH,
    parse_location,
    resolve_short_link,
    validate_location,
)


def outing_image_upload_to(instance, filename):
    extension = Path(filename).suffix.lower()
    return f"outing_images/{instance.outing_id}/{uuid4().hex}{extension}"


class OutingQuerySet(models.QuerySet):
    """Permission-aware querysets. Use these instead of hand-written Q filters."""

    def upcoming(self, today=None):
        """Outings whose last day (end date, else proposed date) is today or later."""
        today = today or date.today()
        return self.filter(
            Q(end_date__gte=today)
            | Q(end_date__isnull=True, proposed_date__gte=today)
        )

    def with_coordinates(self):
        return self.filter(latitude__isnull=False, longitude__isnull=False)

    def visible_to(self, user):
        """Outings a user may see: public ones, plus owned or invited ones."""
        if not user.is_authenticated:
            return self.filter(visibility=Outing.PUBLIC)
        return self.filter(
            Q(visibility=Outing.PUBLIC) | Q(owner=user) | Q(invited_members=user)
        ).distinct()

    def participating(self, user):
        """Outings where a user may suggest activities and vote."""
        if not user.is_authenticated:
            return self.none()
        return self.filter(
            Q(owner=user)
            | Q(invited_members=user)
            | Q(
                join_requests__user=user,
                join_requests__status=JoinRequest.APPROVED,
            )
        ).distinct()


class Outing(models.Model):
    PRIVATE = "private"
    PUBLIC = "public"
    VISIBILITY_CHOICES = [
        (PRIVATE, "Private"),
        (PUBLIC, "Public"),
    ]
    MAX_GALLERY_IMAGES = 5

    title = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    proposed_date = models.DateField(null=True, blank=True)
    end_date = models.DateField(null=True, blank=True)
    location = models.CharField(
        "meeting location",
        max_length=MAX_LOCATION_LENGTH,
        blank=True,
        default="",
        validators=[validate_location],
        help_text=(
            "A place name or address, coordinates, or a Google Maps "
            "(or other map) link."
        ),
    )
    # Derived from `location` by sync_location_data(); never edited by users.
    resolved_location_url = models.URLField(
        max_length=2048,
        blank=True,
        default="",
        help_text="Full Google Maps URL a short link redirected to (set on save).",
    )
    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    banner_image = models.ImageField(
        upload_to="outing_banners/",
        blank=True,
        null=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)

    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="outings",
    )
    visibility = models.CharField(
        max_length=10,
        choices=VISIBILITY_CHOICES,
        default=PRIVATE,
    )
    invited_members = models.ManyToManyField(
        settings.AUTH_USER_MODEL,
        blank=True,
        related_name="invited_outings",
    )

    objects = OutingQuerySet.as_manager()

    def __str__(self):
        return self.title

    @property
    def map_location(self):
        """Parsed meeting location (see outings/maps.py), or None if blank."""
        return parse_location(self.location, resolved_url=self.resolved_location_url)

    @property
    def has_coordinates(self):
        return self.latitude is not None and self.longitude is not None

    @property
    def last_day(self):
        return self.end_date or self.proposed_date

    def needs_location_sync(self, location_changed):
        """Sync when the text changed, or retry an unresolved short link."""
        if location_changed:
            return True
        loc = parse_location(self.location)
        return bool(loc and loc.kind == "short_link" and not self.resolved_location_url)

    def sync_location_data(self, resolve_short_links=None, resolver=None):
        """Refresh resolved_location_url, latitude and longitude from location.

        Does not save. Short links are resolved over the network (allow-listed,
        time-limited) unless disabled. Returns one of:
        "empty", "parsed", "resolved", "unresolved" (short link we couldn't
        follow), "skipped" (short link, resolution disabled).
        """
        if resolve_short_links is None:
            resolve_short_links = getattr(settings, "SHORT_LINK_RESOLUTION_ENABLED", True)
        resolver = resolver or resolve_short_link

        self.resolved_location_url = ""
        self.latitude = self.longitude = None
        loc = parse_location(self.location)
        if loc is None:
            return "empty"

        status = "parsed"
        if loc.kind == "short_link":
            if not resolve_short_links:
                status = "skipped"
            else:
                resolved = resolver(loc.link)
                if resolved:
                    self.resolved_location_url = resolved
                    loc = parse_location(self.location, resolved_url=resolved)
                    status = "resolved"
                else:
                    status = "unresolved"

        if loc.coordinates:
            lat, lng = loc.coordinates.split(",")
            self.latitude, self.longitude = Decimal(lat), Decimal(lng)
        return status

    # --- permission helpers -------------------------------------------------

    def is_owner(self, user):
        return user.is_authenticated and self.owner_id == user.pk

    def is_invited(self, user):
        return (
            user.is_authenticated
            and self.invited_members.filter(pk=user.pk).exists()
        )

    def is_approved(self, user):
        return (
            user.is_authenticated
            and self.join_requests.filter(
                user=user, status=JoinRequest.APPROVED
            ).exists()
        )

    def is_participant(self, user):
        return (
            self.is_owner(user) or self.is_invited(user) or self.is_approved(user)
        )

    def can_view(self, user):
        return (
            self.visibility == self.PUBLIC
            or self.is_owner(user)
            or self.is_invited(user)
        )

    def participants(self):
        """Owner first, then invited and approved members (deduplicated)."""
        User = get_user_model()
        members = (
            User.objects.filter(
                Q(invited_outings=self)
                | Q(
                    outing_join_requests__outing=self,
                    outing_join_requests__status=JoinRequest.APPROVED,
                )
            )
            .exclude(pk=self.owner_id)
            .distinct()
            .order_by("username")
        )
        return [self.owner, *members]

    def remaining_gallery_slots(self):
        if not self.pk:
            return self.MAX_GALLERY_IMAGES
        return max(self.MAX_GALLERY_IMAGES - self.images.count(), 0)

    def media_files(self):
        """(name, storage) pairs for every uploaded file owned by this outing."""
        files = []
        if self.banner_image:
            files.append((self.banner_image.name, self.banner_image.storage))
        for photo in self.images.all():
            if photo.image:
                files.append((photo.image.name, photo.image.storage))
        return files


class OutingImage(models.Model):
    outing = models.ForeignKey(
        Outing,
        on_delete=models.CASCADE,
        related_name="images",
    )
    image = models.ImageField(upload_to=outing_image_upload_to)
    alt_text = models.CharField(max_length=200, blank=True)
    position = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["position", "id"]

    def __str__(self):
        return f"Image for {self.outing.title}"


class Activity(models.Model):
    outing = models.ForeignKey(
        Outing,
        on_delete=models.CASCADE,
        related_name="activities",
    )
    name = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    suggested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="suggested_activities",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "id"]
        verbose_name_plural = "activities"

    def __str__(self):
        return self.name


class ActivityVote(models.Model):
    activity = models.ForeignKey(
        Activity,
        on_delete=models.CASCADE,
        related_name="votes",
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["activity", "user"],
                name="one_vote_per_user_per_activity",
            )
        ]

    def __str__(self):
        return f"{self.user} voted for {self.activity}"


class JoinRequest(models.Model):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    STATUS_CHOICES = [
        (PENDING, "Pending"),
        (APPROVED, "Approved"),
        (REJECTED, "Rejected"),
    ]

    outing = models.ForeignKey(
        Outing,
        on_delete=models.CASCADE,
        related_name="join_requests",
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="outing_join_requests",
    )
    status = models.CharField(
        max_length=10,
        choices=STATUS_CHOICES,
        default=PENDING,
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["outing", "user"],
                name="unique_join_request_per_user_per_outing",
            )
        ]

    def __str__(self):
        return f"{self.user} → {self.outing} ({self.status})"
