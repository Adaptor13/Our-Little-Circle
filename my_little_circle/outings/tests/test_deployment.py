"""Production settings for PythonAnywhere: mailer selection (console, SMTP,
Brevo over HTTPS), the deploy checks, the test-email command, logging and
https reset links. Nothing here touches the network."""

import io
import json
import os
import subprocess
import sys
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.core import mail
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, override_settings
from django.urls import reverse

from my_little_circle.env import parse_env_text
from outings import checks
from outings.mail import BrevoEmailBackend, EmailDeliveryError

from .helpers import MediaTestCase

PROJECT_DIR = Path(settings.BASE_DIR)
STRONG_KEY = "k" * 30 + "-Strong-Production-Key-For-Tests-0123456789"
PA_HOST = "circleuser.pythonanywhere.com"
PA_ENV = {
    "DJANGO_DEBUG": "False",
    "DJANGO_SECRET_KEY": STRONG_KEY,
    "DJANGO_ALLOWED_HOSTS": PA_HOST,
    "DJANGO_CSRF_TRUSTED_ORIGINS": f"https://{PA_HOST}",
    "DJANGO_SECURE_HSTS_SECONDS": "31536000",
    "SITE_URL": f"https://{PA_HOST}",
    "DEFAULT_FROM_EMAIL": "Our Little Circle <circle@example.com>",
    "DJANGO_EMAIL_BACKEND": "brevo",
    "BREVO_API_KEY": "xkeysib-test-not-real",
}
BREVO = {"default": {"BACKEND": "outings.mail.BrevoEmailBackend",
                     "OPTIONS": {"api_key": "xkeysib-test", "timeout": 10}}}
SMTP = {"default": {"BACKEND": "django.core.mail.backends.smtp.EmailBackend",
                    "OPTIONS": {"host": "smtp.gmail.com", "username": "me@gmail.com"}}}
CONSOLE = {"default": {"BACKEND": "outings.mail.ReadableConsoleEmailBackend"}}


def run_in_subprocess(args, **env):
    """Run Python against the real settings with a controlled environment.
    Explicit variables beat the developer's local .env."""
    child_env = {**os.environ, "DJANGO_DEBUG": "True", "DJANGO_EMAIL_BACKEND": "", **env}
    child_env.pop("DJANGO_SETTINGS_MODULE", None)
    return subprocess.run(
        [sys.executable, *args], cwd=PROJECT_DIR, env=child_env,
        capture_output=True, text=True, timeout=120,
    )


def mailer_config(**env):
    code = (
        "import os, json, django;"
        "os.environ['DJANGO_SETTINGS_MODULE']='my_little_circle.settings';"
        "from django.conf import settings;"
        "print(json.dumps(settings.MAILERS['default']))"
    )
    result = run_in_subprocess(["-c", code], **env)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


