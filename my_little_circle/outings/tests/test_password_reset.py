"""Email on accounts, and the "Forgot your password?" flow: request a link by
email, the token email, choosing a new password, and the end pages."""

import io
import re

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core import mail
from django.test import override_settings
from django.urls import reverse

from outings.forms import EMAIL_IN_USE, ProfileForm, RegistrationForm

from .helpers import PASSWORD, MediaTestCase

User = get_user_model()
NEW_PASSWORD = "fresh-Trail-2027"
CONSOLE = {"default": {"BACKEND": "outings.mail.ReadableConsoleEmailBackend"}}


def reset_link(message):
    match = re.search(r"https?://[^/\s]+(/accounts/reset/[^\s]+/)", message.body)
    assert match, message.body
    return match.group(1)


class RegistrationEmailTests(MediaTestCase):
    def data(self, **overrides):
        return {"username": "newbie", "email": "Newbie@Example.COM",
                "password1": NEW_PASSWORD, "password2": NEW_PASSWORD, **overrides}

    def test_email_is_required_and_saved_with_normalised_domain(self):
        form = RegistrationForm(self.data(email=""))
        self.assertFalse(form.is_valid())
        self.assertIn("email", form.errors)

        response = self.client.post(reverse("register"), self.data())
        self.assertRedirects(response, reverse("outing_list"))
        self.assertEqual(User.objects.get(username="newbie").email, "Newbie@example.com")

    def test_invalid_email_is_rejected(self):
        response = self.client.post(reverse("register"), self.data(email="not-an-email"))
        self.assertEqual(response.status_code, 200)
        self.assertFalse(User.objects.filter(username="newbie").exists())
        self.assertContains(response, "Enter a valid email address.")

    def test_email_already_used_by_another_account_ignoring_case(self):
        self.friend.email = "taken@example.com"
        self.friend.save()
        response = self.client.post(reverse("register"), self.data(email="TAKEN@example.com"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Another account already uses that email address.")
        self.assertFalse(User.objects.filter(username="newbie").exists())

    def test_register_page_has_email_field(self):
        response = self.client.get(reverse("register"))
        self.assertContains(response, 'type="email" name="email"')
        self.assertContains(response, 'autocomplete="email"')
        self.assertContains(response, "Used to reset your password if you forget it.")


class ProfileEmailTests(MediaTestCase):
    def form(self, user, **data):
        return ProfileForm({"display_name": "", "home_area": "", "bio": "", **data}, instance=user.profile)

    def test_existing_account_can_add_change_or_keep_blank_email(self):
        self.assertEqual(self.owner.email, "")
        form = self.form(self.owner)
        self.assertTrue(form.is_valid(), form.errors)  # Blank stays allowed for old accounts
        form = self.form(self.owner, email="owner@Example.com")
        self.assertTrue(form.is_valid(), form.errors)
        form.save()
        self.owner.refresh_from_db()
        self.assertEqual(self.owner.email, "owner@example.com")

    def test_profile_email_must_be_unique_but_own_address_is_fine(self):
        self.friend.email = "friend@example.com"
        self.friend.save()
        form = self.form(self.owner, email="FRIEND@example.com")
        self.assertFalse(form.is_valid())
        self.assertEqual(form.errors["email"], [EMAIL_IN_USE])
        self.assertTrue(self.form(self.friend, email="Friend@example.com").is_valid())

    def test_email_field_sits_above_notification_switch_and_mentions_resets(self):
        form = ProfileForm(instance=self.owner.profile)
        names = list(form.fields)
        self.assertLess(names.index("email"), names.index("email_notifications"))
        self.assertIn("reset your password", form.fields["email"].help_text)


class MissingEmailNudgeTests(MediaTestCase):
    def test_members_without_email_are_asked_to_add_one(self):
        self.login(self.owner)
        response = self.client.get(reverse("outing_list"))
        self.assertTrue(response.context["needs_email"])
        self.assertContains(response, 'data-testid="add-email-nudge"')
        self.assertContains(response, reverse("profile_edit"))

    def test_no_nudge_once_email_is_set_or_when_signed_out(self):
        self.owner.email = "owner@example.com"
        self.owner.save()
        self.login(self.owner)
        self.assertNotContains(self.client.get(reverse("outing_list")), 'data-testid="add-email-nudge"')
        self.client.logout()
        self.assertNotContains(self.client.get(reverse("outing_list")), 'data-testid="add-email-nudge"')


class PasswordResetFlowTests(MediaTestCase):
    def setUp(self):
        self.friend.email = "friend@example.com"
        self.friend.save()

    def request_reset(self, email):
        return self.client.post(reverse("password_reset"), {"email": email})

    def test_login_page_links_to_reset(self):
        response = self.client.get(reverse("login"))
        self.assertContains(response, 'data-testid="forgot-password"')
        self.assertContains(response, reverse("password_reset"))

    def test_reset_pages_use_the_site_templates(self):
        response = self.client.get(reverse("password_reset"))
        self.assertTemplateUsed(response, "registration/password_reset_form.html")
        self.assertTemplateUsed(response, "outings/base.html")
        self.assertContains(response, "Forgot your password?")
        self.assertContains(response, 'class="form-control')
        self.assertNotContains(response, "Django administration")

    def test_full_flow_email_link_new_password_and_login(self):
        response = self.request_reset("FRIEND@example.com")  # Case doesn't matter
        self.assertRedirects(response, reverse("password_reset_done"))
        self.assertEqual(len(mail.outbox), 1)
        message = mail.outbox[0]
        self.assertEqual(message.to, ["friend@example.com"])
        self.assertEqual(message.subject, "Reset your Our Little Circle password")
        self.assertIn("Your username is: friend", message.body)
        self.assertIn("expires after 24 hours", message.body)
        self.assertEqual(message.from_email, settings.DEFAULT_FROM_EMAIL)

        # Django swaps the token for a session value and redirects.
        response = self.client.get(reset_link(message))
        self.assertEqual(response.status_code, 302)
        set_password_url = response["Location"]
        self.assertTrue(set_password_url.endswith("/set-password/"))
        response = self.client.get(set_password_url)
        self.assertContains(response, 'data-testid="set-password-form"')
        self.assertContains(response, "Choose a new password")

        response = self.client.post(set_password_url, {"new_password1": NEW_PASSWORD, "new_password2": NEW_PASSWORD})
        self.assertRedirects(response, reverse("password_reset_complete"))
        self.assertContains(self.client.get(reverse("password_reset_complete")), "Password changed")

        self.friend.refresh_from_db()
        self.assertTrue(self.friend.check_password(NEW_PASSWORD))
        self.assertFalse(self.friend.check_password(PASSWORD))
        self.assertTrue(self.client.login(username="friend", password=NEW_PASSWORD))

    def test_link_works_only_once(self):
        self.request_reset("friend@example.com")
        link = reset_link(mail.outbox[0])
        set_password_url = self.client.get(link)["Location"]
        self.client.post(set_password_url, {"new_password1": NEW_PASSWORD, "new_password2": NEW_PASSWORD})
        self.client.logout()
        response = self.client.get(link, follow=True)
        self.assertContains(response, 'data-testid="invalid-reset-link"')
        self.assertContains(response, "This link has expired")

    def test_tampered_token_shows_expired_page(self):
        self.request_reset("friend@example.com")
        link = reset_link(mail.outbox[0])
        bad = link.rstrip("/")[:-3] + "zzz/"
        response = self.client.get(bad, follow=True)
        self.assertContains(response, 'data-testid="invalid-reset-link"')

    def test_weak_or_mismatched_new_password_is_rejected(self):
        self.request_reset("friend@example.com")
        set_password_url = self.client.get(reset_link(mail.outbox[0]))["Location"]
        response = self.client.post(set_password_url, {"new_password1": "12345678", "new_password2": "12345678"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Please fix the highlighted")
        response = self.client.post(set_password_url, {"new_password1": NEW_PASSWORD, "new_password2": "different-Pass-1"})
        self.assertEqual(response.status_code, 200)
        self.friend.refresh_from_db()
        self.assertTrue(self.friend.check_password(PASSWORD))

    def test_unknown_email_gets_the_same_page_and_no_email(self):
        response = self.request_reset("nobody@example.com")
        self.assertRedirects(response, reverse("password_reset_done"))
        self.assertEqual(mail.outbox, [])

    def test_accounts_without_email_inactive_or_unusable_password_get_nothing(self):
        self.stranger.email = "stranger@example.com"
        self.stranger.is_active = False
        self.stranger.save()
        social = User.objects.create_user("social", email="social@example.com")
        social.set_unusable_password()
        social.save()
        for email in ("stranger@example.com", "social@example.com", ""):
            self.request_reset(email)
        self.assertEqual(mail.outbox, [])

    def test_invalid_email_shows_error(self):
        response = self.request_reset("not-an-email")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Enter a valid email address.")

    def test_link_uses_https_when_the_request_is_secure(self):
        self.client.post(reverse("password_reset"), {"email": "friend@example.com"}, secure=True)
        self.assertIn("https://testserver/accounts/reset/", mail.outbox[0].body)

    @override_settings(PASSWORD_RESET_TIMEOUT=2 * 3600)
    def test_expiry_hours_follow_the_setting(self):
        self.request_reset("friend@example.com")
        self.assertIn("expires after 2 hours", mail.outbox[0].body)
        self.assertContains(self.client.get(reverse("password_reset_done")), "expires after 2 hours")

    @override_settings(DEBUG=True, MAILERS=CONSOLE)
    def test_done_page_says_where_console_emails_go_in_dev(self):
        self.assertContains(self.client.get(reverse("password_reset_done")), 'data-testid="console-email-hint"')

    def test_done_page_has_no_console_hint_in_tests_or_production(self):
        self.assertNotContains(self.client.get(reverse("password_reset_done")), 'data-testid="console-email-hint"')


class EmailSettingsTests(MediaTestCase):
    def test_reset_timeout_defaults_to_a_day(self):
        self.assertEqual(settings.PASSWORD_RESET_TIMEOUT, 24 * 3600)

    def test_env_example_documents_email_and_reset_settings(self):
        from pathlib import Path

        text = (Path(settings.BASE_DIR) / ".env.example").read_text(encoding="utf-8")
        for name in ("PASSWORD_RESET_TIMEOUT_HOURS=", "DJANGO_EMAIL_BACKEND=", "DJANGO_EMAIL_HOST=",
                     "DJANGO_EMAIL_HOST_PASSWORD=", "DEFAULT_FROM_EMAIL="):
            self.assertIn(name, text)


class ReadableConsoleBackendTests(MediaTestCase):
    def test_reset_link_prints_on_one_unwrapped_line(self):
        from outings.mail import ReadableConsoleEmailBackend

        self.friend.email = "friend@example.com"
        self.friend.save()
        self.client.post(reverse("password_reset"), {"email": "friend@example.com"})
        stream = io.StringIO()
        ReadableConsoleEmailBackend(stream=stream).send_messages(mail.outbox)
        output = stream.getvalue()
        self.assertIn("To: friend@example.com", output)
        self.assertIn("Subject: Reset your Our Little Circle password", output)
        link = reset_link(mail.outbox[0])
        self.assertIn(link, output)
        self.assertNotIn("=\n", output)  # No quoted-printable soft breaks

    def test_deploy_check_flags_console_mailer_only(self):
        from outings.mail import check_readable_console_backend

        self.assertEqual(settings.MAILERS["default"]["BACKEND"], "django.core.mail.backends.locmem.EmailBackend")
        with override_settings(MAILERS=CONSOLE):
            self.assertEqual(check_readable_console_backend(None)[0].id, "outings.E001")
        smtp = {"default": {"BACKEND": "django.core.mail.backends.smtp.EmailBackend"}}
        with override_settings(MAILERS=smtp):
            self.assertEqual(check_readable_console_backend(None), [])
