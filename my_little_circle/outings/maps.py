"""Meeting-location parsing and Google Maps URL building.

``Outing.location`` is one free-text field. People paste whatever they have:
a place name or address, a full Google Maps link, a short share link, an
Apple Maps / OpenStreetMap link, raw "lat, lng" coordinates or a ``geo:`` URI.
``parse_location`` turns that into a ``MapLocation`` that knows how to
embed, open and navigate to the place.

Parsing never touches the network. The one exception in this module is
``resolve_short_link``, called once when an outing is saved: it follows the
redirect of a maps.app.goo.gl / goo.gl/maps link (allow-listed hosts, https
only, strict timeouts, no response bodies read) so short links can be
previewed too. The result is stored on the outing, never fetched per view.
"""

import logging
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, replace
from urllib.parse import parse_qs, unquote_plus, urlencode, urljoin, urlsplit

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import URLValidator
from django.utils.translation import gettext as _

MAX_LOCATION_LENGTH = 500

GOOGLE_HOST_RE = re.compile(r"^(?:www\.|maps\.)?google(?:\.[a-z]{2,3}){1,2}$")
COORDS_RE = re.compile(
    r"^\s*(?P<lat>[-+]?\d{1,2}(?:\.\d+)?)\s*,\s*(?P<lng>[-+]?\d{1,3}(?:\.\d+)?)\s*$"
)
PIN_RE = re.compile(r"!3d(?P<lat>-?\d+(?:\.\d+)?)!4d(?P<lng>-?\d+(?:\.\d+)?)")
VIEWPORT_RE = re.compile(r"@(?P<lat>-?\d+(?:\.\d+)?),(?P<lng>-?\d+(?:\.\d+)?)")
SCHEME_RE = re.compile(r"^(?P<scheme>[a-zA-Z][a-zA-Z0-9+.\-]*):(?!\s)")
SCHEMELESS_LINK_RE = re.compile(
    r"^(?:www\.|maps\.google\.|google\.[a-z.]+/maps|maps\.app\.goo\.gl/|goo\.gl/maps)",
    re.IGNORECASE,
)

GOOGLE_SEARCH_URL = "https://www.google.com/maps/search/"
GOOGLE_DIRECTIONS_URL = "https://www.google.com/maps/dir/"
GOOGLE_EMBED_URL = "https://www.google.com/maps"
GOOGLE_EMBED_API_URL = "https://www.google.com/maps/embed/v1/place"
APPLE_MAPS_URL = "https://maps.apple.com/"

_url_validator = URLValidator(schemes=["http", "https"])


# --- small helpers -----------------------------------------------------------


def _coords(lat, lng):
    """Return a normalised "lat,lng" string, or None if out of range."""
    try:
        lat_f, lng_f = float(lat), float(lng)
    except (TypeError, ValueError):
        return None
    if -90 <= lat_f <= 90 and -180 <= lng_f <= 180:
        return f"{_trim(lat_f)},{_trim(lng_f)}"
    return None


def _trim(number):
    """6 decimal places (~10 cm) without trailing zeros: 48.8584, 2.2945."""
    text = f"{number:.6f}".rstrip("0").rstrip(".")
    return "0" if text in ("-0", "") else text


def pretty_coordinates(coords):
    """"48.8584,2.2945" -> "48.8584, 2.2945" for display."""
    return coords.replace(",", ", ")


def parse_coordinates(text):
    match = COORDS_RE.match(text or "")
    return _coords(match["lat"], match["lng"]) if match else None


def _first_param(params, *names):
    for name in names:
        values = params.get(name)
        if values and values[0].strip():
            return values[0].strip()
    return ""


def is_google_maps_host(host, path):
    host = host.lower()
    if host.startswith("maps.google."):
        return True
    return bool(GOOGLE_HOST_RE.match(host)) and path.startswith("/maps")


def is_short_link(host, path):
    host = host.lower()
    return host == "maps.app.goo.gl" or (host == "goo.gl" and path.startswith("/maps"))


# --- the result object -------------------------------------------------------


