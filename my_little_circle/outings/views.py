import os
from urllib.parse import urlencode

from django import forms
from django.contrib import messages
from django.contrib.auth import get_user_model, login
from django.conf import settings
from django.contrib.auth.views import (
    LoginView,
    PasswordResetConfirmView,
    PasswordResetView,
    redirect_to_login,
)
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import (
    Case,
    Count,
    Exists,
    F,
    IntegerField,
    OuterRef,
    Prefetch,
    Q,
    Subquery,
    Sum,
    Value,
    When,
)
from django.db.models.functions import Coalesce
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.formats import date_format
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.text import slugify
from django.utils.translation import gettext as _
from django.utils.translation import ngettext
from django.views.decorators.http import require_POST

from .calendar import build_outing_ics, ics_filename
from .forms import (
    ActivityCommentForm,
    ActivityForm,
    CircleAuthenticationForm,
    FriendRequestForm,
    InviteMemberForm,
    MemoryUploadForm,
    NextMeetupForm,
    OutingFilterForm,
    OUTING_ENDED,
    OutingForm,
    ProfileForm,
    RegistrationForm,
    CirclePasswordResetForm,
    CircleSetPasswordForm,
    parse_ranking,
)
from .models import (
    Activity,
    ActivityComment,
    ActivityVote,
    Friendship,
    JoinRequest,
    Notification,
    Outing,
    OutingImage,
    Profile,
    MEMBER_SEARCH_MIN_LENGTH,
    display_name,
    friends_of,
    member_search_filter,
    search_members,
    search_terms,
)
from .chat import annotate_unread_chat, chat_context
from .meetups import plan_next_outing
from .language import remember_signup_language, sync_language_at_login
from .notifications import Term, notice, notify
from . import qr
from .mail import emails_print_to_console
from .sharing import email_share_href, share_message

LIST_FILTERS = {"all", "public", "private", "mine"}
LOGIN_BACKEND = "outings.auth_backends.UsernameOrEmailBackend"


# --- helpers ----------------------------------------------------------------


def is_safe_local_url(request, url):
    """True for a URL on this site (relative or same host); blocks open redirects."""
    return bool(url) and url_has_allowed_host_and_scheme(
        url,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    )


def safe_next(request, fallback):
    """Return the POSTed/GET ``next`` URL if it is local, else ``fallback``."""
    candidate = request.POST.get("next") or request.GET.get("next")
    return candidate if is_safe_local_url(request, candidate) else fallback


# Session fallback for "come back here after logging in or signing up", set
# when an anonymous visitor opens an outing link (e.g. shared on social media).
# The ``next`` parameter wins; this covers visitors who wander to the navbar's
# Log in / Sign up links, which carry no ``next``.
AUTH_RETURN_SESSION_KEY = "auth_return_to"


def remember_auth_return(request, url):
    if is_safe_local_url(request, url) and request.session.get(AUTH_RETURN_SESSION_KEY) != url:
        request.session[AUTH_RETURN_SESSION_KEY] = url


def pop_auth_return(request):
    """The remembered return URL (checked again), cleared once used."""
    url = request.session.pop(AUTH_RETURN_SESSION_KEY, None)
    return url if is_safe_local_url(request, url) else None


def auth_next(request):
    """Where to go after logging in or registering: a safe ``next``, else the
    session fallback, else None."""
    candidate = request.POST.get("next") or request.GET.get("next")
    if is_safe_local_url(request, candidate):
        return candidate
    url = request.session.get(AUTH_RETURN_SESSION_KEY)
    return url if is_safe_local_url(request, url) else None


def delete_files_on_commit(files):
    """Remove stored files once the surrounding transaction has committed."""

    def _delete():
        folders = set()
        for name, storage in files:
            if name and not Outing.objects.filter(banner_image=name).exists():
                storage.delete(name)
                if name.startswith("outing_images/"):
                    folders.add((name.rsplit("/", 1)[0], storage))
        # Tidy up per-outing gallery folders that are now empty (local storage).
        for folder, storage in folders:
            try:
                os.rmdir(storage.path(folder))
            except (NotImplementedError, OSError):
                pass  # not empty, already gone, or non-local storage

    if files:
        transaction.on_commit(_delete)


def outing_url(outing, anchor=""):
    url = outing.get_absolute_url()
    return f"{url}#{anchor}" if anchor else url


def archived_redirect(request, outing):
    """Archived outings are read-only for planning actions."""
    if outing.is_archived:
        messages.info(
            request,
            _("This outing is archived, so it's read-only. The organizer can unarchive it."),
        )
        return redirect("outing_detail", public_id=outing.public_id)
    return None


def annotated_activities(user):
    """Activities with vote_count, score (Borda points for ranked ballots, 1
    per plain vote), and for signed-in users user_has_voted / user_rank."""
    points = (
        ActivityVote.objects.filter(activity=OuterRef("pk"))
        .values("activity")
        .annotate(
            total=Sum(
                Case(
                    When(rank__isnull=True, then=Value(1)),
                    default=Value(Outing.MAX_RANK + 1) - F("rank"),
                    output_field=IntegerField(),
                )
            )
        )
        .values("total")
    )
    activities = Activity.objects.select_related("suggested_by__profile").annotate(
        vote_count=Count("votes", distinct=True),
        score=Coalesce(Subquery(points, output_field=IntegerField()), Value(0)),
    )
    if user.is_authenticated:
        own_votes = ActivityVote.objects.filter(activity=OuterRef("pk"), user=user)
        activities = activities.annotate(
            user_has_voted=Exists(own_votes),
            user_rank=Subquery(own_votes.values("rank")[:1]),
        )
    return activities


