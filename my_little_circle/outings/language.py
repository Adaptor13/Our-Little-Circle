"""Remembering a member's language beyond the browser cookie.

Which language a page uses is still Django's decision (LocaleMiddleware: the
language cookie, then Accept-Language, then LANGUAGE_CODE). This module adds
``Profile.language``, so the choice follows the account:

- the header switcher saves it when you're signed in (``switch_language``);
- logging in on a device that has no language cookie yet applies it, and a
  cookie chosen before logging in is saved if the profile has none;
- emails and reminders, which have no browser, are written in it.
"""

from django.conf import settings
from django.utils.translation import check_for_language, get_language, gettext_noop, ngettext_lazy, override
from django.views.decorators.http import require_POST
from django.views.i18n import set_language

from .models import Profile

SUPPORTED = {code for code, _ in settings.LANGUAGES}


def supported(code):
    """``code`` if the site offers it, else ""."""
    return code if code in SUPPORTED and check_for_language(code) else ""


def save_language(user, code):
    Profile.objects.filter(user=user).exclude(language=code).update(language=code)


def set_language_cookie(response, code):
    """The same cookie set_language writes, from the same settings."""
    response.set_cookie(
        settings.LANGUAGE_COOKIE_NAME,
        code,
        max_age=settings.LANGUAGE_COOKIE_AGE,
        path=settings.LANGUAGE_COOKIE_PATH,
        domain=settings.LANGUAGE_COOKIE_DOMAIN,
        secure=settings.LANGUAGE_COOKIE_SECURE,
        httponly=settings.LANGUAGE_COOKIE_HTTPONLY,
        samesite=settings.LANGUAGE_COOKIE_SAMESITE,
    )


@require_POST
def switch_language(request):
    """Django's set_language (cookie + safe redirect), plus the profile."""
    response = set_language(request)
    code = supported(request.POST.get("language", ""))
    if code and request.user.is_authenticated:
        save_language(request.user, code)
    return response


def sync_language_at_login(request, response):
    """Match this browser and the account once someone has logged in.

    A cookie always wins here (it's a choice made on this device); it fills an
    empty profile but never overwrites one, so logging in on a friend's phone
    doesn't change your emails. Without a cookie, the profile sets it.
    """
    cookie = supported(request.COOKIES.get(settings.LANGUAGE_COOKIE_NAME, ""))
    saved = supported(
        Profile.objects.filter(user=request.user).values_list("language", flat=True).first() or ""
    )
    if cookie and not saved:
        save_language(request.user, cookie)
    elif saved and not cookie:
        set_language_cookie(response, saved)
    return response


def remember_signup_language(user):
    """New accounts start with the language they signed up in."""
    code = supported(get_language() or "")
    if code:
        save_language(user, code)


def in_language(code):
    """Context manager: write text for someone else, in *their* language.
    Unknown or blank means the site default, not the current reader's."""
    return override(supported(code or "") or settings.LANGUAGE_CODE)


#: Messages Django's own Malay catalog lacks or gets wrong ("Mar"). Ours win over Django's, so
#: listing them here is enough for update_translations to pick them up.
DJANGO_GAPS = (
    ngettext_lazy(
        "This password is too short. It must contain at least %d character.",
        "This password is too short. It must contain at least %d characters.",
        8,
    ),
    gettext_noop("mar"),  # March, abbreviated
)