@dataclass(frozen=True)
class MapLocation:
    """A parsed meeting location.

    kind:
        "place"        free-text address or place name
        "coordinates"  "lat, lng" text or a geo: URI
        "google_maps"  a full Google Maps URL
        "short_link"   maps.app.goo.gl / goo.gl/maps (cannot be previewed)
        "link"         any other http(s) URL (Apple Maps, OSM, venue site…)
    query:  what to give Google ("Eiffel Tower" or "48.858,2.294"), "" if unknown
    label:  human-readable text to show
    link:   the http(s) URL the user pasted, "" for plain text
    coordinates: best-known "lat,lng" for the place ("" if none). Comes from
        the query when that is numeric, else from a link's viewport/ll params
        (approximate). This is what gets stored on Outing.latitude/longitude.
    short_link: the original maps.app.goo.gl link when this location was
        built from its resolved target, else "".
    """

    raw: str
    kind: str
    label: str
    query: str = ""
    link: str = ""
    coordinates: str = ""
    short_link: str = ""

    @property
    def is_link(self):
        return bool(self.link)

    @property
    def has_coordinates(self):
        return bool(self.coordinates)

    @property
    def latitude(self):
        return float(self.coordinates.split(",")[0]) if self.coordinates else None

    @property
    def longitude(self):
        return float(self.coordinates.split(",")[1]) if self.coordinates else None

    @property
    def can_embed(self):
        return bool(self.query)

    @property
    def embed_url(self):
        """URL for an <iframe> map preview, or "" if there is nothing to show.

        Uses the official Maps Embed API when GOOGLE_MAPS_EMBED_API_KEY is set,
        otherwise the key-less ``output=embed`` endpoint.
        """
        if not self.query:
            return ""
        api_key = getattr(settings, "GOOGLE_MAPS_EMBED_API_KEY", "")
        if api_key:
            return f"{GOOGLE_EMBED_API_URL}?{urlencode({'key': api_key, 'q': self.query})}"
        return f"{GOOGLE_EMBED_URL}?{urlencode({'q': self.query, 'z': 15, 'output': 'embed'})}"

    @property
    def open_url(self):
        """Open the place in Google Maps (keeps a pasted Google link as-is)."""
        if self.kind in ("google_maps", "short_link"):
            return self.link
        if self.query:
            return f"{GOOGLE_SEARCH_URL}?{urlencode({'api': 1, 'query': self.query})}"
        return ""  # e.g. a venue website: shown via external_link instead

    @property
    def directions_url(self):
        """Turn-by-turn directions from the device's current (GPS) position.

        Google's Maps URLs API opens the native app on phones and uses the
        current location as the origin when none is given.
        """
        if self.query:
            return f"{GOOGLE_DIRECTIONS_URL}?{urlencode({'api': 1, 'destination': self.query})}"
        if self.kind in ("google_maps", "short_link"):
            # Can't read the place out of the link; the Maps app offers
            # directions once it opens the shared place.
            return self.link
        return ""

    @property
    def apple_maps_url(self):
        if not self.query:
            return ""
        return f"{APPLE_MAPS_URL}?{urlencode({'daddr': self.query})}"

    @property
    def external_link(self):
        """The pasted link when it isn't a Google one (venue site, OSM…)."""
        return self.link if self.kind == "link" else ""


# --- parsing -----------------------------------------------------------------


def _parse_google_url(url, parts):
    """Best-effort extraction of (label, query) from a full Google Maps URL."""
    params = parse_qs(parts.query)
    segments = [unquote_plus(s) for s in parts.path.split("/") if s]
    # segments look like ["maps", "place", "Eiffel Tower", "@48.8,2.29,17z", "data=..."]

    place_name = ""
    if len(segments) >= 3 and segments[1] in ("place", "search"):
        place_name = segments[2]
    elif len(segments) >= 3 and segments[1] == "dir":
        stops = [
            s for s in segments[2:]
            if not s.startswith(("@", "data=", "am="))
        ]
        place_name = stops[-1] if stops else ""

    param_query = _first_param(
        params, "q", "query", "destination", "daddr", "ll", "center"
    )

    pin = PIN_RE.search(url)
    viewport = VIEWPORT_RE.search(parts.path)

    # Most precise first: the dropped-pin coordinates of a place page, then a
    # place name, then explicit query parameters, then the viewport centre.
    query = ""
    if pin:
        query = _coords(pin["lat"], pin["lng"]) or ""
    if not query and place_name and not place_name.startswith("@"):
        query = parse_coordinates(place_name) or place_name
    if not query and param_query:
        query = parse_coordinates(param_query) or param_query
    if not query and viewport:
        query = _coords(viewport["lat"], viewport["lng"]) or ""

    label = place_name or param_query or query or _("Google Maps link")
    if parse_coordinates(label):
        label = pretty_coordinates(parse_coordinates(label))
    return label, query


def _parse_other_map_url(parts):
    """Pull a query out of Apple Maps / OpenStreetMap links, else ""."""
    host = parts.netloc.lower()
    params = parse_qs(parts.query)

    if host.endswith("maps.apple.com"):
        value = _first_param(params, "q", "daddr", "address", "ll")
        if value:
            return parse_coordinates(value) or value
        return parse_coordinates(_first_param(params, "ll")) or ""

    if host.endswith("openstreetmap.org"):
        coords = _coords(_first_param(params, "mlat"), _first_param(params, "mlon"))
        if coords:
            return coords
        # https://www.openstreetmap.org/#map=17/48.8584/2.2945
        match = re.search(r"map=\d+/(-?[\d.]+)/(-?[\d.]+)", parts.fragment)
        if match:
            return _coords(match[1], match[2]) or ""
    return ""