def get_visible_outings(user):
    outings = (
        Outing.objects.visible_to(user)
        .with_headcount()
        .select_related("owner__profile")
        .annotate(
            pending_join_request_count=Count(
                "join_requests",
                filter=Q(join_requests__status=JoinRequest.PENDING),
                distinct=True,
            )
        )
        .prefetch_related(
            Prefetch("activities", queryset=annotated_activities(user)),
        )
        .order_by("proposed_date", "-created_at")
    )

    if user.is_authenticated:
        outings = outings.annotate(
            user_is_invited=Exists(
                Outing.objects.filter(pk=OuterRef("pk"), invited_members=user)
            ),
            user_is_approved=Exists(
                JoinRequest.objects.filter(
                    outing=OuterRef("pk"),
                    user=user,
                    status=JoinRequest.APPROVED,
                )
            ),
        ).prefetch_related(
            Prefetch(
                "join_requests",
                queryset=JoinRequest.objects.filter(user=user),
            )
        )
        # Unread chat badge on the cards (participants only; see chat.py).
        outings = annotate_unread_chat(outings, user)
    return outings


def warn_if_location_unresolved(request, form):
    if form.location_status == "unresolved":
        messages.warning(
            request,
            _("We couldn't look up that short map link, so there's no map preview yet. "
              "Save again later to retry, or paste the full Google Maps link or address."),
        )
    elif form.location_status == "not_found":
        messages.info(
            request,
            _("We couldn't find that place on the map, so it won't appear on the outings map. "
              "Add a city, paste a map link, or use coordinates."),
        )


# --- accounts ---------------------------------------------------------------


class CircleLoginView(LoginView):
    """Django's LoginView (which already validates ``next``), plus the session
    fallback so a visitor who opened a shared outing link returns to it.
    Accepts a username or an email address (outings.auth_backends)."""

    authentication_form = CircleAuthenticationForm

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        # Carry the destination over to the "Create an account" link.
        context["next"] = context.get("next") or auth_next(self.request) or ""
        return context

    def form_valid(self, form):
        # Logs the member in, then matches cookie and saved language.
        return sync_language_at_login(self.request, super().form_valid(form))

    def get_success_url(self):
        url = self.get_redirect_url()  # safe ``next`` or ""
        remembered = pop_auth_return(self.request)
        return url or remembered or self.get_default_redirect_url()


class CirclePasswordResetView(PasswordResetView):
    """Step 1 of "Forgot your password?": ask for the account's email.

    Django's view sends one email per active account with that address and a
    usable password, and always redirects to the same "check your inbox"
    page, so the form never reveals whether an address is registered. The
    email also reminds people of their username, because we log in by
    username.
    """

    form_class = CirclePasswordResetForm
    template_name = "registration/password_reset_form.html"
    email_template_name = "registration/password_reset_email.txt"
    subject_template_name = "registration/password_reset_subject.txt"
    extra_email_context = {"site_name": "Our Little Circle"}

    def get_extra_email_context(self):
        return {
            **self.extra_email_context,
            "reset_hours": settings.PASSWORD_RESET_TIMEOUT // 3600,
        }

    def form_valid(self, form):
        # Django's version builds the link scheme from request.is_secure()
        # alone. Behind a TLS-terminating proxy that can be False, so the link
        # also uses https whenever SITE_URL does. Failures to send are logged
        # by Django (django.contrib.auth) and the visitor still sees the same
        # "check your inbox" page.
        form.save(
            use_https=self.request.is_secure() or settings.SITE_URL.startswith("https://"),
            token_generator=self.token_generator,
            from_email=self.from_email,
            email_template_name=self.email_template_name,
            subject_template_name=self.subject_template_name,
            request=self.request,
            html_email_template_name=self.html_email_template_name,
            extra_email_context=self.get_extra_email_context(),
        )
        return super(PasswordResetView, self).form_valid(form)  # Redirect only


def password_reset_done(request):
    """Step 2: "check your inbox". In local dev, say where the email went."""
    return render(
        request,
        "registration/password_reset_done.html",
        {
            "emails_to_console": settings.DEBUG and emails_print_to_console(),
            "reset_hours": settings.PASSWORD_RESET_TIMEOUT // 3600,
        },
    )


class CirclePasswordResetConfirmView(PasswordResetConfirmView):
    """Step 3: the link from the email. Bad or used links show a
    "request a new link" page instead of the form."""

    form_class = CircleSetPasswordForm
    template_name = "registration/password_reset_confirm.html"


def register(request):
    next_url = auth_next(request)
    if request.user.is_authenticated:
        return redirect(next_url or "outing_list")

    if request.method == "POST":
        form = RegistrationForm(request.POST)
        if form.is_valid():
            user = form.save()
            # Two backends are configured, so name the one that logged them in.
            login(request, user, backend=LOGIN_BACKEND)
            pop_auth_return(request)
            remember_signup_language(user)
            messages.success(request, _("Welcome to the circle, %(name)s!") % {"name": user.username})
            return redirect(next_url or "outing_list")
    else:
        form = RegistrationForm()

    return render(
        request, "registration/register.html", {"form": form, "next": next_url or ""}
    )


# --- outings ----------------------------------------------------------------


def my_outings_tabs(request, filter_form, shown):
    """The Upcoming / Past switcher: links that keep the current search and
    filters, each with how many outings it holds."""
    current = filter_form.values()["when"]
    visible = Outing.objects.visible_to(request.user)
    tabs = []
    for when, label in filter_form.WHEN_CHOICES:
        params = request.GET.copy()
        # "show" means something different on each side, so start from its default.
        for name in ("expanded", "show", "when"):
            params.pop(name, None)
        if when == filter_form.PAST:
            params["when"] = when
        elif params.get("status") == Outing.COMPLETED:
            del params["status"]  # it would lead straight back to Past
        is_current = when == current
        tabs.append({
            "label": label,
            "url": f"{reverse('outing_list')}?{params.urlencode()}",
            "is_current": is_current,
            "count": shown if is_current
            else filter_form.filter(visible, request.user, when=when).count(),
        })
    return tabs


def past_matches(request, filter_form):
    """For a main-list search that finds nothing: the same search in the
    member's own history (ended outings are only listed there)."""
    params = request.GET.copy()
    for name in ("expanded", "show", "status"):
        params.pop(name, None)
    params["visibility"], params["when"] = filter_form.MINE, filter_form.PAST
    return {
        "label": dict(filter_form.WHEN_CHOICES)[filter_form.PAST],
        "url": f"{reverse('outing_list')}?{params.urlencode()}",
        "count": OutingFilterForm(params).filter(
            Outing.objects.visible_to(request.user), request.user
        ).count(),
    }


