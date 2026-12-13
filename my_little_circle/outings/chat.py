"""Participant-only outing chat: paging, read cursors, rate limit, serialisation.

No WebSockets: the detail page renders the latest messages, then the browser
polls ``chat/messages/?after=<last id>&oldest=<first shown id>`` (see
chat_views.py and hook 10 in static/outings/js/app.js). Message ids only grow,
so the pk is the cursor in both directions (``after`` / ``before``).
Access control lives in the views (``Outing.objects.plannable_by``).
"""

import math
from datetime import timedelta

from django.db.models import (
    BigIntegerField,
    Case,
    Count,
    Exists,
    IntegerField,
    OuterRef,
    Q,
    Subquery,
    Value,
    When,
)
from django.db.models.functions import Coalesce
from django.template.loader import render_to_string
from django.utils import timezone
from django.utils.translation import gettext_lazy, ngettext

from .forms import OutingMessageForm
from .models import JoinRequest, Outing, OutingChatRead, OutingMessage, display_name

#: Most messages rendered on the page or returned by one request.
CHAT_PAGE_SIZE = 50
#: How often an open, visible tab polls for new messages.
POLL_INTERVAL_SECONDS = 25
#: Per-user send limit, across all outings: this many messages per window.
RATE_LIMIT_MESSAGES = 10
RATE_LIMIT_WINDOW_SECONDS = 60
#: ``live_ids`` covers at most this many of the newest ids (the client
#: only prunes inside the range it was given).
LIVE_IDS_LIMIT = 1000

ARCHIVED_CHAT = gettext_lazy("This outing is archived, so its chat is read-only.")


def _messages(outing):
    return outing.chat_messages.select_related("author__profile")


# --- paging -------------------------------------------------------------------


def latest_messages(outing, limit=CHAT_PAGE_SIZE):
    """The newest ``limit`` messages, oldest first, and whether older ones exist."""
    page = list(_messages(outing).order_by("-id")[: limit + 1])
    return list(reversed(page[:limit])), len(page) > limit


def messages_after(outing, after_id, limit=CHAT_PAGE_SIZE):
    """Up to ``limit`` messages with ``id > after_id``, oldest first, and
    whether more are waiting (the client should poll again straight away)."""
    page = list(_messages(outing).filter(id__gt=after_id).order_by("id")[: limit + 1])
    return page[:limit], len(page) > limit


def messages_before(outing, before_id, limit=CHAT_PAGE_SIZE):
    """The ``limit`` messages just older than ``before_id``, oldest first, and
    whether there are older ones still (the "Load older messages" button)."""
    page = list(_messages(outing).filter(id__lt=before_id).order_by("-id")[: limit + 1])
    return list(reversed(page[:limit])), len(page) > limit


def live_ids(outing, oldest_id):
    """Ids of messages that still exist from ``oldest_id`` on, ascending.

    Polling only appends, so this is how other open tabs learn about
    deletions: the client drops any shown message (in the covered range)
    whose id isn't listed. Returns ``(ids, covered_from)``; ``covered_from``
    is higher than ``oldest_id`` if the list was capped.
    """
    ids = list(
        outing.chat_messages.filter(id__gte=oldest_id)
        .order_by("-id")
        .values_list("id", flat=True)[:LIVE_IDS_LIMIT]
    )
    ids.reverse()
    covered_from = oldest_id if len(ids) < LIVE_IDS_LIMIT else ids[0]
    return ids, covered_from


# --- rate limit ---------------------------------------------------------------


def seconds_until_can_send(user, now=None):
    """0 if ``user`` may send now, else how many seconds to wait.

    Counts the user's own recent messages in the database (indexed on
    author + created_at), so it holds across processes and needs no cache
    backend: fine for SQLite and a single PythonAnywhere worker alike.
    """
    now = now or timezone.now()
    window = timedelta(seconds=RATE_LIMIT_WINDOW_SECONDS)
    recent = list(
        OutingMessage.objects.filter(author=user, created_at__gt=now - window)
        .order_by("-created_at")
        .values_list("created_at", flat=True)[:RATE_LIMIT_MESSAGES]
    )
    if len(recent) < RATE_LIMIT_MESSAGES:
        return 0
    # The oldest of the last N messages has to age out of the window.
    wait = (recent[-1] + window - now).total_seconds()
    return max(1, math.ceil(wait))