def _parse_geo_uri(value):
    """geo:48.8584,2.2945  /  geo:0,0?q=Eiffel+Tower"""
    body = value.split(":", 1)[1]
    coords_part, _sep, query_part = body.partition("?")
    coords_part = coords_part.split(";", 1)[0]
    q = _first_param(parse_qs(query_part), "q")
    coords = parse_coordinates(coords_part)
    if q:
        # geo:0,0?q=… is the Android convention for "search for this".
        return parse_coordinates(q) or q
    if coords and coords != "0,0":
        return coords
    return ""


def _approximate_coordinates(loc):
    """Coordinates for a location whose query is a name, read from the link
    (Google ``@lat,lng`` viewport or ``ll``/``center``; Apple ``ll``)."""
    if not loc.link:
        return ""
    parts = urlsplit(loc.link)
    params = parse_qs(parts.query)
    if loc.kind == "google_maps":
        viewport = VIEWPORT_RE.search(parts.path)
        if viewport:
            return _coords(viewport["lat"], viewport["lng"]) or ""
        return parse_coordinates(_first_param(params, "ll", "center")) or ""
    if loc.kind == "link" and parts.netloc.lower().endswith("maps.apple.com"):
        return parse_coordinates(_first_param(params, "ll", "sll")) or ""
    return ""


def parse_location(value, resolved_url=""):
    """Turn the stored location text into a MapLocation (or None if blank).

    ``resolved_url`` is the full Google Maps URL a short link redirected to
    (stored on the outing at save time). When given for a short link, the
    location is parsed from it so short links get previews and coordinates.
    """
    loc = _parse_location(value)
    if loc and loc.kind == "short_link" and resolved_url:
        target = _parse_location(resolved_url)
        if target and target.kind == "google_maps":
            loc = replace(target, raw=loc.raw, short_link=loc.link)
    if loc is None:
        return None
    coordinates = parse_coordinates(loc.query) or _approximate_coordinates(loc)
    return replace(loc, coordinates=coordinates or "")


def _parse_location(value):
    raw = (value or "").strip()
    if not raw:
        return None

    scheme_match = SCHEME_RE.match(raw)
    scheme = scheme_match["scheme"].lower() if scheme_match else ""

    if scheme == "geo":
        query = _parse_geo_uri(raw)
        if query and parse_coordinates(query):
            return MapLocation(
                raw=raw, kind="coordinates",
                label=pretty_coordinates(query), query=query,
            )
        if query:  # geo:0,0?q=Ferry+Building
            return MapLocation(raw=raw, kind="place", label=query, query=query)
        return MapLocation(raw=raw, kind="place", label=raw)

    if scheme in ("http", "https"):
        parts = urlsplit(raw)
        host = parts.netloc.lower().split("@")[-1].split(":")[0]
        if is_short_link(host, parts.path):
            return MapLocation(
                raw=raw, kind="short_link", label=_("Google Maps link"), link=raw
            )
        if is_google_maps_host(host, parts.path):
            label, query = _parse_google_url(raw, parts)
            return MapLocation(
                raw=raw, kind="google_maps", label=label, query=query, link=raw
            )
        query = _parse_other_map_url(parts)
        label = query or host
        if parse_coordinates(label):
            label = pretty_coordinates(label)
        return MapLocation(raw=raw, kind="link", label=label, query=query, link=raw)

    # Anything else (including unsafe schemes slipped in via the admin or the
    # shell) is treated as plain text and never used as a link target.
    coords = parse_coordinates(raw)
    if coords:
        return MapLocation(
            raw=raw, kind="coordinates", label=pretty_coordinates(coords), query=coords
        )
    return MapLocation(raw=raw, kind="place", label=raw, query=raw)


# --- validation and normalisation -------------------------------------------


def normalize_location(value):
    """Tidy user input before validation: trim, collapse whitespace and
    add https:// to scheme-less links such as ``www.google.com/maps/...``."""
    value = " ".join((value or "").split())
    if value and SCHEMELESS_LINK_RE.match(value):
        value = f"https://{value}"
    return value