def outing_list(request):
    filter_form = OutingFilterForm(request.GET)
    values = filter_form.values()
    outings = filter_form.filter(get_visible_outings(request.user), request.user)
    view_tabs, clear_url = [], reverse("outing_list")
    if request.user.is_authenticated:
        photos = OutingImage.objects.filter(outing=OuterRef("pk")).order_by()
        outings = outings.annotate(memory_count=Coalesce(
            Subquery(photos.values("outing").annotate(n=Count("pk")).values("n")), 0
        ))
        if values["visibility"] == filter_form.MINE:
            clear_url += "?visibility=mine"
            if values["when"] == filter_form.PAST:
                clear_url += "&when=past"
                outings = outings.order_by(
                    Coalesce("end_date", "proposed_date").desc(nulls_last=True), "-created_at"
                )
            else:
                outings = outings.order_by(F("proposed_date").asc(nulls_last=True), "-created_at")
            view_tabs = my_outings_tabs(request, filter_form, shown=len(outings))
    has_advanced_filters = filter_form.has_advanced_filters
    other_tab = next((tab for tab in view_tabs if not tab["is_current"]), None)
    if (
        request.user.is_authenticated and not view_tabs
        and (values.get("q") or has_advanced_filters) and not outings
    ):
        other_tab = past_matches(request, filter_form)
    # Searching, Public/Private or any advanced filter. "Mine" is a view of
    # your own outings rather than a filter, so its empty state stays "plan one".
    is_filtered = bool(
        has_advanced_filters
        or values.get("q")
        or values["visibility"] in (Outing.PUBLIC, Outing.PRIVATE)
    )

    return render(
        request,
        "outings/outing_list.html",
        {
            "outings": outings,
            "filter_form": filter_form,
            "show_advanced_filters": has_advanced_filters,
            "is_filtered": is_filtered,
            # Accounts made before emails were required can't reset a
            # forgotten password until they add one.
            "needs_email": request.user.is_authenticated and not request.user.email,
            # The welcome hero is for signed-out visitors browsing, not for
            # members (they go straight to their outings) and not mid-search,
            # where it would push the results below the fold.
            "show_landing_hero": (
                not request.user.is_authenticated
                and not is_filtered
                and values["visibility"] == "all"
            ),
            "selected_visibility": values["visibility"],
            "selected_when": values["when"],
            "view_tabs": view_tabs,
            "this_year": timezone.localdate().year,  # cards add the year to other dates
            "other_tab": other_tab,
            "clear_url": clear_url,
            "expanded_outing_id": request.GET.get("expanded", ""),
        },
    )


def outing_detail(request, public_id):
    activities = annotated_activities(request.user).prefetch_related(
        Prefetch(
            "comments",
            queryset=ActivityComment.objects.select_related("author__profile"),
        )
    )
    outing = (
        Outing.objects.select_related("owner__profile", "circle", "previous_outing")
        .prefetch_related(Prefetch("activities", queryset=activities))
        .with_headcount()
        .filter(public_id=public_id)
        .first()
    )

    if outing is None or not outing.can_view(request.user):
        # Anonymous visitors (e.g. from a shared link) are asked to log in and
        # come back. This happens for *any* well-formed id, existing or not, so
        # it reveals nothing. Logging in grants nothing by itself: the same
        # can_view check runs again. Signed-in users get 404 (never 403) so a
        # private outing's existence isn't revealed.
        if not request.user.is_authenticated:
            remember_auth_return(request, request.get_full_path())
            return redirect_to_login(request.get_full_path())
        raise Http404

    if not request.user.is_authenticated:
        remember_auth_return(request, request.get_full_path())

    is_owner = outing.is_owner(request.user)
    is_participant = outing.is_participant(request.user)
    user_join_request = None
    if request.user.is_authenticated and not is_owner:
        user_join_request = outing.join_requests.filter(user=request.user).first()

    activity_list = list(outing.activities.all())
    top_score = max((activity.score for activity in activity_list), default=0)
    rank_range = range(1, min(Outing.MAX_RANK, len(activity_list)) + 1)
    # Absolute link for the share card (participants only): copy, QR, apps.
    share_url = request.build_absolute_uri(outing.get_absolute_url())
    share_text = share_message(outing)

    # Lineage and circle context, never revealing what the viewer can't see.
    previous = outing.previous_outing
    previous_outing = previous if previous and previous.can_view(request.user) else None
    follow_ups = (
        Outing.objects.visible_to(request.user)
        .filter(previous_outing=outing)
        .order_by("proposed_date", "created_at")
    )
    circle = outing.circle if outing.circle and outing.circle.is_member(request.user) else None
    # The participant-only chat (chat_views.py): same plannable_by rule as the
    # JSON endpoints, so the card never shows to someone the API would 404.
    can_chat = outing.can_plan(request.user)
    chat = chat_context(outing, request.user) if can_chat else {}
    # The shared album follows the same rule (memory_views.py).
    can_see_memories = can_chat
    memories = list(outing.images.select_related("uploaded_by__profile")) if can_see_memories else []
    memory_slots = outing.remaining_memory_slots() if outing.can_add_memories(request.user) else 0

    return render(
        request,
        "outings/outing_detail.html",
        {
            "outing": outing,
            "activity_list": activity_list,
            "leading_ids": {a.pk for a in activity_list if top_score and a.score == top_score},
            # Scales the per-activity vote bars (the leader fills the bar).
            "top_score": top_score,
            "rank_range": rank_range,
            "is_owner": is_owner,
            "is_participant": is_participant,
            "can_plan": is_participant and not outing.is_archived,
            "comment_form": ActivityCommentForm(),
            "participants": outing.participants(),
            "user_join_request": user_join_request,
            "status_choices": Outing.STATUS_CHOICES,
            "pending_count": outing.join_requests.filter(
                status=JoinRequest.PENDING
            ).count(),
            "share_url": share_url,
            "share_text": share_text,
            "previous_outing": previous_outing,
            "follow_ups": follow_ups,
            "circle": circle,
            # Finished outings nudge participants to keep the group going.
            "suggest_next": is_participant and (
                outing.is_ended or outing.is_archived
            ),
            "share_email_href": (
                email_share_href(share_url, outing.title, share_text) if is_participant else ""
            ),
            "can_see_memories": can_see_memories,
            "memories": memories,
            "memory_slots": memory_slots,
            "memory_form": MemoryUploadForm(outing=outing) if memory_slots else None,
            "can_chat": can_chat,
            **chat,
        },
    )


