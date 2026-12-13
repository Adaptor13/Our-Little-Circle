"""Circles: lasting friend groups with a bucket list, above outings.

Circles are members-only. Anyone who isn't a member gets 404 (never 403), and
anonymous visitors are sent to log in. Joining needs consent: the owner
*invites* (CircleInvitation), and only accepting creates the membership. A
pending invitee sees the invitation on /circles/ but not the circle itself. Owner-only views look the circle up
with ``owner=request.user``. Membership never grants access to an outing:
planning from a circle *invites* the chosen members, once.
"""

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Count, Prefetch
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import ngettext
from django.views.decorators.http import require_POST

from .forms import (
    CircleForm,
    CircleIdeaForm,
    CircleMemberForm,
    CircleOutingOptionsForm,
    OutingForm,
    check_picked_members,
)
from .chat import annotate_unread_chat
from .meetups import (
    accept_circle_invitation,
    close_circle_invitation,
    finish_circle_outing,
    invite_to_circle,
)
from .models import (
    Circle,
    CircleIdea,
    CircleInvitation,
    CircleMembership,
    Outing,
    friends_of,
)
from .views import safe_next, warn_if_location_unresolved


def member_circle(request, public_id):
    """The circle, if the signed-in user belongs to it; 404 otherwise."""
    return get_object_or_404(
        Circle.objects.for_member(request.user).select_related("owner__profile"),
        public_id=public_id,
    )


def owned_circle(request, public_id):
    return get_object_or_404(Circle, public_id=public_id, owner=request.user)


@login_required
def circle_list(request):
    circles = (
        Circle.objects.for_member(request.user)
        .select_related("owner__profile")
        .annotate(member_count=Count("memberships", distinct=True))
        .prefetch_related(
            Prefetch(
                "outings",
                queryset=Outing.objects.visible_to(request.user)
                .active()
                .not_ended()
                .upcoming()
                .order_by("proposed_date"),
                to_attr="upcoming_outings",
            )
        )
        .order_by("name", "id")
    )
    # Invitations waiting for this user: what they can see is limited to
    # the circle's name, description, size and who invited them.
    invitations = (
        CircleInvitation.objects.pending()
        .filter(user=request.user)
        .select_related("circle", "invited_by__profile")
        .annotate(member_count=Count("circle__memberships", distinct=True))
        .order_by("-invited_at")
    )
    return render(
        request,
        "outings/circle_list.html",
        {"circles": circles, "invitations": invitations},
    )


@login_required
def circle_create(request):
    if request.method == "POST":
        form = CircleForm(request.POST)
        if form.is_valid():
            with transaction.atomic():
                circle = form.save(commit=False)
                circle.owner = request.user
                circle.save()
                CircleMembership.objects.create(
                    circle=circle, user=request.user, added_by=request.user
                )
            messages.success(request, _("“%(name)s” is ready. Add your people next.") % {"name": circle.name})
            return redirect("circle_add_members", public_id=circle.public_id)
    else:
        form = CircleForm()
    return render(request, "outings/circle_form.html", {"form": form})


@login_required
def circle_detail(request, public_id):
    circle = member_circle(request, public_id)
    # Only outings this member may see: the circle never widens access.
    outings = annotate_unread_chat(
        Outing.objects.visible_to(request.user)
        .filter(circle=circle)
        .select_related("owner__profile"),
        request.user,
    )
    ideas = circle.ideas.select_related("suggested_by__profile")
    is_owner = circle.is_owner(request.user)
    return render(
        request,
        "outings/circle_detail.html",
        {
            "circle": circle,
            "is_owner": is_owner,
            "members": circle.member_list(),
            # Only the owner sees who hasn't answered yet.
            "pending_invitations": (
                circle.invitations.pending().select_related("user__profile").order_by("invited_at")
                if is_owner else []
            ),
            "upcoming": outings.active().not_ended().upcoming().with_headcount().order_by("proposed_date", "created_at"),
            "past": outings.exclude(
                pk__in=outings.active().not_ended().upcoming().values("pk")
            ).order_by("-proposed_date", "-created_at")[:12],
            "open_ideas": [idea for idea in ideas if not idea.is_done],
            "done_ideas": [idea for idea in ideas if idea.is_done],
            "idea_form": CircleIdeaForm(circle=circle),
        },
    )


