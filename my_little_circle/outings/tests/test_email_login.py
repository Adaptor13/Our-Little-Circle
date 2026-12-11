"""Logging in with a username or an email address (outings/auth_backends.py)."""

from unittest import mock

from django.contrib.auth import BACKEND_SESSION_KEY, SESSION_KEY, authenticate
from django.urls import reverse

from outings.auth_backends import UsernameOrEmailBackend, find_login_user
from outings.forms import CircleAuthenticationForm

from .helpers import PASSWORD, MediaTestCase, User

BACKEND = "outings.auth_backends.UsernameOrEmailBackend"


class EmailLoginTestCase(MediaTestCase):
    def setUp(self):
        self.owner.email = "Owner.Person@example.com"
        self.owner.save()

    def post_login(self, login, password=PASSWORD, **extra):
        return self.client.post(
            reverse("login"), {"username": login, "password": password, **extra}
        )

    def logged_in_as(self):
        return self.client.session.get(SESSION_KEY)


class BackendTests(EmailLoginTestCase):
    def test_username_still_works(self):
        self.assertEqual(authenticate(username="owner", password=PASSWORD), self.owner)

    def test_email_any_case_and_surrounding_spaces(self):
        for login in ("Owner.Person@example.com", "owner.person@EXAMPLE.COM", "  owner.person@example.com "):
            self.assertEqual(authenticate(username=login, password=PASSWORD), self.owner, login)

    def test_wrong_password_refused(self):
        self.assertIsNone(authenticate(username="owner.person@example.com", password="nope"))

    def test_username_stays_case_sensitive(self):
        self.assertIsNone(authenticate(username="OWNER", password=PASSWORD))

    def test_inactive_user_refused_by_email_and_username(self):
        self.owner.is_active = False
        self.owner.save()
        self.assertIsNone(authenticate(username="owner.person@example.com", password=PASSWORD))
        self.assertIsNone(authenticate(username="owner", password=PASSWORD))

    def test_duplicate_emails_are_refused_not_guessed(self):
        # Accounts from before emails were unique can share an address.
        User.objects.filter(pk=self.friend.pk).update(email="OWNER.person@example.com")
        self.assertIsNone(find_login_user("owner.person@example.com"))
        self.assertIsNone(authenticate(username="owner.person@example.com", password=PASSWORD))
        # Their usernames still work.
        self.assertEqual(authenticate(username="owner", password=PASSWORD), self.owner)
        self.assertEqual(authenticate(username="friend", password=PASSWORD), self.friend)

    def test_blank_emails_never_match(self):
        self.assertEqual(self.friend.email, "")
        for login in ("", "   ", "@", "friend@"):
            self.assertIsNone(authenticate(username=login, password=PASSWORD), repr(login))

    def test_username_that_looks_like_an_email_wins(self):
        lookalike = User.objects.create_user("owner.person@example.com", password="other-pass-123")
        self.assertEqual(
            authenticate(username="owner.person@example.com", password="other-pass-123"), lookalike
        )
        # The exact username wins, so the email owner can't log in with that
        # exact text, but can with any other capitalisation or their username.
        self.assertEqual(authenticate(username="Owner.Person@example.com", password=PASSWORD), self.owner)

    def test_missing_credentials(self):
        backend = UsernameOrEmailBackend()
        self.assertIsNone(backend.authenticate(None, username=None, password=PASSWORD))
        self.assertIsNone(backend.authenticate(None, username="owner", password=None))
        self.assertEqual(backend.authenticate(None, password=PASSWORD, **{"username": "owner"}), self.owner)

    def test_unknown_login_still_hashes_a_password(self):
        with mock.patch("django.contrib.auth.base_user.make_password") as hasher:
            UsernameOrEmailBackend().authenticate(None, username="ghost@example.com", password="x")
        hasher.assert_called_once()