class MailerSettingsTests(SimpleTestCase):
    def test_empty_or_console_is_the_readable_console_mailer(self):
        self.assertEqual(mailer_config()["BACKEND"], "outings.mail.ReadableConsoleEmailBackend")
        self.assertEqual(mailer_config(DJANGO_EMAIL_BACKEND="console")["BACKEND"],
                         "outings.mail.ReadableConsoleEmailBackend")

    def test_smtp_starttls_defaults_with_timeout(self):
        config = mailer_config(DJANGO_EMAIL_BACKEND="smtp", DJANGO_EMAIL_HOST="smtp.gmail.com",
                               DJANGO_EMAIL_PORT="", DJANGO_EMAIL_USE_SSL="", DJANGO_EMAIL_USE_TLS="",
                               DJANGO_EMAIL_TIMEOUT="")
        self.assertEqual(config["BACKEND"], "django.core.mail.backends.smtp.EmailBackend")
        options = config["OPTIONS"]
        self.assertEqual((options["host"], options["port"]), ("smtp.gmail.com", 587))
        self.assertEqual((options["use_tls"], options["use_ssl"], options["timeout"]), (True, False, 10.0))

    def test_smtp_ssl_on_465_turns_starttls_off(self):
        options = mailer_config(DJANGO_EMAIL_BACKEND="smtp", DJANGO_EMAIL_USE_SSL="True",
                                DJANGO_EMAIL_PORT="", DJANGO_EMAIL_USE_TLS="True")["OPTIONS"]
        self.assertEqual((options["port"], options["use_ssl"], options["use_tls"]), (465, True, False))

    def test_blank_security_switches_keep_their_safe_defaults(self):
        from my_little_circle.env import env_bool

        self.assertTrue(env_bool("X", default=True, environ={"X": " "}, blank_is_default=True))
        self.assertFalse(env_bool("X", default=True, environ={"X": ""}))  # The general rule
        code = ("import os, django;os.environ['DJANGO_SETTINGS_MODULE']='my_little_circle.settings';"
                "from django.conf import settings;print(settings.SESSION_COOKIE_SECURE, settings.CSRF_COOKIE_SECURE)")
        result = run_in_subprocess(["-c", code], **{**PA_ENV, "DJANGO_SECURE_COOKIES": ""})
        self.assertEqual(result.stdout.strip(), "True True", result.stderr)

    def test_full_dotted_smtp_path_still_works(self):
        config = mailer_config(DJANGO_EMAIL_BACKEND="django.core.mail.backends.smtp.EmailBackend")
        self.assertIn("timeout", config["OPTIONS"])

    def test_brevo_reads_key_and_timeout(self):
        config = mailer_config(DJANGO_EMAIL_BACKEND="Brevo", BREVO_API_KEY="xkeysib-abc",
                               DJANGO_EMAIL_TIMEOUT="7")
        self.assertEqual(config, {"BACKEND": "outings.mail.BrevoEmailBackend",
                                  "OPTIONS": {"api_key": "xkeysib-abc", "timeout": 7.0}})


class CheckDeployProcessTests(SimpleTestCase):
    """`manage.py check --deploy` exactly as it would run on PythonAnywhere."""

    def check_deploy(self, **env):
        return run_in_subprocess(["manage.py", "check", "--deploy"], **{**PA_ENV, **env})

    def test_complete_pythonanywhere_config_has_no_errors(self):
        result = self.check_deploy()
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        output = result.stdout + result.stderr
        self.assertNotIn("outings.", output)
        # The only expected warning: SSL redirect, handled by "Force HTTPS".
        self.assertIn("security.W008", output)

    def test_console_mailer_in_production_is_an_error(self):
        result = self.check_deploy(DJANGO_EMAIL_BACKEND="")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("outings.E001", result.stderr)

    def test_brevo_without_key_is_an_error(self):
        result = self.check_deploy(BREVO_API_KEY="")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("outings.E002", result.stderr)


class DeployCheckUnitTests(SimpleTestCase):
    def ids(self, *funcs):
        return sorted(problem.id for func in funcs for problem in func(None))

    @override_settings(MAILERS=BREVO, DEFAULT_FROM_EMAIL="Circle <c@example.com>")
    def test_configured_brevo_passes(self):
        self.assertEqual(self.ids(checks.check_email_delivery), [])

    @override_settings(MAILERS={"default": {"BACKEND": "outings.mail.BrevoEmailBackend",
                                            "OPTIONS": {"api_key": ""}}},
                       DEFAULT_FROM_EMAIL="webmaster@localhost")
    def test_missing_key_and_placeholder_sender(self):
        self.assertEqual(self.ids(checks.check_email_delivery), ["outings.E002", "outings.W001"])

    @override_settings(MAILERS={"default": {"BACKEND": "django.core.mail.backends.smtp.EmailBackend",
                                            "OPTIONS": {"host": "localhost", "username": ""}}},
                       DEFAULT_FROM_EMAIL="c@example.com")
    def test_smtp_without_host_warns(self):
        self.assertEqual(self.ids(checks.check_email_delivery), ["outings.W004"])

    @override_settings(MAILERS=SMTP, DEFAULT_FROM_EMAIL="c@example.com")
    def test_configured_smtp_passes(self):
        self.assertEqual(self.ids(checks.check_email_delivery), [])

    @override_settings(SITE_URL="http://127.0.0.1:8000", ALLOWED_HOSTS=[PA_HOST, "localhost"],
                       CSRF_TRUSTED_ORIGINS=[])
    def test_http_site_url_and_missing_csrf_origin(self):
        self.assertEqual(self.ids(checks.check_public_urls), ["outings.W002", "outings.W003"])

    @override_settings(SITE_URL=f"https://{PA_HOST}", ALLOWED_HOSTS=[PA_HOST, ".example.com"],
                       CSRF_TRUSTED_ORIGINS=[f"https://{PA_HOST}/"])
    def test_matching_https_urls_pass(self):
        self.assertEqual(self.ids(checks.check_public_urls), [])


