"""iCalendar (.ics, RFC 5545) export for a single outing.

Without a start time, an export is an all-day event: ``DTSTART;VALUE=DATE``
on the proposed date and an *exclusive* ``DTEND;VALUE=DATE`` on the day after
the last day (end date, else the proposed date). All-day DATE values carry no
time zone, so the event lands on the right calendar days for everyone.

With a start time, it is a timed event in *floating* local time (no TZID):
it shows at the same wall-clock time in every calendar, which matches how the
organizer typed it. A one-day outing lasts ``DEFAULT_DURATION``; a multi-day
outing ends at midnight after its last day. An outing reminder becomes a
``VALARM``. Kept dependency-free: the format needs only escaping, CRLF line
endings and 75-octet line folding.

The words we add (the description's labels and the alarm text) are in the
downloader's language; property names and values stay as the RFC defines them.
"""

from datetime import datetime, time, timedelta, timezone
from decimal import Decimal

from django.utils.text import slugify
from django.utils.translation import gettext as _

PRODID = "-//Our Little Circle//Outings//EN"
MAX_LINE_OCTETS = 75
DEFAULT_DURATION = timedelta(hours=2)
STATUS_MAP = {"planned": "TENTATIVE", "confirmed": "CONFIRMED", "completed": "CONFIRMED"}


def escape_text(value):
    """Escape a TEXT value (RFC 5545 §3.3.11)."""
    value = (value or "").replace("\r\n", "\n").replace("\r", "\n")
    value = value.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,")
    return value.replace("\n", "\\n")


def fold_line(line):
    """Fold a content line to at most 75 octets per physical line (§3.1).

    Continuation lines start with a single space; multi-byte UTF-8 characters
    are never split.
    """
    if len(line.encode("utf-8")) <= MAX_LINE_OCTETS:
        return line
    chunks, current, limit = [], "", MAX_LINE_OCTETS
    for char in line:
        if len((current + char).encode("utf-8")) > limit:
            chunks.append(current)
            current, limit = char, MAX_LINE_OCTETS - 1  # room for the leading space
        else:
            current += char
    chunks.append(current)
    return "\r\n ".join(chunks)


def _date(value):
    return value.strftime("%Y%m%d")


def _local_datetime(value):
    """Floating local date-time (RFC 5545 §3.3.5, form #1)."""
    return value.strftime("%Y%m%dT%H%M%S")


def _when_lines(outing):
    last_day = outing.end_date or outing.proposed_date
    if not outing.start_time:
        return [
            f"DTSTART;VALUE=DATE:{_date(outing.proposed_date)}",
            f"DTEND;VALUE=DATE:{_date(last_day + timedelta(days=1))}",
        ]
    start = datetime.combine(outing.proposed_date, outing.start_time)
    if last_day > outing.proposed_date:
        end = datetime.combine(last_day + timedelta(days=1), time(0, 0))
    else:
        end = start + DEFAULT_DURATION
    return [f"DTSTART:{_local_datetime(start)}", f"DTEND:{_local_datetime(end)}"]


def _alarm_lines(outing):
    if not outing.reminder_minutes:
        return []
    return [
        "BEGIN:VALARM",
        "ACTION:DISPLAY",
        f"DESCRIPTION:{escape_text(_('Reminder: %(title)s') % {'title': outing.title})}",
        f"TRIGGER:-PT{int(outing.reminder_minutes)}M",
        "END:VALARM",
    ]


def _location_text(outing):
    loc = outing.map_location
    if not loc:
        return ""
    # Plain text is what people typed; for links use the readable label and
    # keep a usable link where calendar apps can open it (in DESCRIPTION).
    return loc.raw if loc.kind == "place" else loc.label


def build_outing_ics(outing, *, url, host, now=None):
    """Return the .ics document (str, CRLF line endings) for ``outing``.

    ``url`` is the absolute outing page URL, ``host`` the site host used to
    make a globally unique UID. Raises ValueError if the outing has no date.
    """
    if not outing.proposed_date:
        raise ValueError("Outing has no proposed date.")

    now = now or datetime.now(timezone.utc)
    loc = outing.map_location
    location_text = _location_text(outing)

    description_parts = []
    if outing.description:
        description_parts.append(outing.description.strip())
    description_parts.append(_("Organized by %(name)s") % {"name": outing.owner.get_username()})
    if location_text:
        description_parts.append(_("Meeting place: %(place)s") % {"place": location_text})
    if loc and loc.directions_url:
        description_parts.append(_("Directions: %(url)s") % {"url": loc.directions_url})
    description_parts.append(_("Outing page: %(url)s") % {"url": url})

    uid_host = (host or "localhost").split(":")[0] or "localhost"
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        f"PRODID:{PRODID}",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        "BEGIN:VEVENT",
        f"UID:outing-{outing.public_id}@{uid_host}",
        f"DTSTAMP:{now.astimezone(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}",
        *_when_lines(outing),
        f"SUMMARY:{escape_text(outing.title)}",
        f"DESCRIPTION:{escape_text(chr(10).join(description_parts))}",
    ]
    if location_text:
        lines.append(f"LOCATION:{escape_text(location_text)}")
    if outing.latitude is not None and outing.longitude is not None:
        # GEO is "lat;lng" as floats (§3.8.1.6); fixed 6 decimals (~10 cm).
        lines.append(f"GEO:{Decimal(outing.latitude):.6f};{Decimal(outing.longitude):.6f}")
    lines += [
        f"URL:{url}",
        f"CLASS:{'PUBLIC' if outing.visibility == outing.PUBLIC else 'PRIVATE'}",
        f"STATUS:{STATUS_MAP.get(outing.status, 'TENTATIVE')}",
        "TRANSP:TRANSPARENT" if not outing.start_time else "TRANSP:OPAQUE",
        *_alarm_lines(outing),
        "END:VEVENT",
        "END:VCALENDAR",
    ]
    return "\r\n".join(fold_line(line) for line in lines) + "\r\n"


def ics_filename(outing):
    return f"{slugify(outing.title)[:60] or 'outing'}.ics"
