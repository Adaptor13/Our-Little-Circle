import logging
import uuid
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import models
from django.db.models import Case, Exists, F, IntegerField, OuterRef, Q, Value, When
from django.db.models.functions import Coalesce, Lower
from django.urls import reverse
from django.utils import timezone

from .geocoding import geocode, geocoding_enabled
from .images import ImageProcessingError, make_thumbnail
from .maps import (
    MAX_LOCATION_LENGTH,
    parse_location,
    resolve_short_link,
    validate_location,
)


logger = logging.getLogger(__name__)


def outing_image_upload_to(instance, filename):
    extension = Path(filename).suffix.lower()
    return f"outing_images/{instance.outing_id}/{uuid4().hex}{extension}"


def outing_thumbnail_upload_to(instance, filename):
    """Thumbnails sit next to their photo: <uuid>_thumb.<ext>."""
    extension = Path(filename).suffix.lower()
    stem = Path(instance.image.name).stem if instance.image else uuid4().hex
    return f"outing_images/{instance.outing_id}/{stem}_thumb{extension}"


class OutingQuerySet(models.QuerySet):
    """Permission-aware querysets. Use these instead of hand-written Q filters."""

    def upcoming(self, today=None):
        """Outings whose last day (end date, else proposed date) is today or later."""
        today = today or date.today()
        return self.filter(
            Q(end_date__gte=today)
            | Q(end_date__isnull=True, proposed_date__gte=today)
        )

    def past(self, today=None):
        today = today or date.today()
        return self.filter(
            Q(end_date__lt=today) | Q(end_date__isnull=True, proposed_date__lt=today)
        )

    def with_coordinates(self):
        return self.filter(latitude__isnull=False, longitude__isnull=False)

    def active(self):
        """Not archived."""
        return self.filter(archived_at__isnull=True)

    def archived(self):
        return self.filter(archived_at__isnull=False)

    # --- search and filters (used by OutingFilterForm) ----------------------

    def search(self, text):
        """Title, description, meeting place or any activity name contains text."""
        text = (text or "").strip()
        if not text:
            return self
        activity_match = Activity.objects.filter(
            outing=OuterRef("pk"), name__icontains=text
        )
        return self.filter(
            Q(title__icontains=text)
            | Q(description__icontains=text)
            | Q(location__icontains=text)
            | Exists(activity_match)
        )

    def at_place(self, text):
        text = (text or "").strip()
        return self.filter(location__icontains=text) if text else self

    def with_activity(self, text):
        text = (text or "").strip()
        if not text:
            return self
        return self.filter(
            Exists(Activity.objects.filter(outing=OuterRef("pk"), name__icontains=text))
        )

    def in_date_range(self, start=None, end=None):
        """Outings that overlap [start, end] (either bound optional)."""
        qs = self.annotate(_last_day=Coalesce("end_date", "proposed_date"))
        if start:
            qs = qs.filter(_last_day__gte=start)
        if end:
            qs = qs.filter(proposed_date__lte=end)
        return qs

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

    def plannable_by(self, user):
        """Outings a user may plan in (suggest, vote, rank, comment): they must
        be a participant *and* still able to see the outing."""
        if not user.is_authenticated:
            return self.none()
        visible = Outing.objects.visible_to(user).values("pk")
        return self.participating(user).filter(pk__in=visible)


