"""Single entry point for notifications: ``notify()``.

Every event (invites, join decisions, new activities and comments, status
changes, reminders, friend requests) creates in-app ``Notification`` rows. The
actor never notifies themselves, and duplicates in ``recipients`` collapse.

Email is optional and off by default: it goes out only when the
``NOTIFICATION_EMAILS_ENABLED`` setting is on **and** the recipient opted in on
their profile **and** has an email address. Emails are sent after the
surrounding transaction commits, and a mail failure never breaks the request.
"""

import logging

from django.conf import settings
from django.core.mail import send_mail
from django.db import transaction

from .models import Notification, Profile

logger = logging.getLogger(__name__)

EMAIL_SUBJECT_PREFIX = "[Our Little Circle] "


def notify(recipients, kind, message, *, actor=None, outing=None, url=""):
    """Create one notification per distinct recipient (minus the actor).

    Returns the list of created notifications.
    """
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
                url=url[:300],
            )
        )
    if not rows:
        return []
    created = Notification.objects.bulk_create(rows)
    if getattr(settings, "NOTIFICATION_EMAILS_ENABLED", False):
        recipient_ids = [row.recipient_id for row in rows]
        transaction.on_commit(lambda: _send_emails(recipient_ids, message, url))
    return created


def _send_emails(recipient_ids, message, url):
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
            send_mail(
                EMAIL_SUBJECT_PREFIX + message[:80],
                f"{message}{link}\n\nYou can turn these emails off on your profile.",
                None,
                [email],
            )
        except Exception:  # noqa: BLE001 - mail must never break the request
            logger.exception("Couldn't email notification to user %s", profile.user_id)
