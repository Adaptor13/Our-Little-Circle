"""Environment-based configuration and repository hygiene."""

import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase

from my_little_circle.env import (
    DEV_SECRET_KEY,
    env_bool,
    env_float,
    env_list,
    get_secret_key,
    load_env_file,
    parse_env_text,
)

PROJECT_DIR = Path(settings.BASE_DIR)
REPO_ROOT = PROJECT_DIR.parent
STRONG_KEY = "k" * 20 + "-Strong_Random_Value_0123456789abcdefghijkl"


class ParseEnvTests(SimpleTestCase):
    def test_parse_env_text(self):
        text = (
            "# comment\n"
            "\n"
            "PLAIN=value\n"
            "export EXPORTED=yes\n"
            'DOUBLE="has spaces # not a comment"\n'
            "SINGLE='literal $HOME'\n"
            "TRAILING=abc # comment\n"
            "HASH=abc#def\n"
            "EMPTY=\n"
            'NEWLINE="a\\nb"\n'
            "not a valid line\n"
            "PLAIN=override\n"
        )
        self.assertEqual(
            parse_env_text(text),
            {
                "PLAIN": "override",
                "EXPORTED": "yes",
                "DOUBLE": "has spaces # not a comment",
                "SINGLE": "literal $HOME",
                "TRAILING": "abc",
                "HASH": "abc#def",
                "EMPTY": "",
                "NEWLINE": "a\nb",
            },
        )

    def test_load_env_file_does_not_override_real_environment(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / ".env"
            path.write_text("A=from-file\nB=from-file\n", encoding="utf-8")
            environ = {"A": "from-env"}
            load_env_file(path, environ)
            self.assertEqual(environ, {"A": "from-env", "B": "from-file"})

    def test_missing_env_file_is_fine(self):
        environ = {}
        self.assertEqual(load_env_file("/definitely/not/here/.env", environ), {})
        self.assertEqual(environ, {})

    def test_env_bool(self):
        for raw, expected in [("1", True), ("True", True), ("yes", True), ("on", True),
                              ("0", False), ("false", False), ("NO", False), ("", False)]:
            self.assertIs(env_bool("X", environ={"X": raw}), expected, raw)
        self.assertTrue(env_bool("X", default=True, environ={}))
        with self.assertRaises(ImproperlyConfigured):
            env_bool("X", environ={"X": "maybe"})

    def test_env_list_and_float(self):
        self.assertEqual(env_list("H", environ={"H": " a.com, ,b.com "}), ["a.com", "b.com"])
        self.assertEqual(env_list("H", default=["x"], environ={}), ["x"])
        self.assertEqual(env_list("H", default=["x"], environ={"H": ""}), [])
        self.assertEqual(env_float("T", 3.0, environ={"T": "1.5"}), 1.5)
        self.assertEqual(env_float("T", 3.0, environ={"T": " "}), 3.0)
        with self.assertRaises(ImproperlyConfigured):
            env_float("T", 3.0, environ={"T": "soon"})


class SecretKeyTests(SimpleTestCase):
    def test_debug_falls_back_to_dev_key(self):
        self.assertEqual(get_secret_key(debug=True, environ={}), DEV_SECRET_KEY)
        self.assertEqual(
            get_secret_key(debug=True, environ={"DJANGO_SECRET_KEY": "local"}), "local"
        )

    def test_production_requires_a_key(self):
        with self.assertRaisesMessage(ImproperlyConfigured, "DJANGO_SECRET_KEY is not set"):
            get_secret_key(debug=False, environ={})

    def test_production_rejects_weak_or_dev_keys(self):
        for weak in ["short", DEV_SECRET_KEY, "django-insecure-" + "x" * 60]:
            with self.subTest(key=weak):
                with self.assertRaises(ImproperlyConfigured):
                    get_secret_key(debug=False, environ={"DJANGO_SECRET_KEY": weak})

    def test_production_accepts_strong_key(self):
        self.assertEqual(
            get_secret_key(debug=False, environ={"DJANGO_SECRET_KEY": STRONG_KEY}), STRONG_KEY
        )


class SettingsProcessTests(SimpleTestCase):
    """Import the real settings in a subprocess with a controlled environment.
    Explicit (even empty) variables take precedence over any local .env."""

    def load_settings(self, **env):
        child_env = {**os.environ, **env}
        child_env.pop("DJANGO_SETTINGS_MODULE", None)
        code = (
            "import os, django;"
            "os.environ['DJANGO_SETTINGS_MODULE']='my_little_circle.settings';"
            "from django.conf import settings;"
            "print(settings.DEBUG, settings.ALLOWED_HOSTS, settings.SECRET_KEY == os.environ.get('DJANGO_SECRET_KEY'))"
        )
        return subprocess.run(
            [sys.executable, "-c", code],
            cwd=PROJECT_DIR, env=child_env, capture_output=True, text=True, timeout=60,
        )

    def test_debug_off_without_key_refuses_to_start(self):
        result = self.load_settings(DJANGO_DEBUG="False", DJANGO_SECRET_KEY="")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("DJANGO_SECRET_KEY is not set", result.stderr)

    def test_values_come_from_environment(self):
        result = self.load_settings(
            DJANGO_DEBUG="False",
            DJANGO_SECRET_KEY=STRONG_KEY,
            DJANGO_ALLOWED_HOSTS="circle.example.com,www.circle.example.com",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            result.stdout.strip(),
            "False ['circle.example.com', 'www.circle.example.com'] True",
        )


class DeploymentSettingsTests(SimpleTestCase):
    """Static/media settings that the PythonAnywhere deployment relies on."""

    def test_whitenoise_sits_right_after_security_middleware(self):
        middleware = settings.MIDDLEWARE
        security = middleware.index("django.middleware.security.SecurityMiddleware")
        whitenoise = middleware.index("whitenoise.middleware.WhiteNoiseMiddleware")
        self.assertEqual(whitenoise, security + 1)
        self.assertLess(whitenoise, middleware.index("django.contrib.sessions.middleware.SessionMiddleware"))

    def test_static_and_media_paths(self):
        self.assertEqual(Path(settings.STATIC_ROOT), PROJECT_DIR / "staticfiles")
        self.assertEqual(settings.MEDIA_URL, "/media/")
        self.assertEqual(Path(settings.MEDIA_ROOT), PROJECT_DIR / "media")
        self.assertIn("whitenoise", settings.STORAGES["staticfiles"]["BACKEND"])

    def test_whitenoise_is_a_pinned_requirement(self):
        requirements = (PROJECT_DIR / "requirements.txt").read_text(encoding="utf-8").splitlines()
        self.assertTrue(any(line.startswith("whitenoise==") for line in requirements))


class RepositoryHygieneTests(SimpleTestCase):
    def test_settings_has_no_hardcoded_secret(self):
        source = (PROJECT_DIR / "my_little_circle" / "settings.py").read_text(encoding="utf-8")
        self.assertNotRegex(source, r"SECRET_KEY\s*=\s*['\"]")
        self.assertNotRegex(source, r"(?m)^DEBUG\s*=\s*True")

    def test_env_example_has_placeholders_only(self):
        example = parse_env_text((PROJECT_DIR / ".env.example").read_text(encoding="utf-8"))
        self.assertEqual(example["DJANGO_SECRET_KEY"], "")
        self.assertEqual(example["GOOGLE_MAPS_EMBED_API_KEY"], "")
        self.assertEqual(example["DJANGO_EMAIL_HOST_PASSWORD"], "")
        for key in ["DJANGO_DEBUG", "DJANGO_ALLOWED_HOSTS", "SHORT_LINK_TIMEOUT_SECONDS"]:
            self.assertIn(key, example)

    def test_gitignore_covers_secrets_and_runtime_artifacts(self):
        ignore = (PROJECT_DIR / ".gitignore").read_text(encoding="utf-8").splitlines()
        for pattern in [".env", "!.env.example", "venv/", ".venv/", "db.sqlite3",
                        "media/", "staticfiles/", "__pycache__/", ".vscode/", ".idea/"]:
            self.assertIn(pattern, ignore)

    def test_root_gitignore_excludes_the_virtualenv(self):
        root_ignore = REPO_ROOT / ".gitignore"
        if not root_ignore.exists():
            self.skipTest("project is not nested in a repository root with a .gitignore")
        lines = root_ignore.read_text(encoding="utf-8").splitlines()
        self.assertIn("/*", lines)
        self.assertIn(f"!/{PROJECT_DIR.name}/", lines)
        self.assertIn(".env", lines)

    def test_git_would_not_track_secrets_or_runtime_files(self):
        """Ask git which files are tracked plus which `git add -A` would stage.

        Both are needed: once everything is committed the dry run alone is
        empty, so it would prove nothing.
        """
        try:
            result = subprocess.run(
                ["git", "-C", str(REPO_ROOT), "add", "--dry-run", "--all"],
                capture_output=True, text=True, timeout=60,
            )
            tracked = subprocess.run(
                ["git", "-C", str(REPO_ROOT), "ls-files"],
                capture_output=True, text=True, timeout=60,
            )
        except (OSError, subprocess.TimeoutExpired):
            self.skipTest("git not available")
        if result.returncode != 0 or tracked.returncode != 0:
            self.skipTest(f"not a git repository: {result.stderr.strip()}")
        staged = [re.sub(r"^add '(.*)'$", r"\1", line) for line in result.stdout.splitlines()]
        staged += tracked.stdout.splitlines()
        forbidden = re.compile(
            r"(^|/)(\.env|db\.sqlite3|pyvenv\.cfg)$|(^|/)(media|__pycache__|Lib|Scripts|Include|\.venv|venv)/"
        )
        offenders = [path for path in staged if forbidden.search(path)]
        self.assertEqual(offenders, [])
        self.assertIn(f"{PROJECT_DIR.name}/.env.example", staged)
        self.assertIn(f"{PROJECT_DIR.name}/manage.py", staged)