class Outing(models.Model):
    PRIVATE = "private"
    PUBLIC = "public"
    VISIBILITY_CHOICES = [
        (PRIVATE, "Private"),
        (PUBLIC, "Public"),
    ]
    MAX_GALLERY_IMAGES = 5

    PLANNED = "planned"
    CONFIRMED = "confirmed"
    COMPLETED = "completed"
    STATUS_CHOICES = [
        (PLANNED, "Planned"),
        (CONFIRMED, "Confirmed"),
        (COMPLETED, "Completed"),
    ]

    VOTE_SINGLE = "single"
    VOTE_MULTIPLE = "multiple"
    VOTE_RANKED = "ranked"
    VOTING_MODE_CHOICES = [
        (VOTE_SINGLE, "One vote each"),
        (VOTE_MULTIPLE, "Vote for any number (approval)"),
        (VOTE_RANKED, "Rank your top choices"),
    ]
    #: Ranked ballots hold up to this many choices; 1st gets MAX_RANK points.
    MAX_RANK = 3

    REMINDER_CHOICES = [
        (60, "1 hour before"),
        (180, "3 hours before"),
        (1440, "1 day before"),
        (2880, "2 days before"),
        (10080, "1 week before"),
    ]

    COORDS_PARSED = "parsed"
    COORDS_GEOCODED = "geocoded"
    COORDINATE_SOURCE_CHOICES = [
        ("", "None"),
        (COORDS_PARSED, "From the location text or link"),
        (COORDS_GEOCODED, "Looked up from the place name"),
    ]

    title = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    proposed_date = models.DateField(null=True, blank=True)
    end_date = models.DateField(null=True, blank=True)
    start_time = models.TimeField(
        null=True,
        blank=True,
        help_text="Optional. Leave blank for an all-day outing.",
    )
    reminder_minutes = models.PositiveIntegerField(
        "reminder",
        null=True,
        blank=True,
        choices=REMINDER_CHOICES,
        help_text="When to remind everyone who's going.",
    )
    # Set by the send_outing_reminders command; reset when the time changes.
    reminder_sent_at = models.DateTimeField(null=True, blank=True)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default=PLANNED)
    archived_at = models.DateTimeField(null=True, blank=True)
    voting_mode = models.CharField(
        "voting style", max_length=10, choices=VOTING_MODE_CHOICES, default=VOTE_SINGLE
    )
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
    coordinates_source = models.CharField(
        max_length=10, blank=True, default="", choices=COORDINATE_SOURCE_CHOICES
    )
    banner_image = models.ImageField(
        upload_to="outing_banners/",
        blank=True,
        null=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    # Random, unguessable id used in every public URL. The integer pk stays
    # the primary key (FKs, media folders) but never appears in URLs.
    public_id = models.UUIDField(default=uuid.uuid4, editable=False, unique=True)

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

    def get_absolute_url(self):
        return reverse("outing_detail", args=[self.public_id])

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

    @property
    def is_archived(self):
        return self.archived_at is not None

    @property
    def is_past(self):
        return bool(self.last_day and self.last_day < date.today())

    @property
    def starts_at(self):
        """Aware start datetime in the site time zone (midnight if no time)."""
        if not self.proposed_date:
            return None
        naive = datetime.combine(self.proposed_date, self.start_time or time(0, 0))
        return timezone.make_aware(naive, timezone.get_default_timezone())

    @property
    def reminder_at(self):
        if not self.reminder_minutes or not self.starts_at:
            return None
        return self.starts_at - timedelta(minutes=self.reminder_minutes)

    def reminder_due(self, now=None):
        """True when a reminder should go out now and hasn't yet."""
        now = now or timezone.now()
        return bool(
            self.reminder_at
            and self.reminder_sent_at is None
            and not self.is_archived
            and self.status != self.COMPLETED
            and self.reminder_at <= now < self.starts_at
        )

    def status_error(self, status, proposed_date=None):
        """Why ``status`` can't be set (a message), or "" if it can."""
        proposed_date = proposed_date or self.proposed_date
        if status not in dict(self.STATUS_CHOICES):
            return "Unknown status."
        if status == self.COMPLETED and (not proposed_date or proposed_date > date.today()):
            return "An outing can only be marked completed once it has started."
        return ""

    def can_archive(self):
        return self.is_past or self.status == self.COMPLETED

    @property
    def is_ranked_voting(self):
        return self.voting_mode == self.VOTE_RANKED

    def needs_location_sync(self, location_changed):
        """Sync when the text changed, or retry an unresolved short link."""
        if location_changed:
            return True
        loc = parse_location(self.location)
        return bool(loc and loc.kind == "short_link" and not self.resolved_location_url)

    def sync_location_data(
        self, resolve_short_links=None, resolver=None, use_geocoding=None, geocoder=None
    ):
        """Refresh resolved_location_url, latitude, longitude and
        coordinates_source from location.

        Does not save. Short links are resolved over the network (allow-listed,
        time-limited) unless disabled. Plain place names are geocoded when
        geocoding is enabled (see outings/geocoding.py). Returns one of:
        "empty", "parsed", "resolved", "unresolved" (short link we couldn't
        follow), "skipped" (short link, resolution disabled), "geocoded",
        "not_found" (place name the geocoder couldn't find).
        """
        if resolve_short_links is None:
            resolve_short_links = getattr(settings, "SHORT_LINK_RESOLUTION_ENABLED", True)
        if use_geocoding is None:
            use_geocoding = geocoding_enabled()
        resolver = resolver or resolve_short_link
        geocoder = geocoder or geocode

        self.resolved_location_url = ""
        self.latitude = self.longitude = None
        self.coordinates_source = ""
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
            self.coordinates_source = self.COORDS_PARSED
        elif loc.kind == "place" and use_geocoding:
            found = geocoder(loc.query)
            if found:
                self.latitude, self.longitude = found
                self.coordinates_source = self.COORDS_GEOCODED
                status = "geocoded"
            else:
                status = "not_found"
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

    def can_plan(self, user):
        """Participant who can still see the outing (see plannable_by)."""
        return self.can_view(user) and self.is_participant(user)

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
            files.extend(photo.media_files())
        return files


class OutingImage(models.Model):
    outing = models.ForeignKey(
        Outing,
        on_delete=models.CASCADE,
        related_name="images",
    )
    image = models.ImageField(upload_to=outing_image_upload_to)
    thumbnail = models.ImageField(upload_to=outing_thumbnail_upload_to, blank=True)
    alt_text = models.CharField("caption", max_length=200, blank=True)
    position = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["position", "id"]

    def __str__(self):
        return f"Image for {self.outing.title}"

    @property
    def thumbnail_url(self):
        """The thumbnail if there is one, else the full image."""
        return self.thumbnail.url if self.thumbnail else self.image.url

    def media_files(self):
        return [
            (field.name, field.storage)
            for field in (self.image, self.thumbnail)
            if field
        ]

    def generate_thumbnail(self):
        """Create (or replace) the thumbnail and save it. Returns True on success.

        The caller is responsible for deleting any previous thumbnail file.
        """
        if not self.image:
            return False
        try:
            with self.image.open("rb") as source:
                content, extension = make_thumbnail(source)
        except (ImageProcessingError, OSError) as exc:
            logger.warning("Couldn't make a thumbnail for %s: %s", self.image.name, exc)
            return False
        self.thumbnail.save(f"thumb{extension}", content, save=False)
        self.save(update_fields=["thumbnail"])
        return True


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
    # Only used by ranked voting: 1 = first choice. Null for plain votes.
    rank = models.PositiveSmallIntegerField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["activity", "user"],
                name="one_vote_per_user_per_activity",
            ),
            models.CheckConstraint(
                condition=Q(rank__isnull=True) | Q(rank__gte=1),
                name="vote_rank_is_positive",
            ),
        ]

    @property
    def points(self):
        """Ranked: Borda points (1st = MAX_RANK). Plain votes count 1."""
        if self.rank is None:
            return 1
        return max(Outing.MAX_RANK + 1 - self.rank, 0)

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


