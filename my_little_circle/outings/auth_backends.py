"""Log in with a username *or* an email address.

Lookup order:
1. An exact username match (Django's default; usernames are case-sensitive)
   always wins, so every existing login keeps working, including usernames
   that happen to contain "@".
2. Otherwise, if the text contains "@", a case-insensitive email match
   (``email__iexact``) among accounts with a non-blank email. Exactly one
   account must match: if several share the address (accounts created
   before emails were unique), the login is refused rather than guessing or
   raising MultipleObjectsReturned. Those people can still use their username.

Inactive users are refused by ``user_can_authenticate`` as usual, and a
password hash runs even when no account matches, like ModelBackend, so
response time doesn't reveal whether a username or email exists. The admin
login uses the same backend (it still requires ``is_staff``).
"""

from django.contrib.auth import get_user_model
from django.contrib.auth.backends import ModelBackend


def find_login_user(login):
    """The single account ``login`` names (username, then email), or None."""
    UserModel = get_user_model()
    login = (login or "").strip()
    if not login:
        return None
    try:
        return UserModel._default_manager.get_by_natural_key(login)
    except UserModel.DoesNotExist:
        pass
    if "@" not in login:
        return None
    matches = list(
        UserModel._default_manager.filter(email__iexact=login).exclude(email="")[:2]
    )
    return matches[0] if len(matches) == 1 else None


class UsernameOrEmailBackend(ModelBackend):
    def authenticate(self, request, username=None, password=None, **kwargs):
        UserModel = get_user_model()
        if username is None:
            username = kwargs.get(UserModel.USERNAME_FIELD)
        if username is None or password is None:
            return None
        user = find_login_user(username)
        if user is None:
            # Same cost as a real check (Django's timing-attack mitigation).
            UserModel().set_password(password)
            return None
        if user.check_password(password) and self.user_can_authenticate(user):
            return user
        return None
