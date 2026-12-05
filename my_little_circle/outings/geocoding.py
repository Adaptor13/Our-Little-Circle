"""Optional geocoding: turn a typed place name into coordinates.

Off by default (``GEOCODING_ENABLED``). When enabled, ``Outing.sync_location_data``
calls :func:`geocode` **once at save time** for plain-text places that carry no
coordinates of their own, so they can appear on the /map/ page. Like the
short-link resolver, it is never called from views or templates.

The default service is OpenStreetMap's Nominatim (``GEOCODING_URL``). Its usage
policy asks for at most one request per second and an identifying User-Agent
(``GEOCODING_USER_AGENT``); saving an outing is a rare, human-paced event and
the backfill command sleeps between lookups.

Safety:
- https only; the URL comes from settings, never from user input;
- one request, a hard timeout, and a capped response size;
- the result is range-checked and rounded to 6 decimals;
- every failure is logged and returns ``None`` (saving never fails because of it).
"""

import json
import logging
import urllib.error
import urllib.request
from decimal import Decimal, InvalidOperation
from urllib.parse import urlencode, urlsplit

from django.conf import settings

logger = logging.getLogger(__name__)

DEFAULT_GEOCODING_URL = "https://nominatim.openstreetmap.org/search"
DEFAULT_USER_AGENT = "OurLittleCircle-Geocoder/1.0"
MAX_RESPONSE_BYTES = 256 * 1024
MAX_QUERY_LENGTH = 300
SIX_PLACES = Decimal("0.000001")


class GeocodingError(Exception):
    pass


def geocoding_enabled():
    return bool(getattr(settings, "GEOCODING_ENABLED", False))


def _fetch_json(url, timeout, user_agent):
    """GET ``url`` and return the decoded JSON body (size-capped)."""
    request = urllib.request.Request(
        url,
        method="GET",
        headers={"User-Agent": user_agent, "Accept": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = response.read(MAX_RESPONSE_BYTES + 1)
    except urllib.error.HTTPError as exc:
        exc.close()
        raise GeocodingError(f"HTTP {exc.code}") from None
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise GeocodingError(str(exc)) from None
    if len(body) > MAX_RESPONSE_BYTES:
        raise GeocodingError("response too large")
    try:
        return json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise GeocodingError(f"invalid JSON: {exc}") from None


def _coordinate(value, limit):
    try:
        number = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return None
    if not number.is_finite() or abs(number) > limit:
        return None
    return number.quantize(SIX_PLACES)


def geocode(query, *, fetch=None, timeout=None):
    """Return ``(latitude, longitude)`` as Decimals for ``query``, or ``None``.

    Returns ``None`` without any network I/O when geocoding is disabled, the
    query is blank, or the configured URL isn't https.
    """
    query = " ".join((query or "").split())[:MAX_QUERY_LENGTH]
    if not query or not geocoding_enabled():
        return None

    base_url = getattr(settings, "GEOCODING_URL", "") or DEFAULT_GEOCODING_URL
    if urlsplit(base_url).scheme != "https":
        logger.warning("GEOCODING_URL must be https; geocoding skipped.")
        return None

    timeout = timeout or getattr(settings, "GEOCODING_TIMEOUT_SECONDS", 3.0)
    user_agent = getattr(settings, "GEOCODING_USER_AGENT", "") or DEFAULT_USER_AGENT
    url = f"{base_url}?{urlencode({'q': query, 'format': 'jsonv2', 'limit': 1})}"
    fetch = fetch or _fetch_json

    try:
        results = fetch(url, timeout, user_agent)
    except GeocodingError as exc:
        logger.info("Geocoding failed for %r: %s", query, exc)
        return None

    if not isinstance(results, list) or not results or not isinstance(results[0], dict):
        return None
    lat = _coordinate(results[0].get("lat"), 90)
    lng = _coordinate(results[0].get("lon"), 180)
    if lat is None or lng is None:
        return None
    return lat, lng