class BrevoBackendTests(SimpleTestCase):
    def backend(self, **kwargs):
        return BrevoEmailBackend(alias="default", **{"api_key": "xkeysib-test", **kwargs})

    def message(self, **kwargs):
        defaults = {"subject": "Hi", "body": "Plain body", "from_email": "Our Little Circle <c@example.com>",
                    "to": ["Ana <ana@example.com>"]}
        return mail.EmailMultiAlternatives(**{**defaults, **kwargs})

    @mock.patch("outings.mail._post_json", return_value={"messageId": "<1@brevo>"})
    def test_posts_json_to_brevo_with_the_key_header(self, post):
        message = self.message(cc=["b@example.com"], reply_to=["r@example.com"])
        message.attach_alternative("<p>Hi</p>", "text/html")
        self.assertEqual(self.backend(timeout=5).send_messages([message]), 1)
        url, payload, headers, timeout = post.call_args.args
        self.assertEqual(url, "https://api.brevo.com/v3/smtp/email")
        self.assertEqual(headers, {"api-key": "xkeysib-test"})
        self.assertEqual(timeout, 5)
        self.assertEqual(payload["sender"], {"email": "c@example.com", "name": "Our Little Circle"})
        self.assertEqual(payload["to"], [{"email": "ana@example.com", "name": "Ana"}])
        self.assertEqual(payload["cc"], [{"email": "b@example.com"}])
        self.assertEqual(payload["replyTo"], {"email": "r@example.com"})
        self.assertEqual((payload["subject"], payload["textContent"], payload["htmlContent"]),
                         ("Hi", "Plain body", "<p>Hi</p>"))

    @mock.patch("outings.mail._post_json", return_value={})
    def test_bcc_only_message_moves_bcc_to_to(self, post):
        self.backend().send_messages([self.message(to=[], bcc=["x@example.com"])])
        payload = post.call_args.args[1]
        self.assertEqual(payload["to"], [{"email": "x@example.com"}])
        self.assertNotIn("bcc", payload)

    @mock.patch("outings.mail._post_json", side_effect=EmailDeliveryError("Email API returned HTTP 401"))
    def test_api_errors_raise_unless_fail_silently(self, post):
        with self.assertRaises(EmailDeliveryError):
            self.backend().send_messages([self.message()])
        with self.assertLogs("outings.mail", "ERROR"):
            self.assertEqual(self.backend(fail_silently=True).send_messages([self.message()]), 0)

    @mock.patch("outings.mail._post_json")
    def test_missing_key_never_calls_the_api(self, post):
        with self.assertRaisesMessage(EmailDeliveryError, "BREVO_API_KEY is not set"):
            self.backend(api_key="").send_messages([self.message()])
        post.assert_not_called()
        self.assertEqual(self.backend().send_messages([]), 0)

    def test_http_error_message_never_contains_the_key(self):
        import urllib.error

        from outings.mail import _post_json

        error = urllib.error.HTTPError(
            "https://api.brevo.com/v3/smtp/email", 401, "Unauthorized", {}, io.BytesIO(b'{"code":"unauthorized"}'))
        with mock.patch("urllib.request.urlopen", side_effect=error):
            with self.assertRaises(EmailDeliveryError) as raised:
                _post_json("https://api.brevo.com/v3/smtp/email", {}, {"api-key": "xkeysib-secret"}, 3)
        self.assertIn("HTTP 401", str(raised.exception))
        self.assertNotIn("xkeysib-secret", str(raised.exception))

    def test_unreachable_api_becomes_delivery_error(self):
        import urllib.error

        from outings.mail import _post_json

        with mock.patch("urllib.request.urlopen", side_effect=urllib.error.URLError("timed out")):
            with self.assertRaisesMessage(EmailDeliveryError, "Couldn't reach the email API"):
                _post_json("https://api.brevo.com/v3/smtp/email", {}, {}, 3)