def rate_limit_message(seconds):
    return ngettext(
        "You're sending messages quickly. Try again in %(n)s second.",
        "You're sending messages quickly. Try again in %(n)s seconds.",
        seconds,
    ) % {"n": seconds}


# --- read cursors and unread counts ---------------------------------------------


def last_read_id(outing, user):
    row = OutingChatRead.objects.filter(outing=outing, user=user).values("last_read_id").first()
    return row["last_read_id"] if row else 0


def unread_count(outing, user, since_id=None):
    """Messages from others newer than the user's read cursor."""
    since_id = last_read_id(outing, user) if since_id is None else since_id
    return outing.chat_messages.filter(id__gt=since_id).exclude(author=user).count()


def mark_chat_read(outing, user, message_id):
    """Move the user's read cursor forward to ``message_id`` (never back).

    Writes only when the cursor actually moves, so idle polls cost a read.
    """
    if not message_id or not user.is_authenticated:
        return
    moved = OutingChatRead.objects.filter(
        outing=outing, user=user, last_read_id__lt=message_id
    ).update(last_read_id=message_id, updated_at=timezone.now())
    if not moved:
        OutingChatRead.objects.get_or_create(
            outing=outing, user=user, defaults={"last_read_id": message_id}
        )


def annotate_unread_chat(outings, user):
    """Add ``unread_chat_count`` to an outing queryset (one query, no N+1).

    Counted only where ``user`` is a participant (owner, invited or approved);
    0 elsewhere, so a card never hints at a chat the viewer can't open. Use it
    on querysets already limited by ``visible_to(user)``, which together make
    it the same rule as ``plannable_by``.
    """
    if not user.is_authenticated:
        return outings.annotate(unread_chat_count=Value(0, output_field=IntegerField()))
    read_cursor = OutingChatRead.objects.filter(
        outing=OuterRef("outing"), user=user
    ).values("last_read_id")[:1]
    unread = (
        OutingMessage.objects.filter(outing=OuterRef("pk"))
        .exclude(author=user)
        .filter(id__gt=Coalesce(Subquery(read_cursor), Value(0), output_field=BigIntegerField()))
        .order_by()
        .values("outing")
        .annotate(n=Count("id"))
        .values("n")
    )
    participant = (
        Q(owner=user)
        | Exists(
            Outing.invited_members.through.objects.filter(outing_id=OuterRef("pk"), user_id=user.pk)
        )
        | Exists(
            JoinRequest.objects.filter(
                outing=OuterRef("pk"), user=user, status=JoinRequest.APPROVED
            )
        )
    )
    return outings.annotate(
        unread_chat_count=Case(
            When(participant, then=Coalesce(Subquery(unread), Value(0))),
            default=Value(0),
            output_field=IntegerField(),
        )
    )


# --- rendering ------------------------------------------------------------------


def can_moderate(outing, user):
    return user.is_authenticated and outing.owner_id == user.pk


def serialize_message(message, request, outing):
    """JSON for one message. ``html`` is the server-rendered list item (same
    partial as the page, autoescaped), so the client never builds markup."""
    user = request.user
    return {
        "id": message.pk,
        "author": message.author.username,
        "author_name": display_name(message.author),
        "body": message.body,
        "created_at": timezone.localtime(message.created_at).isoformat(),
        "is_mine": message.author_id == user.pk,
        "can_delete": message.author_id == user.pk or can_moderate(outing, user),
        "html": render_to_string(
            "outings/_chat_message.html",
            {"message": message, "outing": outing, "is_owner": can_moderate(outing, user)},
            request=request,
        ),
    }


def chat_context(outing, user):
    """Template context for the chat card on outing_detail (participants only).

    Counts what's unread *before* moving the read cursor to the newest
    message: opening the outing page counts as reading its chat.
    """
    page, has_older = latest_messages(outing)
    previous_read = last_read_id(outing, user)
    newest_id = page[-1].pk if page else 0
    unread = unread_count(outing, user, since_id=previous_read) if newest_id > previous_read else 0
    mark_chat_read(outing, user, newest_id)
    return {
        "chat_messages": page,
        "chat_has_older": has_older,
        "chat_last_id": newest_id,
        "chat_unread_count": unread,
        "chat_form": OutingMessageForm(),
        "chat_can_post": not outing.is_archived,
        "chat_poll_seconds": POLL_INTERVAL_SECONDS,
        "chat_page_size": CHAT_PAGE_SIZE,
    }