class LoginViewTests(EmailLoginTestCase):
    def test_page_says_username_or_email(self):
        response = self.client.get(reverse("login"))
        self.assertContains(response, "Username or email")
        self.assertContains(response, 'maxlength="254"')
        self.assertIsInstance(response.context["form"], CircleAuthenticationForm)

    def test_email_login_redirects_home(self):
        response = self.post_login("OWNER.PERSON@example.com")
        self.assertRedirects(response, "/", fetch_redirect_response=False)
        self.assertEqual(str(self.logged_in_as()), str(self.owner.pk))
        self.assertEqual(self.client.session[BACKEND_SESSION_KEY], BACKEND)

    def test_username_login_unchanged(self):
        self.post_login("owner")
        self.assertEqual(str(self.logged_in_as()), str(self.owner.pk))

    def test_email_login_honours_safe_next(self):
        outing = self.make_outing()
        response = self.post_login("owner.person@example.com", next=outing.get_absolute_url())
        self.assertRedirects(response, outing.get_absolute_url())

    def test_email_login_ignores_external_next(self):
        response = self.post_login("owner.person@example.com", next="https://evil.example/")
        self.assertRedirects(response, "/", fetch_redirect_response=False)

    def test_session_return_after_opening_shared_link(self):
        outing = self.make_outing()
        self.client.get(outing.get_absolute_url())  # Anonymous: remembered.
        response = self.post_login("owner.person@example.com")
        self.assertRedirects(response, outing.get_absolute_url())

    def test_failed_login_shows_generic_error(self):
        for login in ("owner.person@example.com", "nobody@example.com", "nobody"):
            response = self.post_login(login, password="wrong-pass")
            self.assertEqual(response.status_code, 200)
            self.assertContains(response, "username or email and password didn’t match")
            self.assertIsNone(self.logged_in_as())

    def test_long_email_accepted_by_the_form(self):
        long_email = ("a" * 160) + "@example.com"
        self.friend.email = long_email
        self.friend.save()
        self.post_login(long_email.upper())
        self.assertEqual(str(self.logged_in_as()), str(self.friend.pk))

    def test_duplicate_email_gets_the_same_generic_error(self):
        User.objects.filter(pk=self.friend.pk).update(email="owner.person@example.com")
        response = self.post_login("owner.person@example.com")
        self.assertContains(response, "didn’t match")
        self.assertIsNone(self.logged_in_as())


class CompatibilityTests(EmailLoginTestCase):
    def test_existing_model_backend_sessions_stay_valid(self):
        self.client.force_login(self.owner, backend="django.contrib.auth.backends.ModelBackend")
        self.assertEqual(self.client.get(reverse("friend_list")).status_code, 200)

    def test_registration_logs_in_with_our_backend(self):
        self.client.post(
            reverse("register"),
            {"username": "newbie", "email": "New@Example.com", "password1": "a-Strong-pass-42",
             "password2": "a-Strong-pass-42"},
        )
        self.assertEqual(self.client.session[BACKEND_SESSION_KEY], BACKEND)
        self.client.logout()
        self.post_login("new@example.com", password="a-Strong-pass-42")
        self.assertEqual(
            str(self.logged_in_as()), str(User.objects.get(username="newbie").pk)
        )

    def test_admin_login_by_email_for_staff_only(self):
        self.owner.is_staff = True
        self.owner.save()
        admin_login = reverse("admin:login")
        response = self.client.post(
            admin_login,
            {"username": "owner.person@example.com", "password": PASSWORD, "next": "/admin/"},
        )
        self.assertRedirects(response, "/admin/")
        self.client.logout()
        self.friend.email = "friend@example.com"
        self.friend.save()
        response = self.client.post(
            admin_login, {"username": "friend@example.com", "password": PASSWORD, "next": "/admin/"}
        )
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(self.logged_in_as())

    def test_password_reset_then_email_login(self):
        self.owner.set_password("brand-New-pass-77")
        self.owner.save()
        self.post_login("owner.person@example.com", password="brand-New-pass-77")
        self.assertEqual(str(self.logged_in_as()), str(self.owner.pk))

    def test_registration_still_blocks_duplicate_emails(self):
        response = self.client.post(
            reverse("register"),
            {"username": "copycat", "email": "OWNER.PERSON@example.com",
             "password1": "a-Strong-pass-42", "password2": "a-Strong-pass-42"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(User.objects.filter(username="copycat").exists())
