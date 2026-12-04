import os
from urllib.parse import urlencode

from django.contrib import messages
from django.contrib.auth import get_user_model, login
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Count, Exists, OuterRef, Prefetch, Q
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.formats import date_format
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from .calendar import build_outing_ics, ics_filename
from .forms import ActivityForm, InviteMemberForm, OutingForm, RegistrationForm
from .models import Activity, ActivityVote, JoinRequest, Outing, OutingImage

LIST_FILTERS = {"all", "public", "private", "mine"}


# --- helpers ----------------------------------------------------------------


def safe_next(request, fallback):
    """Return the POSTed/GET ``next`` URL if it is local, else ``fallback``."""
    candidate = request.POST.get("next") or request.GET.get("next")
    if candidate and url_has_allowed_host_and_scheme(
        candidate,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return candidate
    return fallback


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


def annotated_activities(user):
    activities = Activity.objects.select_related("suggested_by").annotate(
        vote_count=Count("votes", distinct=True),
    )
    if user.is_authenticated:
        activities = activities.annotate(
            user_has_voted=Exists(
                ActivityVote.objects.filter(activity=OuterRef("pk"), user=user)
            )
        )
    return activities


def get_visible_outings(user):
    outings = (
        Outing.objects.visible_to(user)
        .select_related("owner")
        .annotate(
            pending_join_request_count=Count(
                "join_requests",
                filter=Q(join_requests__status=JoinRequest.PENDING),
                distinct=True,
            )
        )
        .prefetch_related(
            "images",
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
    return outings


def warn_if_location_unresolved(request, form):
    if form.location_status == "unresolved":
        messages.warning(
            request,
            "We couldn't look up that short map link, so there's no map preview yet. "
            "Save again later to retry, or paste the full Google Maps link or address.",
        )


def save_gallery_images(outing, images):
    start = (
        outing.images.order_by("-position").values_list("position", flat=True).first()
    )
    start = 0 if start is None else start + 1
    for offset, image in enumerate(images):
        OutingImage.objects.create(outing=outing, image=image, position=start + offset)


# --- accounts ---------------------------------------------------------------


def register(request):
    if request.user.is_authenticated:
        return redirect("outing_list")

    if request.method == "POST":
        form = RegistrationForm(request.POST)
        if form.is_valid():
            user = form.save()
            login(request, user)
            messages.success(request, f"Welcome to the circle, {user.username}!")
            return redirect("outing_list")
    else:
        form = RegistrationForm()

    return render(request, "registration/register.html", {"form": form})


# --- outings ----------------------------------------------------------------


def outing_list(request):
    outings = get_visible_outings(request.user)

    selected_visibility = request.GET.get("visibility", "all")
    if selected_visibility not in LIST_FILTERS:
        selected_visibility = "all"

    if selected_visibility == "mine":
        if request.user.is_authenticated:
            outings = outings.filter(owner=request.user)
        else:
            outings = outings.none()
    elif selected_visibility in (Outing.PUBLIC, Outing.PRIVATE):
        outings = outings.filter(visibility=selected_visibility)

    return render(
        request,
        "outings/outing_list.html",
        {
            "outings": outings,
            "selected_visibility": selected_visibility,
            "expanded_outing_id": request.GET.get("expanded", ""),
        },
    )


def outing_detail(request, outing_id):
    outing = get_object_or_404(
        Outing.objects.select_related("owner").prefetch_related(
            "images",
            Prefetch("activities", queryset=annotated_activities(request.user)),
        ),
        pk=outing_id,
    )

    # Private outings 404 (not 403) so their existence isn't revealed.
    if not outing.can_view(request.user):
        raise Http404

    is_owner = outing.is_owner(request.user)
    user_join_request = None
    if request.user.is_authenticated and not is_owner:
        user_join_request = outing.join_requests.filter(user=request.user).first()

    return render(
        request,
        "outings/outing_detail.html",
        {
            "outing": outing,
            "is_owner": is_owner,
            "is_participant": outing.is_participant(request.user),
            "participants": outing.participants(),
            "user_join_request": user_join_request,
            "pending_count": outing.join_requests.filter(
                status=JoinRequest.PENDING
            ).count(),
        },
    )


def outing_ics(request, outing_id):
    """Download the outing as an all-day iCalendar event (.ics)."""
    outing = get_object_or_404(Outing.objects.select_related("owner"), pk=outing_id)
    if not outing.can_view(request.user) or not outing.proposed_date:
        raise Http404

    body = build_outing_ics(
        outing,
        url=request.build_absolute_uri(reverse("outing_detail", args=[outing.id])),
        host=request.get_host(),
    )
    response = HttpResponse(body, content_type="text/calendar; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="{ics_filename(outing)}"'
    # Private outings must not be cached by shared proxies.
    response["Cache-Control"] = "private, no-store"
    return response


def outing_map(request):
    """All upcoming outings the user may see that have coordinates."""
    upcoming = Outing.objects.visible_to(request.user).upcoming()
    mapped = upcoming.with_coordinates().select_related("owner").order_by(
        "proposed_date", "title"
    )

    points = []
    for outing in mapped:
        loc = outing.map_location
        lat, lng = float(outing.latitude), float(outing.longitude)
        start = date_format(outing.proposed_date, "M j, Y")
        when = start
        if outing.end_date and outing.end_date != outing.proposed_date:
            when = f"{start} – {date_format(outing.end_date, 'M j, Y')}"
        points.append(
            {
                "id": outing.id,
                "title": outing.title,
                "when": when,
                "place": loc.label if loc else "",
                "lat": lat,
                "lng": lng,
                "visibility": outing.visibility,
                "url": reverse("outing_detail", args=[outing.id]),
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
        form = OutingForm(request.POST, request.FILES)
        if form.is_valid():
            with transaction.atomic():
                outing = form.save(commit=False)
                outing.owner = request.user
                outing.save()
                save_gallery_images(outing, form.cleaned_data["outing_images"])
            messages.success(request, f"“{outing.title}” has been created.")
            warn_if_location_unresolved(request, form)
            return redirect("outing_detail", outing_id=outing.id)
    else:
        form = OutingForm()

    return render(request, "outings/outing_form.html", {"form": form})


@login_required
def outing_update(request, outing_id):
    outing = get_object_or_404(Outing, pk=outing_id, owner=request.user)
    old_banner = outing.banner_image.name if outing.banner_image else None
    old_storage = outing.banner_image.storage if outing.banner_image else None

    if request.method == "POST":
        form = OutingForm(request.POST, request.FILES, instance=outing)
        if form.is_valid():
            with transaction.atomic():
                outing = form.save()
                save_gallery_images(outing, form.cleaned_data["outing_images"])
                new_banner = outing.banner_image.name if outing.banner_image else None
                if old_banner and old_banner != new_banner:
                    delete_files_on_commit([(old_banner, old_storage)])
            messages.success(request, "Outing updated.")
            warn_if_location_unresolved(request, form)
            return redirect("outing_detail", outing_id=outing.id)
    else:
        form = OutingForm(instance=outing)

    return render(
        request, "outings/outing_form.html", {"form": form, "outing": outing}
    )


@login_required
@require_POST
def outing_delete(request, outing_id):
    outing = get_object_or_404(Outing, pk=outing_id, owner=request.user)
    title = outing.title

    with transaction.atomic():
        files = outing.media_files()
        outing.delete()
        delete_files_on_commit(files)

    messages.success(request, f"“{title}” was deleted.")
    return redirect("outing_list")


@login_required
@require_POST
def outing_image_delete(request, outing_id, image_id):
    photo = get_object_or_404(
        OutingImage,
        pk=image_id,
        outing_id=outing_id,
        outing__owner=request.user,
    )
    with transaction.atomic():
        files = [(photo.image.name, photo.image.storage)]
        photo.delete()
        delete_files_on_commit(files)

    messages.success(request, "Photo removed.")
    return redirect(
        safe_next(request, reverse("outing_update", args=[outing_id]))
    )


# --- activities and voting ---------------------------------------------------


@login_required
def activity_create(request, outing_id):
    outing = get_object_or_404(
        Outing.objects.participating(request.user), pk=outing_id
    )

    if request.method == "POST":
        form = ActivityForm(request.POST, outing=outing)
        if form.is_valid():
            activity = form.save(commit=False)
            activity.outing = outing
            activity.suggested_by = request.user
            activity.save()
            messages.success(request, f"Suggested “{activity.name}”.")
            return redirect("outing_detail", outing_id=outing.id)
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
    outing_id = activity.outing_id
    activity.delete()
    messages.success(request, "Activity removed.")
    return redirect("outing_detail", outing_id=outing_id)


@login_required
@require_POST
def vote_activity(request, activity_id):
    activity = get_object_or_404(
        Activity.objects.filter(
            outing__in=Outing.objects.participating(request.user)
        ),
        pk=activity_id,
    )

    with transaction.atomic():
        existing = ActivityVote.objects.filter(activity=activity, user=request.user)
        if existing.exists():
            # Clicking your current choice again withdraws the vote.
            existing.delete()
        else:
            # One vote per outing: drop any previous choice first.
            ActivityVote.objects.filter(
                user=request.user, activity__outing=activity.outing
            ).delete()
            ActivityVote.objects.create(activity=activity, user=request.user)

    query_params = {"expanded": activity.outing_id}
    visibility = request.POST.get("visibility")
    if visibility in LIST_FILTERS - {"all"}:
        query_params["visibility"] = visibility
    fallback = f"{reverse('outing_list')}?{urlencode(query_params)}"
    return redirect(safe_next(request, fallback))


# --- membership --------------------------------------------------------------


@login_required
@require_POST
def join_outing(request, outing_id):
    outing = get_object_or_404(Outing, pk=outing_id, visibility=Outing.PUBLIC)
    fallback = reverse("outing_list")

    if outing.is_owner(request.user):
        messages.info(request, "You already own this outing.")
    elif outing.is_invited(request.user):
        messages.info(request, "You're already invited to this outing.")
    else:
        join_request, created = JoinRequest.objects.get_or_create(
            outing=outing, user=request.user
        )
        if created:
            messages.success(request, "Join request sent to the organizer.")
        elif join_request.status == JoinRequest.APPROVED:
            messages.info(request, "You're already a member of this outing.")
        elif join_request.status == JoinRequest.REJECTED:
            messages.warning(request, "The organizer declined your request.")
        else:
            messages.info(request, "Your join request is still pending.")

    return redirect(safe_next(request, fallback))


@login_required
def join_request_list(request, outing_id):
    outing = get_object_or_404(Outing, pk=outing_id, owner=request.user)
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
def review_join_request(request, outing_id, join_request_id):
    outing = get_object_or_404(Outing, pk=outing_id, owner=request.user)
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
        join_request.status = new_status
        join_request.save(update_fields=["status"])
        messages.success(
            request,
            f"{join_request.user.username}'s request was {new_status}.",
        )
    else:
        messages.error(request, "Unknown action.")

    return redirect("join_request_list", outing_id=outing.id)


@login_required
def invite_member(request, outing_id):
    outing = get_object_or_404(Outing, pk=outing_id, owner=request.user)

    if request.method == "POST":
        form = InviteMemberForm(request.POST, outing=outing)
        if form.is_valid():
            invited_user = form.cleaned_data["invited_user"]
            with transaction.atomic():
                outing.invited_members.add(invited_user)
                # An invitation settles any pending request from the same person.
                outing.join_requests.filter(
                    user=invited_user, status=JoinRequest.PENDING
                ).update(status=JoinRequest.APPROVED)
            messages.success(request, f"Invited {invited_user.username}.")
            return redirect(
                safe_next(request, reverse("outing_detail", args=[outing.id]))
            )
    else:
        form = InviteMemberForm(outing=outing)

    return render(
        request,
        "outings/invite_member_form.html",
        {"form": form, "outing": outing},
    )


@login_required
@require_POST
def remove_member(request, outing_id, user_id):
    outing = get_object_or_404(Outing, pk=outing_id, owner=request.user)
    member = get_object_or_404(get_user_model(), pk=user_id)

    if member.pk == outing.owner_id:
        messages.error(request, "You can't remove yourself from your own outing.")
        return redirect("outing_detail", outing_id=outing.id)

    with transaction.atomic():
        outing.invited_members.remove(member)
        outing.join_requests.filter(
            user=member, status=JoinRequest.APPROVED
        ).delete()
        ActivityVote.objects.filter(user=member, activity__outing=outing).delete()

    messages.success(request, f"{member.username} was removed from the outing.")
    return redirect("outing_detail", outing_id=outing.id)