class ActivityComment(models.Model):
    """Discussion under an activity suggestion. Visible to participants only."""

    MAX_LENGTH = 1000

    activity = models.ForeignKey(
        Activity,
        on_delete=models.CASCADE,
        related_name="comments",
    )
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="activity_comments",
    )
    body = models.TextField(max_length=MAX_LENGTH)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "id"]

    def __str__(self):
        return f"{self.author} on {self.activity}"


# --- people ------------------------------------------------------------------


class Profile(models.Model):
    """Per-member details. Created automatically for every user (signals.py)."""

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="profile",
    )
    display_name = models.CharField(max_length=80, blank=True)
    bio = models.TextField("about me", max_length=500, blank=True)
    home_area = models.CharField(
        "usually around", max_length=120, blank=True,
        help_text="A neighbourhood or city, so friends know where you're based.",
    )
    email_notifications = models.BooleanField(
        default=False,
        help_text="Also email me my notifications (needs an email address).",
    )

    def __str__(self):
        return self.name

    @property
    def name(self):
        return self.display_name or self.user.get_username()


def display_name(user):
    """A user's display name, falling back to the username (no extra query
    if the profile was select_related)."""
    if user is None:
        return ""
    try:
        return user.profile.name
    except Profile.DoesNotExist:
        return user.get_username()


class FriendshipQuerySet(models.QuerySet):
    def involving(self, user):
        return self.filter(Q(from_user=user) | Q(to_user=user))

    def between(self, a, b):
        return self.filter(
            Q(from_user=a, to_user=b) | Q(from_user=b, to_user=a)
        )


class Friendship(models.Model):
    """A friend request (pending) or friendship (accepted), stored once per pair.

    Declining or cancelling deletes the row, so either side may ask again.
    """

    PENDING = "pending"
    ACCEPTED = "accepted"
    STATUS_CHOICES = [(PENDING, "Pending"), (ACCEPTED, "Accepted")]

    from_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="friendships_sent",
    )
    to_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="friendships_received",
    )
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default=PENDING)
    created_at = models.DateTimeField(auto_now_add=True)
    responded_at = models.DateTimeField(null=True, blank=True)

    objects = FriendshipQuerySet.as_manager()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["from_user", "to_user"], name="one_friendship_per_direction"
            ),
            models.CheckConstraint(
                condition=~Q(from_user=F("to_user")), name="no_self_friendship"
            ),
        ]

    def __str__(self):
        return f"{self.from_user} → {self.to_user} ({self.status})"

    def other(self, user):
        return self.to_user if self.from_user_id == user.pk else self.from_user


