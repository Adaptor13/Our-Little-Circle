"""Tiny, dependency-free environment configuration helpers.

settings.py calls ``load_env_file(BASE_DIR / ".env")`` and then reads every
sensitive or deployment-specific value through the helpers below, so nothing
secret has to live in a tracked file. Real environment variables always win
over values in ``.env``.

Supported .env syntax (a subset of what python-dotenv accepts):

    # comment
    KEY=value
    export KEY=value
    KEY="value with spaces"   # quotes are stripped; \\n in double quotes = newline
    KEY='literal $value'
    KEY=value # trailing comment (only when preceded by whitespace, unquoted)
"""

import os
import re
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

TRUE_VALUES = {"1", "true", "yes", "on"}
FALSE_VALUES = {"0", "false", "no", "off", ""}

# Used only when DEBUG is on and no SECRET_KEY is configured. It is
# deliberately not secret (it is in source control) and is refused when
# DEBUG is off.
DEV_SECRET_KEY = "django-insecure-local-development-only-do-not-use-in-production"

_LINE_RE = re.compile(r"^\s*(?:export\s+)?(?P<key>[A-Za-z_][A-Za-z0-9_]*)\s*=\s*(?P<value>.*)$")


def parse_env_text(text):
    """Parse .env file contents into a dict (later keys override earlier)."""
    values = {}
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        match = _LINE_RE.match(line)
        if not match:
            continue
        key, value = match["key"], match["value"].strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            quote, value = value[0], value[1:-1]
            if quote == '"':
                value = value.replace("\\n", "\n").replace('\\"', '"')
        else:
            value = re.split(r"\s+#", value, maxsplit=1)[0].strip()
        values[key] = value
    return values


def load_env_file(path, environ=None):
    """Load ``path`` into ``environ`` (default ``os.environ``) without
    overriding variables that are already set. Returns the parsed dict.
    A missing file is fine: every setting has a safe default."""
    environ = os.environ if environ is None else environ
    path = Path(path)
    if not path.is_file():
        return {}
    values = parse_env_text(path.read_text(encoding="utf-8-sig"))
    for key, value in values.items():
        environ.setdefault(key, value)
    return values


def env_str(name, default="", environ=None):
    environ = os.environ if environ is None else environ
    return environ.get(name, default)


def env_bool(name, default=False, environ=None, blank_is_default=False):
    """True/false from the environment. A blank value means False, unless
    ``blank_is_default``: use that for settings that default to *on* (TLS,
    secure cookies), so an empty ``NAME=`` line can't silently weaken them."""
    environ = os.environ if environ is None else environ
    raw = environ.get(name)
    if raw is None or (blank_is_default and not raw.strip()):
        return default
    value = raw.strip().lower()
    if value in TRUE_VALUES:
        return True
    if value in FALSE_VALUES:
        return False
    raise ImproperlyConfigured(f"{name} must be true/false, got {raw!r}.")


def env_float(name, default, environ=None):
    environ = os.environ if environ is None else environ
    raw = environ.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        return float(raw)
    except ValueError:
        raise ImproperlyConfigured(f"{name} must be a number, got {raw!r}.")


def env_int(name, default, minimum=0, environ=None):
    environ = os.environ if environ is None else environ
    raw = environ.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = int(raw)
    except ValueError:
        value = None
    if value is None or value < minimum:
        raise ImproperlyConfigured(f"{name} must be a whole number of at least {minimum}, got {raw!r}.")
    return value


def env_list(name, default=(), environ=None):
    """Comma-separated list; blank items are dropped."""
    environ = os.environ if environ is None else environ
    raw = environ.get(name)
    if raw is None:
        return list(default)
    return [item.strip() for item in raw.split(",") if item.strip()]


def get_secret_key(debug, environ=None):
    """Return DJANGO_SECRET_KEY, falling back to a dev-only key when DEBUG.

    With DEBUG off, a missing, short or "django-insecure-" key is refused so a
    misconfigured deployment fails loudly instead of running with a known key.
    """
    environ = os.environ if environ is None else environ
    key = environ.get("DJANGO_SECRET_KEY", "").strip()
    if debug:
        return key or DEV_SECRET_KEY
    if not key:
        raise ImproperlyConfigured(
            "DJANGO_SECRET_KEY is not set. Copy .env.example to .env and set it, "
            "or set DJANGO_DEBUG=True for local development."
        )
    if key.startswith("django-insecure-") or len(key) < 50:
        raise ImproperlyConfigured(
            "DJANGO_SECRET_KEY looks like a placeholder or development key. "
            "Generate one with: python -c \"from django.core.management.utils "
            "import get_random_secret_key; print(get_random_secret_key())\""
        )
    return key