class SendTestEmailCommandTests(SimpleTestCase):
    def test_sends_through_the_configured_mailer(self):
        out = io.StringIO()
        call_command("send_test_email", "me@example.com", stdout=out)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["me@example.com"])
        self.assertIn("Sent a test email to me@example.com", out.getvalue())

    @override_settings(MAILERS=BREVO)
    @mock.patch("outings.mail._post_json", side_effect=EmailDeliveryError("Couldn't reach the email API: timed out"))
    def test_failure_is_reported_with_the_free_tier_hint(self, post):
        with self.assertRaises(CommandError) as raised:
            call_command("send_test_email", "me@example.com", stdout=io.StringIO())
        self.assertIn("Couldn't reach the email API", str(raised.exception))
        self.assertIn("free tier", str(raised.exception))

    @override_settings(MAILERS=CONSOLE)
    def test_console_mailer_warns_nothing_is_delivered(self):
        out = io.StringIO()
        with mock.patch("sys.stdout", io.StringIO()):
            call_command("send_test_email", "me@example.com", stdout=out)
        self.assertIn("nothing is delivered", out.getvalue())


class HttpsResetLinkTests(MediaTestCase):
    def setUp(self):
        self.friend.email = "friend@example.com"
        self.friend.save()

    @override_settings(SITE_URL=f"https://{PA_HOST}")
    def test_link_is_https_when_site_url_is_even_if_proxy_hides_it(self):
        self.client.post(reverse("password_reset"), {"email": "friend@example.com"})  # Plain http request
        self.assertIn("https://testserver/accounts/reset/", mail.outbox[0].body)

    @override_settings(SITE_URL="http://127.0.0.1:8000")
    def test_link_stays_http_in_local_dev(self):
        self.client.post(reverse("password_reset"), {"email": "friend@example.com"})
        self.assertIn("http://testserver/accounts/reset/", mail.outbox[0].body)

    @override_settings(MAILERS=BREVO, SITE_URL=f"https://{PA_HOST}")
    @mock.patch("outings.mail._post_json", side_effect=EmailDeliveryError("Couldn't reach the email API"))
    def test_failed_send_is_logged_and_the_page_still_says_check_inbox(self, post):
        with self.assertLogs("django.contrib.auth", "ERROR"):
            response = self.client.post(reverse("password_reset"), {"email": "friend@example.com"})
        self.assertRedirects(response, reverse("password_reset_done"))


class ProductionConfigFilesTests(SimpleTestCase):
    def test_errors_are_logged_to_stderr_for_the_pythonanywhere_error_log(self):
        self.assertEqual(settings.LOGGING["handlers"]["stderr"]["class"], "logging.StreamHandler")
        self.assertEqual(settings.LOGGING["loggers"]["django"]["level"], "ERROR")
        self.assertIn("stderr", settings.LOGGING["root"]["handlers"])

    def test_env_example_documents_every_mailer_and_the_free_tier_limit(self):
        text = (PROJECT_DIR / ".env.example").read_text(encoding="utf-8")
        example = parse_env_text(text)
        for key in ("DJANGO_EMAIL_BACKEND", "BREVO_API_KEY", "DJANGO_EMAIL_HOST_PASSWORD", "DEFAULT_FROM_EMAIL"):
            self.assertEqual(example[key], "", key)
        for key in ("DJANGO_EMAIL_USE_SSL", "DJANGO_EMAIL_TIMEOUT", "DJANGO_EMAIL_HOST_USER"):
            self.assertIn(key, example)
        self.assertIn("PythonAnywhere FREE accounts cannot make outbound SMTP", text)
        self.assertIn("App Password", text)

    def test_requirements_are_pinned_and_minimal(self):
        lines = [line.strip() for line in (PROJECT_DIR / "requirements.txt").read_text(encoding="utf-8").splitlines()
                 if line.strip() and not line.startswith("#")]
        self.assertEqual(sorted(line.split("==")[0].lower() for line in lines), ["django", "pillow", "whitenoise"])
        self.assertTrue(all("==" in line for line in lines))

    def test_deployment_guide_exists_and_warns_about_free_tier_smtp(self):
        guide = (PROJECT_DIR / "docs" / "2026-12-09-pythonanywhere-deployment-update.md").read_text(encoding="utf-8")
        for phrase in ("Free tier", "SMTP", "brevo", "collectstatic", "migrate", "/media/", "Force HTTPS", "Reload"):
            self.assertIn(phrase, guide)