def validate_location(value):
    """Model-level validator: shared by OutingForm and the admin."""
    value = (value or "").strip()
    if not value:
        return

    if len(value) > MAX_LOCATION_LENGTH:
        raise ValidationError(
            _("Keep the location under %(max)s characters.") % {"max": MAX_LOCATION_LENGTH},
            code="max_length",
        )
    if any(ord(ch) < 32 for ch in value):
        raise ValidationError(_("The location can't contain line breaks."), code="invalid")

    scheme_match = SCHEME_RE.match(value)
    if scheme_match:
        scheme = scheme_match["scheme"].lower()
        if scheme in ("http", "https"):
            if " " in value:
                raise ValidationError(
                    _("Links can't contain spaces. Paste the link on its own."),
                    code="invalid_link",
                )
            try:
                _url_validator(value)
            except ValidationError:
                raise ValidationError(
                    _("That doesn't look like a valid link."), code="invalid_link"
                )
            return
        if scheme == "geo":
            if not _parse_geo_uri(value):
                raise ValidationError(
                    _("That geo: link has no usable coordinates."), code="invalid_geo"
                )
            return
        raise ValidationError(
            _("Only web links (http/https) or geo: coordinates are allowed. "
              "To enter a place, type its name or address instead."),
            code="invalid_scheme",
        )

    if not re.search(r"\w", value):
        raise ValidationError(
            _("Enter a place name, address, coordinates or a map link."),
            code="invalid",
        )


# --- short-link resolution (the only network I/O, run once at save time) ----

logger = logging.getLogger(__name__)

SHORT_LINK_HOSTS = frozenset({"maps.app.goo.gl", "goo.gl"})
MAX_REDIRECTS = 3
MAX_RESOLVED_URL_LENGTH = 2048
USER_AGENT = "OurLittleCircle-LinkResolver/1.0"


class ShortLinkError(Exception):
    """A short link could not be fetched (network error, timeout, non-3xx)."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Make urllib surface 3xx responses instead of following them, so every
    hop can be checked against the allow-list before it is requested."""

    def redirect_request(self, *args, **kwargs):
        return None


_opener = urllib.request.build_opener(_NoRedirect)


def _fetch_redirect(url, timeout):
    """GET ``url`` without following redirects and return its Location header
    ("" for a non-redirect). The response body is never read."""
    request = urllib.request.Request(
        url, method="GET", headers={"User-Agent": USER_AGENT, "Accept": "text/html"}
    )
    try:
        with _opener.open(request, timeout=timeout):
            return ""  # 2xx: not a redirect
    except urllib.error.HTTPError as exc:
        try:
            if 300 <= exc.code < 400:
                return exc.headers.get("Location", "")
            raise ShortLinkError(f"HTTP {exc.code}") from None
        finally:
            exc.close()
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise ShortLinkError(str(exc)) from None


def _https_parts(url):
    """urlsplit() for a plain https URL (no credentials or port), else None."""
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return None
    if parts.scheme != "https" or port is not None or parts.username or parts.password:
        return None
    return parts


def is_allowed_short_link(url):
    """True only for https://maps.app.goo.gl/… and https://goo.gl/maps/…"""
    parts = _https_parts(url)
    return bool(parts) and is_short_link(parts.hostname or "", parts.path)


def _as_google_maps_url(url):
    """Return ``url`` if it is an https Google Maps URL, unwrapping a Google
    consent-page redirect if needed; else ""."""
    parts = _https_parts(url)
    if not parts:
        return ""
    host = (parts.hostname or "").lower()
    if is_google_maps_host(host, parts.path):
        return url
    if host == "consent.google.com":
        target = _first_param(parse_qs(parts.query), "continue")
        target_parts = _https_parts(target)
        if target_parts and is_google_maps_host(
            (target_parts.hostname or "").lower(), target_parts.path
        ):
            return target
    return ""


def resolve_short_link(url, *, timeout=None, max_redirects=MAX_REDIRECTS, fetch=None):
    """Return the full Google Maps URL a short link points to, or "".

    Safety rules:
    * only ``https`` URLs on the allow-listed short-link hosts are requested
      (every hop is re-checked, so a redirect can't steer us elsewhere);
    * as soon as a redirect points at a Google Maps URL it is returned
      without being fetched;
    * each request has ``timeout`` seconds (SHORT_LINK_TIMEOUT_SECONDS) and
      the whole resolution has a budget of twice that;
    * response bodies are never read and failures are logged, not raised.
    """
    if timeout is None:
        timeout = getattr(settings, "SHORT_LINK_TIMEOUT_SECONDS", 3.0)
    fetch = fetch or _fetch_redirect
    deadline = time.monotonic() + 2 * timeout
    current = url

    for _hop in range(max_redirects):
        if not is_allowed_short_link(current):
            logger.info("Refusing to fetch non-allow-listed URL %r", current)
            return ""
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            logger.warning("Short-link resolution ran out of time for %r", url)
            return ""
        try:
            location = fetch(current, min(timeout, remaining))
        except ShortLinkError as exc:
            logger.warning("Could not resolve short link %r: %s", url, exc)
            return ""
        if not location:
            return ""
        location = urljoin(current, location.strip())
        if len(location) > MAX_RESOLVED_URL_LENGTH:
            return ""
        maps_url = _as_google_maps_url(location)
        if maps_url:
            return maps_url
        current = location  # maybe goo.gl -> maps.app.goo.gl; re-checked above

    logger.warning("Too many redirects resolving %r", url)
    return ""
