"""Creating outings from other things: "Plan the next meetup" and circles.

Both flows *pre-fill* an ordinary outing once, at creation. They never grant
access on their own: ``Outing.invited_members`` stays the only thing that lets
someone see a private outing, so every permission helper, the map, ``.ics``
and QR endpoints work unchanged.
"""

from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from .models import (
    Activity,
    CircleInvitation,
    CircleMembership,
    JoinRequest,
    Notification,
    Outing,
    display_name,
)
from .notifications import notice, notify

# Copied as-is from the source outing. Location is handled separately so its
# derived fields (map link, coordinates) come along without a network lookup.
CARRIED_FIELDS = ("description", "visibility", "voting_mode", "reminder_minutes")
LOCATION_FIELDS = (
    "location",
    "resolved_location_url",
    "latitude",
    "longitude",
    "coordinates_source",
)


def copy_activities(outing, sources, *, suggested_by=None):
    """Fresh activities (no votes or comments) on ``outing`` named after
    ``sources``: Activity or CircleIdea objects. Names already suggested on
    the outing (ignoring case) are skipped."""
    taken = {name.lower() for name in outing.activities.values_list("name", flat=True)}
    created = []
    for source in sources:
        name = getattr(source, "name", None) or source.title
        if name.lower() in taken:
            continue
        taken.add(name.lower())
        created.append(
            Activity.objects.create(
                outing=outing,
                name=name,
                description=getattr(source, "description", None) or getattr(source, "notes", ""),
                suggested_by=suggested_by or source.suggested_by,
            )
        )
    return created


def plan_next_outing(source, user, cleaned):
    """Create the next meetup after ``source`` for ``user`` (the new owner).

    ``cleaned`` is ``NextMeetupForm.cleaned_data``. Votes, comments, join
    requests, the banner and Memories photos are *not* copied: the new outing
    starts fresh, and no media file is ever shared between two outings.
    """
    with transaction.atomic():
        outing = Outing(
            owner=user,
            title=cleaned["title"],
            proposed_date=cleaned["proposed_date"],
            end_date=cleaned.get("end_date"),
            start_time=cleaned.get("start_time"),
            rsvp_deadline=cleaned.get("rsvp_deadline"),
            max_participants=cleaned.get("max_participants"),
            status=Outing.PLANNED,
            previous_outing=source,
        )
        for field in CARRIED_FIELDS:
            setattr(outing, field, getattr(source, field))
        if cleaned.get("keep_location"):
            for field in LOCATION_FIELDS:
                setattr(outing, field, getattr(source, field))
        # Keep the circle only while the new owner still belongs to it.
        if source.circle_id and source.circle.is_member(user):
            outing.circle = source.circle
            outing.auto_invite_circle_members = source.auto_invite_circle_members
        outing.save()

        invitees = [person for person in cleaned.get("members") or [] if person.pk != user.pk]
        outing.invited_members.add(*invitees)
        copy_activities(outing, cleaned.get("activities") or [])
        notify(
            invitees,
            Notification.INVITED,
            notice(
                "%(name)s planned the next meetup: %(outing)s.",
                name=display_name(user), outing=outing.title,
            ),
            actor=user,
            outing=outing,
            url=outing.get_absolute_url(),
        )
    return outing


def finish_circle_outing(outing, circle, user, options):
    """Link a just-saved outing to ``circle``: invite the chosen members and
    import the chosen bucket-list ideas. Call inside the view's atomic block.

    ``options`` is ``CircleOutingOptionsForm.cleaned_data``.
    """
    invitees = [person for person in options.get("members") or [] if person.pk != user.pk]
    outing.invited_members.add(*invitees)
    ideas = list(options.get("ideas") or [])
    copy_activities(outing, ideas)
    if ideas and options.get("mark_ideas_done"):
        circle.ideas.filter(pk__in=[idea.pk for idea in ideas]).update(done_at=timezone.now())
    notify(
        invitees,
        Notification.INVITED,
        notice(
            "%(name)s invited you to %(outing)s (%(circle)s).",
            name=display_name(user), outing=outing.title, circle=circle.name,
        ),
        actor=user,
        outing=outing,
        url=outing.get_absolute_url(),
    )
    return invitees


def auto_invite_outings(circle, today=None):
    """Circle outings that take in people who join the circle later: opted
    in, not archived, not completed, still upcoming, and organized by someone
    who is still in the circle."""
    return (
        circle.outings.filter(auto_invite_circle_members=True)
        .active()
        .upcoming(today)
        .exclude(status=Outing.COMPLETED)
        .filter(owner__circle_memberships__circle=circle)
        .select_related("owner")
        .distinct()
    )


