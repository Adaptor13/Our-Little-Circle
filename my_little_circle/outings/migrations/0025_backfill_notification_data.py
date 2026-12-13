"""Give notifications written before 0024 a translatable payload.

Old rows hold a finished English sentence. Each sentence came from one of a few
templates, so the names can be read back out of it. The payload is stored only
if it rebuilds the stored sentence exactly; anything else (an unknown wording,
a truncated message, a reminder with its English date) keeps showing its
English text. ``message`` is never changed, so reversing just drops the data.
"""

import re

from django.db import migrations

STATUSES = {"planned": "Planned", "confirmed": "Confirmed", "completed": "Completed"}

# kind -> templates, most specific first.
TEMPLATES = {
    "invited": [
        "You're invited to %(outing)s: it includes everyone in %(circle)s.",
        "%(name)s planned the next meetup: %(outing)s.",
        "%(name)s invited you to %(outing)s (%(circle)s).",
        "%(name)s invited you to %(outing)s.",
    ],
    "join_requested": ["%(name)s asked to join %(outing)s."],
    "join_approved": ["You're in! %(name)s approved your request to join %(outing)s."],
    "join_rejected": ["Your request to join %(outing)s was declined."],
    "activity_added": ["%(name)s suggested “%(activity)s” for %(outing)s."],
    "comment_added": ["%(name)s commented on “%(activity)s” (%(outing)s)."],
    "status_changed": ["%(outing)s is now %(status)s."],
    "friend_request": ["%(name)s sent you a friend request."],
    "friend_accepted": ["%(name)s accepted your friend request."],
    "circle_invited": ["%(name)s invited you to join the circle %(circle)s."],
    "circle_added": ["%(name)s added you to the circle %(circle)s."],
    "circle_joined": ["%(name)s joined your circle %(circle)s."],
}


def match_template(template, message, outing_title):
    """The template's parameters as found in ``message``, or None."""
    pattern = ""
    for part in re.split(r"(%\(\w+\)s)", template):
        name = re.fullmatch(r"%\((\w+)\)s", part)
        if not name:
            pattern += re.escape(part)
        elif name[1] == "outing" and outing_title:
            # Known, so titles that look like the sentence around them are safe.
            pattern += f"(?P<outing>{re.escape(outing_title)})"
        else:
            pattern += f"(?P<{name[1]}>.+)"
    found = re.fullmatch(pattern, message, re.S)
    return found.groupdict() if found else None


def payload(kind, message, outing_title=""):
    for template in TEMPLATES.get(kind, ()):
        params = match_template(template, message, outing_title)
        if params is None or template % params != message:
            continue
        if "status" in params:
            if params["status"] not in STATUSES:
                continue
            params["status"] = {"term": STATUSES[params["status"]], "lower": True}
        return {"msgid": template, "params": params}
    return None


def backfill(apps, schema_editor):
    Notification = apps.get_model("outings", "Notification")
    changed = []
    rows = Notification.objects.filter(message_data={}).select_related("outing")
    for row in rows.iterator(chunk_size=500):
        data = payload(row.kind, row.message, row.outing.title if row.outing_id else "")
        if data:
            row.message_data = data
            changed.append(row)
    Notification.objects.bulk_update(changed, ["message_data"], batch_size=200)


class Migration(migrations.Migration):

    dependencies = [
        ("outings", "0024_member_language_and_notification_data"),
    ]

    operations = [migrations.RunPython(backfill, migrations.RunPython.noop)]