@login_required
def circle_update(request, public_id):
    circle = owned_circle(request, public_id)
    if request.method == "POST":
        form = CircleForm(request.POST, instance=circle)
        if form.is_valid():
            form.save()
            messages.success(request, _("Circle saved."))
            return redirect(circle)
    else:
        form = CircleForm(instance=circle)
    return render(request, "outings/circle_form.html", {"form": form, "circle": circle})


@login_required
@require_POST
def circle_delete(request, public_id):
    circle = owned_circle(request, public_id)
    name = circle.name
    # Outings keep existing (Outing.circle is SET_NULL); only the group goes.
    circle.delete()
    messages.success(request, _("“%(name)s” was deleted. Its outings are still there.") % {"name": name})
    return redirect("circle_list")


@login_required
def circle_add_members(request, public_id):
    """Invite people (owner only). Nobody joins until they accept."""
    circle = owned_circle(request, public_id)
    if request.method == "POST":
        form = CircleMemberForm(request.POST, circle=circle, adder=request.user)
        if form.is_valid():
            people = form.cleaned_data["new_members"]
            with transaction.atomic():
                invite_to_circle(circle, people, request.user)
            names = ", ".join(person.username for person in people)
            messages.success(
                request,
                _("Invited %(names)s. They'll join %(circle)s once they accept.")
                % {"names": names, "circle": circle.name},
            )
            return redirect(safe_next(request, circle.get_absolute_url()))
    else:
        form = CircleMemberForm(circle=circle, adder=request.user)
    return render(
        request,
        "outings/circle_members_form.html",
        {
            "form": form,
            "circle": circle,
            "has_friends": friends_of(request.user).exists(),
            "pending_invitations": circle.invitations.pending().select_related("user__profile"),
        },
    )


def my_pending_invitation(request, public_id):
    """The signed-in user's pending invitation to this circle, else 404."""
    return get_object_or_404(
        CircleInvitation.objects.pending().select_related("circle__owner", "invited_by"),
        circle__public_id=public_id,
        user=request.user,
    )


@login_required
@require_POST
def circle_invite_accept(request, public_id):
    invitation = my_pending_invitation(request, public_id)
    circle = invitation.circle
    auto_invited = accept_circle_invitation(invitation)
    count = len(auto_invited)
    text = _("You joined %(circle)s.") % {"circle": circle.name}
    if count:
        text += " " + ngettext(
            "You're also invited to %(n)s upcoming circle outing.",
            "You're also invited to %(n)s upcoming circle outings.",
            count,
        ) % {"n": count}
    messages.success(request, text)
    return redirect(circle)


@login_required
@require_POST
def circle_invite_decline(request, public_id):
    invitation = my_pending_invitation(request, public_id)
    close_circle_invitation(invitation, CircleInvitation.DECLINED)
    # Quiet on purpose: the owner isn't notified, and can invite again later.
    messages.info(request, _("You declined the invitation to %(circle)s.") % {"circle": invitation.circle.name})
    return redirect("circle_list")


@login_required
@require_POST
def circle_invite_cancel(request, public_id, user_id):
    """The owner withdraws a pending invitation."""
    circle = owned_circle(request, public_id)
    invitation = get_object_or_404(
        CircleInvitation.objects.pending().select_related("user"), circle=circle, user_id=user_id
    )
    close_circle_invitation(invitation, CircleInvitation.CANCELLED)
    messages.success(request, _("Cancelled the invitation for %(name)s.") % {"name": invitation.user.username})
    return redirect(safe_next(request, circle.get_absolute_url()))