QR_FORMATS = {
    "svg": ("image/svg+xml", qr.to_svg),
    "png": ("image/png", qr.to_png),
}


def outing_qr(request, public_id, fmt):
    """QR code for the outing's share link, as SVG or PNG (?download=1 to save).

    Only participants who can view the outing get it, the same people who see
    the share card. Everyone else, anonymous visitors included, gets 404 (like
    the .ics), so it reveals nothing about private outings.
    """
    outing = get_object_or_404(Outing, public_id=public_id)
    if not (outing.can_view(request.user) and outing.is_participant(request.user)):
        raise Http404

    share_url = request.build_absolute_uri(outing.get_absolute_url())
    try:
        matrix = qr.encode(share_url)
    except qr.QrDataTooLong:
        # The page swaps in a friendly fallback when the image fails to load.
        raise Http404
    content_type, render_qr = QR_FORMATS[fmt]
    if fmt == "svg":
        body = render_qr(matrix, title=_("QR code for %(title)s") % {"title": outing.title})
    else:
        body = render_qr(matrix)

    response = HttpResponse(body, content_type=content_type)
    response["Cache-Control"] = "private, no-store"
    if fmt == "svg":
        # The SVG is ours, but lock it down in case it's opened directly.
        response["Content-Security-Policy"] = "default-src 'none'; style-src 'unsafe-inline'"
    if request.GET.get("download"):
        name = slugify(outing.title)[:60] or "outing"
        response["Content-Disposition"] = f'attachment; filename="{name}-qr.{fmt}"'
    return response


