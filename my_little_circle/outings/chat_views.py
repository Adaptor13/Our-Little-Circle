"""Outing chat endpoints: JSON for the polling client, redirects for plain forms.

Every view looks the outing up through ``Outing.objects.plannable_by(user)``
(organizer, invited and approved members who can still see it). Anyone else,
anonymous visitors included, gets 404: never 403 and never a login redirect,
so a chat URL reveals nothing about a private outing.

A request that sends ``Accept: application/json`` gets JSON; otherwise the
views behave like the rest of the app (POST, then redirect to ``#chat``).
"""

from django.contrib import messages
from django.db.models import Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect
from django.utils.translation import gettext as _
from django.views.decorators.http import require_GET, require_POST

from .chat import (
    ARCHIVED_CHAT,
    POLL_INTERVAL_SECONDS,
    latest_messages,
    live_ids,
    mark_chat_read,
    messages_after,
    messages_before,
    rate_limit_message,
    seconds_until_can_send,
    serialize_message,
)
from .forms import OutingMessageForm
from .models import Outing, OutingMessage
from .views import outing_url

# API misuse, never shown in the UI: stays English.
BAD_CURSOR = "“{}” must be a message id (a whole number)."


def chat_outing_or_404(request, public_id):
    return get_object_or_404(
        Outing.objects.plannable_by(request.user).select_related("owner"),
        public_id=public_id,
    )


def wants_json(request):
    return "application/json" in request.headers.get("Accept", "")


def chat_json(data, status=200):
    response = JsonResponse(data, status=status)
    # Participant-only content: never cache it in shared or browser caches.
    response["Cache-Control"] = "private, no-store"
    return response


def parse_cursor(value):
    """A cursor parameter as a non-negative int; None when absent; ValueError if bad."""
    if value is None or value == "":
        return None
    cursor = int(value)
    if cursor < 0:
        raise ValueError("negative cursor")
    return cursor


@require_GET
def chat_messages(request, public_id):
    """Messages as JSON, oldest first. One of:

    - no cursor: the latest page (``has_older``);
    - ``after=<id>``: only newer messages (``has_more`` = poll again now);
      the read cursor moves to the newest one returned;
    - ``before=<id>``: the page just older than ``id`` (``has_older``).

    ``oldest=<id>`` (the first message the client shows) adds ``live_ids``
    and ``live_from``, so the client can drop messages deleted elsewhere.
    """
    outing = chat_outing_or_404(request, public_id)
    cursors = {}
    for name in ("after", "before", "oldest"):
        try:
            cursors[name] = parse_cursor(request.GET.get(name))
        except ValueError:
            return chat_json({"error": BAD_CURSOR.format(name)}, 400)
    after, before, oldest = cursors["after"], cursors["before"], cursors["oldest"]
    if after is not None and before is not None:
        return chat_json({"error": "Use either “after” or “before”, not both."}, 400)

    has_more = False
    has_older = None
    if before is not None:
        page, has_older = messages_before(outing, before)
    elif after is not None:
        page, has_more = messages_after(outing, after)
    else:
        page, has_older = latest_messages(outing)

    newest = page[-1].pk if page else 0
    last_id = max(newest, after or 0) if before is None else (after or 0)
    if before is None:
        # A visible tab fetching new messages has read them.
        mark_chat_read(outing, request.user, newest)

    data = {
        "messages": [serialize_message(m, request, outing) for m in page],
        "last_id": last_id,
        "first_id": page[0].pk if page else None,
        "has_more": has_more,
        "has_older": has_older,
        "can_post": not outing.is_archived,
        "poll_seconds": POLL_INTERVAL_SECONDS,
    }
    if oldest is not None:
        data["live_ids"], data["live_from"] = live_ids(outing, oldest)
    return chat_json(data)


@require_POST
def chat_send(request, public_id):
    outing = chat_outing_or_404(request, public_id)
    as_json = wants_json(request)

    if outing.is_archived:
        if as_json:
            return chat_json({"error": ARCHIVED_CHAT}, 409)
        messages.info(request, ARCHIVED_CHAT)
        return redirect(outing_url(outing, "chat"))

    wait = seconds_until_can_send(request.user)
    if wait:
        error = rate_limit_message(wait)
        if as_json:
            response = chat_json({"error": error, "retry_after": wait}, 429)
            response["Retry-After"] = str(wait)
            return response
        messages.error(request, error)
        return redirect(outing_url(outing, "chat"))

    form = OutingMessageForm(request.POST)
    if form.is_valid():
        message = form.save(commit=False)
        message.outing = outing
        message.author = request.user
        message.save()
        if as_json:
            return chat_json({"message": serialize_message(message, request, outing)}, 201)
        # No toast: the message itself appears at #chat.
        return redirect(outing_url(outing, "chat"))

    error = " ".join(form.errors.get("body", [_("That message couldn't be sent.")]))
    if as_json:
        return chat_json({"error": error}, 400)
    messages.error(request, error)
    return redirect(outing_url(outing, "chat"))


@require_POST
def chat_delete(request, public_id, message_id):
    """Authors delete their own messages; the organizer may delete any.
    Works on archived outings too (tidying up is not planning)."""
    outing = chat_outing_or_404(request, public_id)
    message = get_object_or_404(
        OutingMessage.objects.filter(outing=outing).filter(
            Q(author=request.user) | Q(outing__owner=request.user)
        ),
        pk=message_id,
    )
    deleted_id = message.pk
    message.delete()
    if wants_json(request):
        return chat_json({"deleted": deleted_id})
    messages.success(request, _("Message deleted."))
    return redirect(outing_url(outing, "chat"))