def fit_newcomers(outing, people, circle):
    """Those of ``people`` a limited outing has room for, in order. Tells the
    organizer about anyone left out. Already approved people take no spot."""
    outing = Outing.objects.select_for_update().get(pk=outing.pk)
    going = set(
        outing.join_requests.filter(user__in=people, status=JoinRequest.APPROVED)
        .values_list("user_id", flat=True)
    )
    spots, fitting = outing.spots_left, []
    for person in people:
        if person.pk not in going:
            if not spots:
                notify(
                    [outing.owner],
                    Notification.CIRCLE_JOINED,
                    notice(
                        "%(name)s joined %(circle)s, but %(outing)s is full, so they weren't invited to it.",
                        name=display_name(person), circle=circle.name, outing=outing.title,
                    ),
                    actor=person,
                    outing=outing,
                    url=outing.get_absolute_url(),
                )
                continue
            spots -= 1
        fitting.append(person)
    return fitting


def auto_invite_new_circle_members(circle, people, *, actor=None, today=None):
    """Invite ``people`` (just added to ``circle``) to its auto-invite outings.

    Skips each outing's organizer, anyone already invited, and anyone the
    organizer removed by hand (``excluded_members``). A pending join request
    from the same person is approved, as with a direct invitation. An outing
    that is full takes nobody else; its organizer is told instead. Call inside
    the transaction that adds the memberships. Returns ``{outing: [users]}``.
    """
    people = list(people)
    invited = {}
    if not people:
        return invited
    for outing in auto_invite_outings(circle, today):
        skip = set(outing.invited_members.values_list("pk", flat=True))
        skip |= set(outing.excluded_members.values_list("pk", flat=True))
        skip.add(outing.owner_id)
        newcomers = [person for person in people if person.pk not in skip]
        if outing.max_participants:
            newcomers = fit_newcomers(outing, newcomers, circle)
        if not newcomers:
            continue
        outing.invited_members.add(*newcomers)
        outing.join_requests.filter(
            user__in=newcomers, status=JoinRequest.PENDING
        ).update(status=JoinRequest.APPROVED)
        notify(
            newcomers,
            Notification.INVITED,
            notice(
                "You're invited to %(outing)s: it includes everyone in %(circle)s.",
                outing=outing.title, circle=circle.name,
            ),
            actor=actor,
            outing=outing,
            url=outing.get_absolute_url(),
        )
        invited[outing] = newcomers
    return invited


# --- circle invitations (consent before membership) ---------------------------


def invite_to_circle(circle, people, inviter):
    """Create or reset pending invitations and notify the invitees.

    Nobody becomes a member here: membership (and with it circle access and
    auto-invites to circle outings) waits for accept_circle_invitation().
    Earlier declined, cancelled or accepted-then-left rows go back to
    pending. Call inside a transaction. Returns the invitations.
    """
    now = timezone.now()
    invitations = []
    for person in people:
        invitation, _ = CircleInvitation.objects.update_or_create(
            circle=circle,
            user=person,
            defaults={
                "invited_by": inviter,
                "status": CircleInvitation.PENDING,
                "invited_at": now,
                "responded_at": None,
            },
        )
        invitations.append(invitation)
    notify(
        people,
        Notification.CIRCLE_INVITED,
        notice(
            "%(name)s invited you to join the circle %(circle)s.",
            name=display_name(inviter), circle=circle.name,
        ),
        actor=inviter,
        url=reverse("circle_list") + "#invites",
    )
    return invitations


def accept_circle_invitation(invitation):
    """Make the invitee a member, then run the circle's auto-invites.

    Auto-invites happen on *accept* (not when invited), so nobody lands on an
    outing for a circle they never agreed to join. The inviter stays the
    actor of those outing invitations, so the newcomer is still notified.
    Returns ``{outing: [users]}`` from auto_invite_new_circle_members.
    """
    circle, user = invitation.circle, invitation.user
    with transaction.atomic():
        CircleMembership.objects.get_or_create(
            circle=circle, user=user, defaults={"added_by": invitation.invited_by}
        )
        invitation.status = CircleInvitation.ACCEPTED
        invitation.responded_at = timezone.now()
        invitation.save(update_fields=["status", "responded_at"])
        auto_invited = auto_invite_new_circle_members(
            circle, [user], actor=invitation.invited_by
        )
        notify(
            [circle.owner],
            Notification.CIRCLE_JOINED,
            notice(
                "%(name)s joined your circle %(circle)s.",
                name=display_name(user), circle=circle.name,
            ),
            actor=user,
            url=circle.get_absolute_url(),
        )
    return auto_invited


def close_circle_invitation(invitation, status):
    """Decline (by the invitee) or cancel (by the owner) a pending invitation."""
    invitation.status = status
    invitation.responded_at = timezone.now()
    invitation.save(update_fields=["status", "responded_at"])