def outing_ics(request, public_id):
    """Download the outing as an all-day iCalendar event (.ics)."""
    outing = get_object_or_404(
        Outing.objects.select_related("owner"), public_id=public_id
    )
    if not outing.can_view(request.user) or not outing.proposed_date:
        raise Http404

    body = build_outing_ics(
        outing,
        url=request.build_absolute_uri(outing.get_absolute_url()),
        host=request.get_host(),
    )
    response = HttpResponse(body, content_type="text/calendar; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="{ics_filename(outing)}"'
    # Private outings must not be cached by shared proxies.
    response["Cache-Control"] = "private, no-store"
    return response


def outing_map(request):
    """All upcoming outings the user may see that have coordinates."""
    upcoming = Outing.objects.visible_to(request.user).active().not_ended().upcoming()
    mapped = upcoming.with_coordinates().select_related("owner").order_by(
        "proposed_date", "title"
    )

    points = []
    for outing in mapped:
        loc = outing.map_location
        lat, lng = float(outing.latitude), float(outing.longitude)
        start = date_format(outing.proposed_date, _("M j, Y"))
        when = start
        if outing.end_date and outing.end_date != outing.proposed_date:
            when = f"{start} – {date_format(outing.end_date, _('M j, Y'))}"
        points.append(
            {
                "id": str(outing.public_id),
                "title": outing.title,
                "when": when,
                "place": loc.label if loc else "",
                # Bare "lat, lng" text: show "Pinned location" instead of raw numbers.
                "pinned_only": bool(loc) and loc.kind == "coordinates",
                "lat": lat,
                "lng": lng,
                "visibility": outing.visibility,
                "approximate": outing.coordinates_source == Outing.COORDS_GEOCODED,
                "url": outing.get_absolute_url(),
                "directions_url": (
                    loc.directions_url
                    if loc and loc.directions_url
                    else f"https://www.google.com/maps/dir/?{urlencode({'api': 1, 'destination': f'{lat},{lng}'})}"
                ),
            }
        )

    return render(
        request,
        "outings/outing_map.html",
        {
            "points": points,
            "unmapped_count": upcoming.filter(
                Q(latitude__isnull=True) | Q(longitude__isnull=True)
            ).count(),
        },
    )


@login_required
def outing_create(request):
    if request.method == "POST":
        form = OutingForm(request.POST, request.FILES, user=request.user)
        if form.is_valid():
            with transaction.atomic():
                outing = form.save(commit=False)
                outing.owner = request.user
                outing.save()
            messages.success(request, _("“%(title)s” has been created.") % {"title": outing.title})
            warn_if_location_unresolved(request, form)
            return redirect("outing_detail", public_id=outing.public_id)
    else:
        form = OutingForm(user=request.user)

    return render(request, "outings/outing_form.html", {"form": form})


@login_required
def outing_update(request, public_id):
    outing = get_object_or_404(Outing, public_id=public_id, owner=request.user)
    old_banner = outing.banner_image.name if outing.banner_image else None
    old_storage = outing.banner_image.storage if outing.banner_image else None
    # Read before binding: form validation writes into the instance.
    old_status, old_voting_mode = outing.status, outing.voting_mode

    if request.method == "POST":
        form = OutingForm(request.POST, request.FILES, instance=outing, user=request.user)
        if form.is_valid():
            with transaction.atomic():
                outing = form.save()
                new_banner = outing.banner_image.name if outing.banner_image else None
                if old_banner and old_banner != new_banner:
                    delete_files_on_commit([(old_banner, old_storage)])
                # Ballots from another voting style don't mean the same thing.
                cleared = 0
                if outing.voting_mode != old_voting_mode:
                    cleared, _by_model = ActivityVote.objects.filter(
                        activity__outing=outing
                    ).delete()
                if outing.status != old_status:
                    notify_status_change(request.user, outing)
            messages.success(request, _("Changes saved."))
            if cleared:
                messages.info(
                    request,
                    ngettext(
                        "The voting style changed, so %(n)s earlier vote was cleared.",
                        "The voting style changed, so %(n)s earlier votes were cleared.",
                        cleared,
                    ) % {"n": cleared},
                )
            warn_if_location_unresolved(request, form)
            return redirect("outing_detail", public_id=outing.public_id)
    else:
        form = OutingForm(instance=outing, user=request.user)

    return render(
        request, "outings/outing_form.html", {"form": form, "outing": outing}
    )


@login_required
@require_POST
def outing_delete(request, public_id):
    outing = get_object_or_404(Outing, public_id=public_id, owner=request.user)
    title = outing.title

    with transaction.atomic():
        files = outing.media_files()
        outing.delete()
        delete_files_on_commit(files)

    messages.success(request, _("“%(title)s” was deleted.") % {"title": title})
    return redirect("outing_list")


@login_required
def outing_plan_next(request, public_id):
    """Roll an outing over into the next meetup with the same people.

    Any participant who can still see the outing may do it (it becomes their
    outing), including after it's past or archived: that's the point.
    """
    source = get_object_or_404(
        Outing.objects.plannable_by(request.user).select_related("circle"),
        public_id=public_id,
    )
    if request.method == "POST":
        form = NextMeetupForm(request.POST, source=source, user=request.user)
        if form.is_valid():
            outing = plan_next_outing(source, request.user, form.cleaned_data)
            invited = outing.invited_members.count()
            if invited:
                text = ngettext(
                    "“%(title)s” is on the calendar and %(n)s person was invited.",
                    "“%(title)s” is on the calendar and %(n)s people were invited.",
                    invited,
                ) % {"title": outing.title, "n": invited}
            else:
                text = _("“%(title)s” is on the calendar.") % {"title": outing.title}
            messages.success(request, text)
            return redirect("outing_detail", public_id=outing.public_id)
    else:
        form = NextMeetupForm(source=source, user=request.user)

    return render(
        request, "outings/outing_plan_next.html", {"form": form, "source": source}
    )


# --- activities and voting ---------------------------------------------------


@login_required
def activity_create(request, public_id):
    outing = get_object_or_404(
        Outing.objects.plannable_by(request.user), public_id=public_id
    )
    if response := archived_redirect(request, outing):
        return response

    if request.method == "POST":
        form = ActivityForm(request.POST, outing=outing)
        if form.is_valid():
            with transaction.atomic():
                activity = form.save(commit=False)
                activity.outing = outing
                activity.suggested_by = request.user
                activity.save()
                notify(
                    outing.participants(),
                    Notification.ACTIVITY_ADDED,
                    notice(
                        "%(name)s suggested “%(activity)s” for %(outing)s.",
                        name=display_name(request.user), activity=activity.name, outing=outing.title,
                    ),
                    actor=request.user,
                    outing=outing,
                    url=outing_url(outing, "activities"),
                )
            messages.success(request, _("Suggested “%(name)s”.") % {"name": activity.name})
            return redirect("outing_detail", public_id=outing.public_id)
    else:
        form = ActivityForm(outing=outing)

    return render(
        request,
        "outings/activity_form.html",
        {"form": form, "outing": outing},
    )


@login_required
@require_POST
def activity_delete(request, activity_id):
    activity = get_object_or_404(
        Activity.objects.filter(
            Q(outing__owner=request.user) | Q(suggested_by=request.user)
        ),
        pk=activity_id,
    )
    outing = activity.outing
    activity.delete()
    messages.success(request, _("Activity removed."))
    return redirect("outing_detail", public_id=outing.public_id)


@login_required
@require_POST
def vote_activity(request, activity_id):
    activity = get_object_or_404(
        Activity.objects.select_related("outing").filter(
            outing__in=Outing.objects.plannable_by(request.user)
        ),
        pk=activity_id,
    )

    outing = activity.outing
    if response := archived_redirect(request, outing):
        return response
    if outing.voting_mode == Outing.VOTE_RANKED:
        messages.info(request, _("This outing uses ranked voting: rank your choices below."))
        return redirect(outing_url(outing, "activities"))

    with transaction.atomic():
        existing = ActivityVote.objects.filter(activity=activity, user=request.user)
        if existing.exists():
            # Clicking your current choice again withdraws the vote.
            existing.delete()
        else:
            if outing.voting_mode == Outing.VOTE_SINGLE:
                # One vote per outing: drop any previous choice first.
                ActivityVote.objects.filter(
                    user=request.user, activity__outing=outing
                ).delete()
            ActivityVote.objects.create(activity=activity, user=request.user)

    query_params = {"expanded": str(outing.public_id)}
    visibility = request.POST.get("visibility")
    if visibility in LIST_FILTERS - {"all"}:
        query_params["visibility"] = visibility
    if visibility == "mine" and request.POST.get("when") == OutingFilterForm.PAST:
        query_params["when"] = OutingFilterForm.PAST
    fallback = f"{reverse('outing_list')}?{urlencode(query_params)}"
    return redirect(safe_next(request, fallback))


# --- membership --------------------------------------------------------------


@login_required
@require_POST
def join_outing(request, public_id):
    outing = get_object_or_404(Outing, public_id=public_id, visibility=Outing.PUBLIC)
    fallback = reverse("outing_list")

    if outing.is_archived:
        messages.info(request, _("This outing is archived and isn't taking new members."))
    elif outing.is_owner(request.user):
        messages.info(request, _("You already own this outing."))
    elif outing.is_invited(request.user):
        messages.info(request, _("You're already invited to this outing."))
    elif outing.is_ended and not outing.join_requests.filter(
        user=request.user, status__in=(JoinRequest.APPROVED, JoinRequest.REJECTED)
    ).exists():
        messages.warning(request, OUTING_ENDED)
    elif outing.rsvp_closed and not outing.join_requests.filter(user=request.user).exists():
        # Past the RSVP deadline: no new self-service requests. Existing ones
        # fall through to the status messages below; the organizer can still
        # invite people and review pending requests.
        messages.warning(
            request,
            _("RSVPs for this outing closed on %(date)s. Ask the organizer if you'd still like to come.")
            % {"date": date_format(outing.rsvp_deadline, _("M j, Y"))},
        )
    elif outing.is_full and not outing.join_requests.filter(user=request.user).exists():
        messages.warning(
            request,
            _("This outing is full, so it isn't taking join requests right now. "
              "Try again if a spot opens up."),
        )
    else:
        join_request, created = JoinRequest.objects.get_or_create(
            outing=outing, user=request.user
        )
        if created:
            notify(
                [outing.owner],
                Notification.JOIN_REQUESTED,
                notice(
                    "%(name)s asked to join %(outing)s.",
                    name=display_name(request.user), outing=outing.title,
                ),
                actor=request.user,
                outing=outing,
                url=reverse("join_request_list", args=[outing.public_id]),
            )
            messages.success(request, _("Join request sent to the organizer."))
        elif join_request.status == JoinRequest.APPROVED:
            messages.info(request, _("You're already a member of this outing."))
        elif join_request.status == JoinRequest.REJECTED:
            messages.warning(request, _("The organizer declined your request."))
        else:
            messages.info(request, _("Your join request is still pending."))

    return redirect(safe_next(request, fallback))


@login_required
def join_request_list(request, public_id):
    outing = get_object_or_404(Outing, public_id=public_id, owner=request.user)
    join_requests = outing.join_requests.select_related("user").filter(
        status=JoinRequest.PENDING
    )
    return render(
        request,
        "outings/join_request_list.html",
        {"outing": outing, "join_requests": join_requests},
    )


@login_required
@require_POST
def review_join_request(request, public_id, join_request_id):
    outing = get_object_or_404(Outing, public_id=public_id, owner=request.user)
    join_request = get_object_or_404(
        JoinRequest.objects.select_related("user"),
        pk=join_request_id,
        outing=outing,
        status=JoinRequest.PENDING,
    )

    status_by_action = {
        "approve": JoinRequest.APPROVED,
        "reject": JoinRequest.REJECTED,
    }
    new_status = status_by_action.get(request.POST.get("action"))

    if new_status:
        with transaction.atomic():
            # Count under a lock, so two approvals can't share the last spot.
            locked = Outing.objects.select_for_update().get(pk=outing.pk)
            if new_status == JoinRequest.APPROVED and locked.is_ended:
                messages.error(
                    request,
                    _("%(name)s wasn't approved because this outing has ended.")
                    % {"name": display_name(join_request.user)},
                )
                return redirect("join_request_list", public_id=outing.public_id)
            if new_status == JoinRequest.APPROVED and locked.is_full:
                messages.error(
                    request,
                    _("%(name)s wasn't approved because this outing is full. Raise its capacity "
                      "or remove someone first. Their request is still pending.")
                    % {"name": display_name(join_request.user)},
                )
                return redirect("join_request_list", public_id=outing.public_id)
            join_request.status = new_status
            join_request.save(update_fields=["status"])
            approved = new_status == JoinRequest.APPROVED
            if approved:
                # Approving is a direct decision: lift any earlier removal.
                outing.excluded_members.remove(join_request.user)
            notify(
                [join_request.user],
                Notification.JOIN_APPROVED if approved else Notification.JOIN_REJECTED,
                (
                    notice(
                        "You're in! %(name)s approved your request to join %(outing)s.",
                        name=display_name(request.user), outing=outing.title,
                    )
                    if approved
                    else notice("Your request to join %(outing)s was declined.", outing=outing.title)
                ),
                actor=request.user,
                outing=outing,
                url=outing_url(outing),
            )
        messages.success(
            request,
            (
                _("%(name)s's request was approved.") if approved
                else _("%(name)s's request was rejected.")
            ) % {"name": join_request.user.username},
        )
    else:
        messages.error(request, _("That button didn't send a valid choice. Reload the page and try again."))

    return redirect("join_request_list", public_id=outing.public_id)


@login_required
def invite_member(request, public_id):
    outing = get_object_or_404(Outing, public_id=public_id, owner=request.user)

    if request.method == "POST":
        with transaction.atomic():
            # Count spots under a lock, so two invitations can't share the last one.
            outing = Outing.objects.select_for_update().get(pk=outing.pk)
            form = InviteMemberForm(request.POST, outing=outing, inviter=request.user)
            if form.is_valid():
                invitees = form.cleaned_data["invitees"]
                outing.invited_members.add(*invitees)
                # A direct invitation overrides an earlier manual removal.
                outing.excluded_members.remove(*invitees)
                # An invitation settles any pending request from the same person.
                outing.join_requests.filter(
                    user__in=invitees, status=JoinRequest.PENDING
                ).update(status=JoinRequest.APPROVED)
                notify(
                    invitees,
                    Notification.INVITED,
                    notice(
                        "%(name)s invited you to %(outing)s.",
                        name=display_name(request.user), outing=outing.title,
                    ),
                    actor=request.user,
                    outing=outing,
                    url=outing_url(outing),
                )
        if form.is_valid():
            names = ", ".join(user.username for user in invitees)
            messages.success(request, _("Invited %(names)s.") % {"names": names})
            return redirect(
                safe_next(request, outing.get_absolute_url())
            )
    else:
        form = InviteMemberForm(outing=outing, inviter=request.user)

    return render(
        request,
        "outings/invite_member_form.html",
        # has_friends tells "no friends yet" apart from "every friend is already invited".
        {"form": form, "outing": outing, "has_friends": friends_of(request.user).exists()},
    )


@login_required
@require_POST
def remove_member(request, public_id, user_id):
    outing = get_object_or_404(Outing, public_id=public_id, owner=request.user)
    member = get_object_or_404(get_user_model(), pk=user_id)

    if member.pk == outing.owner_id:
        messages.error(request, _("You can't remove yourself from your own outing."))
        return redirect("outing_detail", public_id=outing.public_id)

    with transaction.atomic():
        outing.invited_members.remove(member)
        # Stays removed: circle auto-invites skip them until re-invited directly.
        outing.excluded_members.add(member)
        outing.join_requests.filter(
            user=member, status=JoinRequest.APPROVED
        ).delete()
        ActivityVote.objects.filter(user=member, activity__outing=outing).delete()

    messages.success(request, _("%(name)s was removed from the outing.") % {"name": member.username})
    return redirect("outing_detail", public_id=outing.public_id)


# --- status and archive (organizer) ----------------------------------


# English msgids (the labels themselves are lazy and follow the active language).
STATUS_LABELS = {Outing.PLANNED: "Planned", Outing.CONFIRMED: "Confirmed", Outing.COMPLETED: "Completed"}


def notify_status_change(actor, outing):
    notify(
        outing.participants(),
        Notification.STATUS_CHANGED,
        notice(
            "%(outing)s is now %(status)s.",
            outing=outing.title, status=Term(STATUS_LABELS[outing.status], lower=True),
        ),
        actor=actor,
        outing=outing,
        url=outing_url(outing),
    )


@login_required
@require_POST
def outing_set_status(request, public_id):
    outing = get_object_or_404(Outing, public_id=public_id, owner=request.user)
    status = request.POST.get("status", "")
    error = outing.status_error(status)
    if error:
        messages.error(request, error)
    elif status == outing.status:
        messages.info(request, _("It's already %(status)s.") % {"status": outing.get_status_display().lower()})
    else:
        with transaction.atomic():
            outing.status = status
            outing.save(update_fields=["status"])
            notify_status_change(request.user, outing)
        messages.success(request, _("Marked as %(status)s.") % {"status": outing.get_status_display().lower()})
    return redirect("outing_detail", public_id=outing.public_id)


@login_required
@require_POST
def outing_archive(request, public_id):
    outing = get_object_or_404(Outing, public_id=public_id, owner=request.user)
    action = request.POST.get("action")
    if action == "archive":
        if outing.is_archived:
            messages.info(request, _("This outing is already archived."))
        elif not outing.can_archive():
            messages.error(
                request,
                _("Only past or completed outings can be archived."),
            )
        else:
            outing.archived_at = timezone.now()
            outing.save(update_fields=["archived_at"])
            messages.success(request, _("“%(title)s” was archived.") % {"title": outing.title})
    elif action == "unarchive":
        outing.archived_at = None
        outing.save(update_fields=["archived_at"])
        messages.success(request, _("“%(title)s” is back in your current outings.") % {"title": outing.title})
    else:
        messages.error(request, _("That button didn't send a valid choice. Reload the page and try again."))
    return redirect("outing_detail", public_id=outing.public_id)


# --- ranked voting and comments ----------------------------------------------


@login_required
@require_POST
def rank_activities(request, public_id):
    """Replace the user's ranked ballot for an outing (blank ballot = withdraw)."""
    outing = get_object_or_404(
        Outing.objects.plannable_by(request.user), public_id=public_id
    )
    if response := archived_redirect(request, outing):
        return response
    if outing.voting_mode != Outing.VOTE_RANKED:
        messages.info(request, _("This outing doesn't use ranked voting."))
        return redirect(outing_url(outing, "activities"))

    activities = list(outing.activities.all())
    try:
        ranking = parse_ranking(request.POST, activities)
    except forms.ValidationError as exc:
        messages.error(request, " ".join(exc.messages))
        return redirect(outing_url(outing, "activities"))

    with transaction.atomic():
        ActivityVote.objects.filter(user=request.user, activity__outing=outing).delete()
        ActivityVote.objects.bulk_create(
            ActivityVote(activity=activity, user=request.user, rank=rank)
            for activity, rank in ranking.items()
        )
    messages.success(
        request, _("Your ranking was saved.") if ranking else _("Your ranking was cleared.")
    )
    return redirect(outing_url(outing, "activities"))


@login_required
@require_POST
def comment_create(request, activity_id):
    activity = get_object_or_404(
        Activity.objects.select_related("outing").filter(
            outing__in=Outing.objects.plannable_by(request.user)
        ),
        pk=activity_id,
    )
    outing = activity.outing
    if response := archived_redirect(request, outing):
        return response

    form = ActivityCommentForm(request.POST)
    if form.is_valid():
        with transaction.atomic():
            comment = form.save(commit=False)
            comment.activity = activity
            comment.author = request.user
            comment.save()
            notify(
                outing.participants(),
                Notification.COMMENT_ADDED,
                notice(
                    "%(name)s commented on “%(activity)s” (%(outing)s).",
                    name=display_name(request.user), activity=activity.name, outing=outing.title,
                ),
                actor=request.user,
                outing=outing,
                url=outing_url(outing, f"activity-{activity.pk}"),
            )
        messages.success(request, _("Comment added."))
    else:
        messages.error(request, " ".join(form.errors.get("body", [_("Invalid comment.")])))
    return redirect(outing_url(outing, f"activity-{activity.pk}"))


@login_required
@require_POST
def comment_delete(request, comment_id):
    comment = get_object_or_404(
        ActivityComment.objects.select_related("activity__outing").filter(
            Q(author=request.user) | Q(activity__outing__owner=request.user)
        ),
        pk=comment_id,
    )
    activity = comment.activity
    comment.delete()
    messages.success(request, _("Comment removed."))
    return redirect(outing_url(activity.outing, f"activity-{activity.pk}"))


# --- profiles and friends ------------------------------------------------------


@login_required
def profile_detail(request, username):
    member = get_object_or_404(
        get_user_model().objects.select_related("profile"), username=username
    )
    profile, _created = Profile.objects.get_or_create(user=member)
    friendship = None
    if member.pk != request.user.pk:
        friendship = Friendship.objects.between(request.user, member).first()
    organizing = (
        Outing.objects.visible_to(request.user)
        .active()
        .not_ended()
        .filter(owner=member)
        .order_by("proposed_date")[:12]
    )
    return render(
        request,
        "outings/profile_detail.html",
        {
            "member": member,
            "profile": profile,
            "is_self": member.pk == request.user.pk,
            "friendship": friendship,
            "friend_count": friends_of(member).count(),
            "organizing": organizing,
        },
    )


@login_required
def profile_edit(request):
    profile, _created = Profile.objects.get_or_create(user=request.user)
    if request.method == "POST":
        form = ProfileForm(request.POST, instance=profile)
        if form.is_valid():
            form.save()
            messages.success(request, _("Profile saved."))
            return redirect("profile_detail", username=request.user.username)
    else:
        form = ProfileForm(instance=profile)
    return render(request, "outings/profile_form.html", {"form": form})


@login_required
def friend_list(request):
    """Friends, pending requests and a search box (``?q=``).

    The search ignores capitals and matches part of a username or name. It
    filters your friends list and finds other members to add (see
    ``search_members``); everything it shows is what a profile page already
    shows to any signed-in member.
    """
    user = request.user
    pending = Friendship.objects.filter(status=Friendship.PENDING)
    query = " ".join(request.GET.get("q", "").split())[:80]
    terms = search_terms(query)

    friends = friends_of(user)
    if terms:
        friends = friends.filter(member_search_filter(terms))
    friend_ids = {friend.pk for friend in friends}

    results = []
    too_short = bool(terms) and len("".join(terms)) < MEMBER_SEARCH_MIN_LENGTH
    if terms and not too_short:
        people = [p for p in search_members(user, query) if p.pk not in friend_ids]
        # One query for how each result relates to you.
        relations = {}
        for friendship in Friendship.objects.involving(user).filter(
            Q(from_user__in=people) | Q(to_user__in=people)
        ):
            other_id = (
                friendship.to_user_id if friendship.from_user_id == user.pk
                else friendship.from_user_id
            )
            relations[other_id] = friendship
        for person in people:
            friendship = relations.get(person.pk)
            if friendship is None:
                state = "none"
            elif friendship.status == Friendship.ACCEPTED:
                state = "friends"  # Shouldn't happen: friends are listed on the left
            elif friendship.from_user_id == user.pk:
                state = "sent"
            else:
                state = "received"
            results.append({"user": person, "state": state})

    return render(
        request,
        "outings/friend_list.html",
        {
            "friends": friends,
            "incoming": pending.filter(to_user=user).select_related("from_user__profile"),
            "outgoing": pending.filter(from_user=user).select_related("to_user__profile"),
            "query": query,
            "search_results": results,
            "search_too_short": too_short,
            "search_min_length": MEMBER_SEARCH_MIN_LENGTH,
        },
    )


@login_required
@require_POST
def friend_request_send(request):
    fallback = reverse("friend_list")
    form = FriendRequestForm(request.POST, user=request.user)
    if not form.is_valid():
        messages.error(request, " ".join(form.errors.get("username", [_("Invalid username.")])))
        return redirect(safe_next(request, fallback))

    target = form.cleaned_data["target"]
    with transaction.atomic():
        existing = Friendship.objects.between(request.user, target).first()
        if existing and existing.status == Friendship.ACCEPTED:
            messages.info(request, _("You're already friends with %(name)s.") % {"name": target.username})
        elif existing and existing.from_user_id == request.user.pk:
            messages.info(request, _("Your request to %(name)s is still pending.") % {"name": target.username})
        elif existing:
            # They already asked you: sending one back means yes.
            accept_friendship(existing, request.user)
            messages.success(request, _("You and %(name)s are now friends.") % {"name": target.username})
        else:
            Friendship.objects.create(from_user=request.user, to_user=target)
            notify(
                [target],
                Notification.FRIEND_REQUEST,
                notice("%(name)s sent you a friend request.", name=display_name(request.user)),
                actor=request.user,
                url=reverse("friend_list"),
            )
            messages.success(request, _("Friend request sent to %(name)s.") % {"name": target.username})
    return redirect(safe_next(request, fallback))


def accept_friendship(friendship, user):
    friendship.status = Friendship.ACCEPTED
    friendship.responded_at = timezone.now()
    friendship.save(update_fields=["status", "responded_at"])
    notify(
        [friendship.from_user],
        Notification.FRIEND_ACCEPTED,
        notice("%(name)s accepted your friend request.", name=display_name(user)),
        actor=user,
        url=reverse("profile_detail", args=[user.username]),
    )


@login_required
@require_POST
def friend_request_respond(request, friendship_id):
    friendship = get_object_or_404(
        Friendship.objects.involving(request.user).select_related("from_user", "to_user"),
        pk=friendship_id,
        status=Friendship.PENDING,
    )
    action = request.POST.get("action")
    is_recipient = friendship.to_user_id == request.user.pk

    if action == "accept" and is_recipient:
        with transaction.atomic():
            accept_friendship(friendship, request.user)
        messages.success(request, _("You and %(name)s are now friends.") % {"name": friendship.from_user.username})
    elif action == "decline" and is_recipient:
        friendship.delete()
        messages.info(request, _("Friend request declined."))
    elif action == "cancel" and not is_recipient:
        friendship.delete()
        messages.info(request, _("Friend request cancelled."))
    else:
        messages.error(request, _("That button didn't send a valid choice. Reload the page and try again."))
    return redirect(safe_next(request, reverse("friend_list")))


@login_required
@require_POST
def friend_remove(request, user_id):
    other = get_object_or_404(get_user_model(), pk=user_id)
    deleted, _by_model = (
        Friendship.objects.between(request.user, other)
        .filter(status=Friendship.ACCEPTED)
        .delete()
    )
    if deleted:
        messages.success(request, _("%(name)s was removed from your friends.") % {"name": other.username})
    else:
        messages.info(request, _("You aren't friends with %(name)s.") % {"name": other.username})
    return redirect(safe_next(request, reverse("friend_list")))


# --- notifications -------------------------------------------------------------

NOTIFICATION_PAGE_SIZE = 100


@login_required
def notification_list(request):
    notifications = (
        Notification.objects.filter(recipient=request.user)
        .select_related("actor__profile", "outing")[:NOTIFICATION_PAGE_SIZE]
    )
    return render(
        request, "outings/notification_list.html", {"notifications": notifications}
    )


@login_required
@require_POST
def notification_open(request, notification_id):
    notification = get_object_or_404(
        Notification, pk=notification_id, recipient=request.user
    )
    if notification.is_unread:
        notification.read_at = timezone.now()
        notification.save(update_fields=["read_at"])
    url = notification.url
    if url.startswith("/") and url_has_allowed_host_and_scheme(
        url, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        return redirect(url)
    return redirect("notification_list")


@login_required
@require_POST
def notification_mark_all_read(request):
    count = Notification.objects.filter(recipient=request.user).mark_read()
    messages.success(
        request,
        ngettext("Marked %(n)s notification as read.", "Marked %(n)s notifications as read.", count)
        % {"n": count},
    )
    return redirect(safe_next(request, reverse("notification_list")))
