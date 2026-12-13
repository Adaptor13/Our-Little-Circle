"""Single entry point for notifications: ``notify()``.

Every event (invites, join decisions, new activities and comments, status
changes, reminders, friend requests) creates in-app ``Notification`` rows. The
actor never notifies themselves, and duplicates in ``recipients`` collapse.

**Language.** The person reading a notification isn't the person who caused
it, so a finished sentence can't be stored. Pass a ``notice()``: an English
msgid plus parameters, saved as ``Notification.message_data`` and translated
when shown (``notification.text``). Parameters are plain text (names, titles:
never translated), ``Term("Planned")`` (a translatable word) or ``Day(date,
"D j M")`` (a date whose format is translatable). ``Notification.message``
keeps the English sentence for the admin and as a fallback.

Email is optional and off by default: it goes out only when the
``NOTIFICATION_EMAILS_ENABLED`` setting is on **and** the recipient opted in on
their profile **and** has an email address. Emails are sent after the
surrounding transaction commits, in the recipient's ``Profile.language``, and a
mail failure never breaks the request.
"""

import logging
from datetime import date

from django.conf import settings
from django.core.mail import send_mail
from django.db import transaction
from django.utils.formats import date_format
from django.utils.translation import gettext as _
from django.utils.translation import gettext_noop, ngettext, override

logger = logging.getLogger(__name__)

EMAIL_SUBJECT_PREFIX = "[Our Little Circle] "


# --- translatable payloads ------------------------------------------------------
# update_translations extracts the literals passed to notice(), notice_plural(),
# Term() and Day(), so always write them inline.


class Term:
    """A word or phrase to translate, e.g. a status: ``Term("Planned")``."""

    def __init__(self, msgid, lower=False):
        self.msgid, self.lower = str(msgid), lower

    def to_json(self):
        return {"term": self.msgid, "lower": self.lower}


class Day:
    """A date shown in the reader's own format."""

    def __init__(self, value, fmt):
        self.value, self.fmt = value, fmt

    def to_json(self):
        return {"day": self.value.isoformat(), "format": self.fmt}


def notice(msgid, **params):
    """A translatable sentence: ``notice("%(name)s joined %(circle)s.", name=…)``."""
    return _payload(msgid, None, None, params)


def notice_plural(singular, plural, n, **params):
    """Like ngettext; ``%(n)s`` is available in both forms."""
    return _payload(singular, plural, n, {**params, "n": n})


#: No longer sent but still stored (payloads filled in by migration 0025):
#: listed here so the sentence stays in the catalogs.
LEGACY_MSGIDS = (gettext_noop("%(name)s added you to the circle %(circle)s."),)


def _payload(msgid, plural, n, params):
    data = {
        "msgid": msgid,
        "params": {
            key: value.to_json() if isinstance(value, (Term, Day)) else str(value)
            for key, value in params.items()
        },
    }
    if plural is not None:
        data.update(plural=plural, n=n)
    return data


def _render_param(value):
    if not isinstance(value, dict):
        return value
    if "term" in value:
        text = _(value["term"])
        return text.lower() if value.get("lower") else text
    return date_format(date.fromisoformat(value["day"]), _(value["format"]))


def render_notice(data):
    """The sentence in the active language. Raises on a malformed payload."""
    params = {key: _render_param(value) for key, value in data["params"].items()}
    if "plural" in data:
        text = ngettext(data["msgid"], data["plural"], data["n"])
    else:
        text = _(data["msgid"])
    return text % params


# --- sending ---------------------------------------------------------------------


def notify(recipients, kind, message, *, actor=None, outing=None, url=""):
    """Create one notification per distinct recipient (minus the actor).

    ``message`` is a ``notice()``, or a plain string that is shown as it is in
    every language. Returns the list of created notifications.
    """
    from .models import Notification

    data = message if isinstance(message, dict) else {}
    if data:
        with override("en"):
            message = render_notice(data)

    seen, rows = set(), []
    for user in recipients:
        if user is None or user.pk in seen:
            continue
        if actor is not None and user.pk == actor.pk:
            continue
        seen.add(user.pk)
        rows.append(
            Notification(
                recipient=user,
                actor=actor,
                kind=kind,
                outing=outing,
                message=message[:300],
                message_data=data,
                url=url[:300],
            )
        )
    if not rows:
        return []
    created = Notification.objects.bulk_create(rows)
    if getattr(settings, "NOTIFICATION_EMAILS_ENABLED", False):
        recipient_ids = [row.recipient_id for row in rows]
        transaction.on_commit(lambda: _send_emails(recipient_ids, message, data, url))
    return created


def _send_emails(recipient_ids, message, data, url):
    from .language import in_language
    from .models import Profile

    profiles = Profile.objects.filter(
        user_id__in=recipient_ids, email_notifications=True
    ).select_related("user")
    base = getattr(settings, "SITE_URL", "").rstrip("/")
    link = f"\n\n{base}{url}" if base and url else ""
    for profile in profiles:
        email = profile.user.email
        if not email:
            continue
        try:
            with in_language(profile.language):
                text = render_notice(data) if data else message
                footer = _("You can turn these emails off on your profile.")
            send_mail(
                EMAIL_SUBJECT_PREFIX + text[:80],
                f"{text}{link}\n\n{footer}",
                None,
                [email],
            )
        except Exception:  # noqa: BLE001 - mail must never break the request
            logger.exception("Couldn't email notification to user %s", profile.user_id)