def friends_of(user):
    """Users with an accepted friendship with ``user`` (a User queryset)."""
    User = get_user_model()
    if not user.is_authenticated:
        return User.objects.none()
    return (
        User.objects.filter(
            Q(friendships_sent__to_user=user, friendships_sent__status=Friendship.ACCEPTED)
            | Q(
                friendships_received__from_user=user,
                friendships_received__status=Friendship.ACCEPTED,
            )
        )
        .distinct()
        .select_related("profile")
        .order_by("username")
    )


def are_friends(a, b):
    return Friendship.objects.between(a, b).filter(status=Friendship.ACCEPTED).exists()


# --- member search (Friends page) -----------------------------------------------

MEMBER_SEARCH_MIN_LENGTH = 2  # Searching everyone needs at least this many characters
MEMBER_SEARCH_LIMIT = 20
MEMBER_SEARCH_MAX_TERMS = 5


def search_terms(query):
    """Split a search box value into words, case and extra spaces ignored.

    A leading "@" is dropped so "@Adapter" works like "adapter".
    """
    words = (word.lstrip("@") for word in (query or "").split())
    return [word for word in words if word][:MEMBER_SEARCH_MAX_TERMS]


def member_search_filter(terms, prefix=""):
    """Q matching users where *every* term appears, ignoring case, somewhere
    in their username, profile display name, first or last name.

    Email addresses are deliberately not searched: they're private. ``prefix``
    lets the same filter run through a relation.
    """
    condition = Q()
    for term in terms:
        condition &= (
            Q(**{f"{prefix}username__icontains": term})
            | Q(**{f"{prefix}profile__display_name__icontains": term})
            | Q(**{f"{prefix}first_name__icontains": term})
            | Q(**{f"{prefix}last_name__icontains": term})
        )
    return condition


def search_members(viewer, query, limit=MEMBER_SEARCH_LIMIT):
    """Active members other than ``viewer`` matching ``query`` (see
    ``member_search_filter``). The exact username comes first, then the same
    name in other capitals, then usernames that start with the first word, then
    the rest alphabetically.

    Returns an empty queryset for anonymous viewers or queries shorter than
    ``MEMBER_SEARCH_MIN_LENGTH`` characters, so one letter can't list everyone.
    """
    User = get_user_model()
    terms = search_terms(query)
    if not viewer.is_authenticated or len("".join(terms)) < MEMBER_SEARCH_MIN_LENGTH:
        return User.objects.none()
    whole = " ".join(terms)
    return (
        User.objects.filter(is_active=True)
        .exclude(pk=viewer.pk)
        .filter(member_search_filter(terms))
        .select_related("profile")
        .annotate(
            match_rank=Case(
                When(username=whole, then=Value(0)),
                When(username__iexact=whole, then=Value(1)),
                When(username__istartswith=terms[0], then=Value(2)),
                default=Value(3),
                output_field=IntegerField(),
            )
        )
        .order_by("match_rank", Lower("username"), "username")[:limit]
    )


# --- notifications -------------------------------------------------------------


class NotificationQuerySet(models.QuerySet):
    def unread(self):
        return self.filter(read_at__isnull=True)

    def mark_read(self):
        return self.unread().update(read_at=timezone.now())


class Notification(models.Model):
    """An in-app notification. Create them only through notifications.notify()."""

    INVITED = "invited"
    JOIN_REQUESTED = "join_requested"
    JOIN_APPROVED = "join_approved"
    JOIN_REJECTED = "join_rejected"
    ACTIVITY_ADDED = "activity_added"
    COMMENT_ADDED = "comment_added"
    STATUS_CHANGED = "status_changed"
    REMINDER = "reminder"
    FRIEND_REQUEST = "friend_request"
    FRIEND_ACCEPTED = "friend_accepted"
    KIND_CHOICES = [
        (INVITED, "Invitation"),
        (JOIN_REQUESTED, "Join request"),
        (JOIN_APPROVED, "Join request approved"),
        (JOIN_REJECTED, "Join request declined"),
        (ACTIVITY_ADDED, "New activity"),
        (COMMENT_ADDED, "New comment"),
        (STATUS_CHANGED, "Status change"),
        (REMINDER, "Reminder"),
        (FRIEND_REQUEST, "Friend request"),
        (FRIEND_ACCEPTED, "Friend request accepted"),
    ]

    recipient = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="notifications",
    )
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    kind = models.CharField(max_length=20, choices=KIND_CHOICES)
    outing = models.ForeignKey(
        Outing,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="notifications",
    )
    message = models.CharField(max_length=300)
    # A site-relative path ("/12/#activities"); checked again before redirecting.
    url = models.CharField(max_length=300, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    read_at = models.DateTimeField(null=True, blank=True)

    objects = NotificationQuerySet.as_manager()

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(fields=["recipient", "read_at"], name="notification_unread_idx")]

    def __str__(self):
        return f"{self.recipient}: {self.message}"

    @property
    def is_unread(self):
        return self.read_at is None