@login_required
@require_POST
def circle_remove_member(request, public_id, user_id):
    """The owner removes someone, or a member removes themselves (leaves)."""
    circle = member_circle(request, public_id)
    member = get_object_or_404(get_user_model(), pk=user_id)
    leaving = member.pk == request.user.pk
    if not (leaving or circle.is_owner(request.user)):
        raise Http404
    if member.pk == circle.owner_id:
        messages.error(
            request,
            _("The organizer can't leave their own circle. Delete it instead if it's done."),
        )
        return redirect(circle)

    # Leaving a circle doesn't touch outing invitations: each outing's
    # organizer decides who's on it.
    CircleMembership.objects.filter(circle=circle, user=member).delete()
    if leaving:
        messages.success(request, _("You left “%(name)s”.") % {"name": circle.name})
        return redirect("circle_list")
    messages.success(request, _("%(name)s was removed from the circle.") % {"name": member.username})
    return redirect(circle)


# --- bucket list ---------------------------------------------------------------


def ideas_url(circle):
    return f"{circle.get_absolute_url()}#ideas"


@login_required
@require_POST
def circle_idea_create(request, public_id):
    circle = member_circle(request, public_id)
    form = CircleIdeaForm(request.POST, circle=circle)
    if form.is_valid():
        idea = form.save(commit=False)
        idea.circle = circle
        idea.suggested_by = request.user
        idea.save()
        messages.success(request, _("Added “%(title)s” to the bucket list.") % {"title": idea.title})
    else:
        errors = [error for field in form.errors.values() for error in field]
        messages.error(request, " ".join(errors) or _("That idea couldn't be added."))
    return redirect(ideas_url(circle))


@login_required
@require_POST
def circle_idea_toggle(request, public_id, idea_id):
    circle = member_circle(request, public_id)
    idea = get_object_or_404(CircleIdea, pk=idea_id, circle=circle)
    idea.done_at = None if idea.is_done else timezone.now()
    idea.save(update_fields=["done_at"])
    messages.success(
        request,
        (_("Ticked off “%(title)s”.") if idea.is_done else _("“%(title)s” is back on the list."))
        % {"title": idea.title},
    )
    return redirect(ideas_url(circle))


@login_required
@require_POST
def circle_idea_delete(request, public_id, idea_id):
    circle = member_circle(request, public_id)
    idea = get_object_or_404(CircleIdea, pk=idea_id, circle=circle)
    if not (idea.suggested_by_id == request.user.pk or circle.is_owner(request.user)):
        raise Http404
    idea.delete()
    messages.success(request, _("Idea removed."))
    return redirect(ideas_url(circle))


# --- planning from a circle ------------------------------------------------------


@login_required
def circle_outing_create(request, public_id):
    """A normal new outing, linked to the circle, with its members invited and
    any chosen bucket-list ideas added as activities."""
    circle = member_circle(request, public_id)
    if request.method == "POST":
        form = OutingForm(request.POST, request.FILES, user=request.user)
        options = CircleOutingOptionsForm(request.POST, circle=circle, user=request.user)
        # Both forms first, so every problem shows at once.
        valid = form.is_valid() & options.is_valid()
        if valid and check_picked_members(options, form.cleaned_data.get("max_participants")):
            with transaction.atomic():
                outing = form.save(commit=False)
                outing.owner = request.user
                outing.circle = circle
                outing.auto_invite_circle_members = options.cleaned_data["auto_invite"]
                outing.save()
                invitees = finish_circle_outing(
                    outing, circle, request.user, options.cleaned_data
                )
            if invitees:
                text = ngettext(
                    "“%(title)s” has been created and %(n)s circle member invited.",
                    "“%(title)s” has been created and %(n)s circle members invited.",
                    len(invitees),
                ) % {"title": outing.title, "n": len(invitees)}
            else:
                text = _("“%(title)s” has been created.") % {"title": outing.title}
            messages.success(request, text)
            warn_if_location_unresolved(request, form)
            return redirect("outing_detail", public_id=outing.public_id)
    else:
        form = OutingForm(
            user=request.user,
            initial={"visibility": Outing.PRIVATE, "circle": circle.pk},
        )
        options = CircleOutingOptionsForm(circle=circle, user=request.user)

    return render(
        request,
        "outings/outing_form.html",
        {
            "form": form,
            "circle_options_form": options,
            "for_circle": circle,
            "cancel_url": circle.get_absolute_url(),
        },
    )
