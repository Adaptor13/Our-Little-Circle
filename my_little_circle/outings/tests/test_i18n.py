"""Language switcher, LocaleMiddleware, catalogs, and the Circles nav icon."""

import gettext
import io
import re
from pathlib import Path

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase
from django.urls import reverse
from django.utils import translation

from outings.management.commands.compile_translations import PoSyntaxError, build_mo, parse_po
from outings.templatetags.outings_extras import ICONS

from .helpers import PASSWORD, MediaTestCase

LANG_COOKIE = settings.LANGUAGE_COOKIE_NAME
TEMPLATE_DIRS = [
    Path(settings.BASE_DIR, "templates"),
    Path(settings.BASE_DIR, "outings", "templates"),
]
CATALOGS = {
    code: Path(settings.BASE_DIR, "locale", translation.to_locale(code), "LC_MESSAGES", "django.po")
    for code, _ in settings.LANGUAGES
    if code != "en"
}


class SettingsTests(SimpleTestCase):
    def test_languages(self):
        self.assertEqual(settings.LANGUAGE_CODE, "en")
        self.assertEqual(
            settings.LANGUAGES,
            [("en", "English"), ("ms", "Bahasa Melayu"), ("zh-hans", "简体中文")],
        )

    def test_locale_middleware_sits_between_sessions_and_common(self):
        stack = settings.MIDDLEWARE
        locale = stack.index("django.middleware.locale.LocaleMiddleware")
        self.assertGreater(locale, stack.index("django.contrib.sessions.middleware.SessionMiddleware"))
        self.assertLess(locale, stack.index("django.middleware.common.CommonMiddleware"))

    def test_set_language_is_routed(self):
        self.assertEqual(reverse("set_language"), "/i18n/setlang/")


class SwitcherTests(MediaTestCase):
    def switcher(self, html):
        match = re.search(r'data-testid="language-switcher">(.*?)</form>', html, re.S)
        self.assertIsNotNone(match, "language switcher missing")
        return match.group(1)

    def test_signed_out_header_has_switcher_defaulting_to_english(self):
        html = self.client.get(reverse("login")).content.decode()
        block = self.switcher(html)
        self.assertIn('<html lang="en">', html)
        self.assertIn('aria-label="Language: English"', block)
        self.assertIn(f'action="{reverse("set_language")}"', block)
        self.assertIn('name="csrfmiddlewaretoken"', block)

    def test_signed_in_header_has_switcher(self):
        self.login(self.owner)
        html = self.client.get(reverse("outing_list")).content.decode()
        self.switcher(html)

    def test_lists_every_language_by_its_own_name_and_marks_the_current(self):
        block = self.switcher(self.client.get(reverse("login")).content.decode())
        for code, name in (("en", "English"), ("ms", "Bahasa Melayu"), ("zh-hans", "简体中文")):
            self.assertIn(f'data-testid="language-option-{code}"', block)
            self.assertIn(name, block)
        self.assertEqual(block.count('aria-current="true"'), 1)
        self.assertRegex(block, r'value="en"[^>]*class="dropdown-item active"')

    def test_switching_sets_the_cookie_and_returns_to_the_page(self):
        response = self.client.post(reverse("set_language"), {"language": "ms", "next": "/accounts/login/"})
        self.assertRedirects(response, "/accounts/login/", fetch_redirect_response=False)
        self.assertEqual(response.cookies[LANG_COOKIE].value, "ms")
        html = self.client.get(reverse("login")).content.decode()
        self.assertIn('<html lang="ms">', html)
        self.assertIn("Selamat kembali", html)
        self.assertIn('aria-label="Bahasa: Bahasa Melayu"', html)

    def test_simplified_chinese_end_to_end(self):
        self.client.post(reverse("set_language"), {"language": "zh-hans", "next": "/"})
        html = self.client.get(reverse("register")).content.decode()
        self.assertIn('<html lang="zh-hans">', html)
        self.assertIn("创建你的账户", html)
        self.assertIn("确认密码", html)

    def test_signed_in_navigation_is_translated(self):
        self.login(self.owner)
        self.client.cookies[LANG_COOKIE] = "ms"
        html = self.client.get(reverse("outing_list")).content.decode()
        for text in ("Acara saya", "Bulatan", "Rakan", "Log keluar", "Profil anda"):
            self.assertIn(text, html)
        self.assertIn(f"Log masuk sebagai <strong>@{self.owner.username}</strong>", html)

    def test_unknown_language_is_ignored(self):
        response = self.client.post(reverse("set_language"), {"language": "xx", "next": "/"})
        self.assertNotIn(LANG_COOKIE, response.cookies)
        self.assertIn('<html lang="en">', self.client.get(reverse("login")).content.decode())

    def test_get_does_not_switch(self):
        response = self.client.get(reverse("set_language"), {"language": "ms"})
        self.assertNotIn(LANG_COOKIE, response.cookies)

    def test_external_next_is_not_followed(self):
        response = self.client.post(
            reverse("set_language"), {"language": "ms", "next": "https://evil.example/"}
        )
        self.assertEqual(response.status_code, 302)
        self.assertNotIn("evil.example", response["Location"])

    def test_return_path_keeps_the_query_but_drops_an_external_next(self):
        html = self.client.get(reverse("login"), {"next": "https://evil.example/x"}).content.decode()
        self.assertIn('name="next" value="/accounts/login/"', self.switcher(html))
        self.assertNotIn("evil.example", html)
        safe = self.client.get(reverse("outing_list"), {"q": "park", "next": "/circles/"}).content.decode()
        self.assertIn('name="next" value="/?q=park&amp;next=%2Fcircles%2F"', self.switcher(safe))


class NegotiationTests(MediaTestCase):
    def lang(self, header):
        html = self.client.get(reverse("login"), HTTP_ACCEPT_LANGUAGE=header).content.decode()
        return re.search(r'<html lang="([^"]+)">', html).group(1)

    def test_browser_language_is_used_without_a_cookie(self):
        self.assertEqual(self.lang("ms-MY,ms;q=0.9"), "ms")
        self.assertEqual(self.lang("zh-CN,zh;q=0.9"), "zh-hans")

    def test_unsupported_browser_language_falls_back_to_english(self):
        self.assertEqual(self.lang("fr-FR,fr;q=0.9"), "en")

    def test_cookie_beats_browser_language(self):
        self.client.cookies[LANG_COOKIE] = "en"
        self.assertEqual(self.lang("ms"), "en")

    def test_responses_vary_on_language(self):
        response = self.client.get(reverse("login"))
        self.assertIn("Accept-Language", response["Vary"])


class TranslatedPagesTests(MediaTestCase):
    def test_register_error_summary_is_translated(self):
        self.client.cookies[LANG_COOKIE] = "ms"
        response = self.client.post(reverse("register"), {"username": "", "email": "", "password1": "", "password2": ""})
        self.assertContains(response, "Sila betulkan medan yang ditanda di bawah.")

    def test_password_toggle_labels_are_translated(self):
        self.client.cookies[LANG_COOKIE] = "zh-hans"
        response = self.client.get(reverse("login"))
        self.assertContains(response, 'hide: "隐藏"')
        self.assertContains(response, 'aria-label="显示密码"')

    def test_toggle_labels_are_escaped_for_javascript(self):
        source = Path(settings.BASE_DIR, "templates", "registration", "_password_toggle.html").read_text(encoding="utf-8")
        script = source.split("<script>", 1)[1]
        labels = re.findall(r'"\{\{ (\w+)\|escapejs \}\}"', script)
        self.assertEqual(sorted(labels), ["hide_label", "hide_password_label", "show_label", "show_password_label"])
        self.assertNotIn('"{% translate', script)  # never raw inside a JS string literal

    def test_login_still_works_in_another_language(self):
        self.client.cookies[LANG_COOKIE] = "ms"
        response = self.client.post(reverse("login"), {"username": "owner", "password": PASSWORD})
        self.assertEqual(response.status_code, 302)

    def test_english_default_is_unchanged(self):
        html = self.client.get(reverse("login")).content.decode()
        for text in ("Welcome back", "Username or email", "Forgot your password?", "Create an account"):
            self.assertIn(text, html)


class CirclesIconTests(MediaTestCase):
    def nav_link(self, html, href):
        match = re.search(rf'<a class="nav-link[^"]*"\s+href="{re.escape(href)}"[^>]*>(.*?)</a>', html, re.S)
        self.assertIsNotNone(match, href)
        return match.group(1)

    def test_circles_has_its_own_icon(self):
        self.login(self.owner)
        html = self.client.get(reverse("outing_list")).content.decode()
        circles = self.nav_link(html, reverse("circle_list"))
        mine = self.nav_link(html, reverse("outing_list") + "?visibility=mine")
        self.assertIn(ICONS["circles"], circles)
        self.assertNotIn(ICONS["star"], circles)
        self.assertIn(ICONS["star"], mine)


def template_msgids():
    """Every msgid the templates ask for: translate tags, _() literals, blocktranslate bodies."""
    found = set()
    var = re.compile(r"\{\{\s*(\w+)\s*\}\}")
    for base in TEMPLATE_DIRS:
        for path in base.rglob("*.html"):
            text = path.read_text(encoding="utf-8")
            found.update(m.group(2) for m in re.finditer(r'\{% (?:translate|trans) (["\'])(.*?)\1', text))
            found.update(m.group(2) for m in re.finditer(r'_\((["\'])(.*?)\1\)', text))
            for block in re.finditer(r"\{% blocktranslate[^%]*%\}(.*?)\{% endblocktranslate %\}", text, re.S):
                for part in block.group(1).split("{% plural %}"):
                    found.add(var.sub(r"%(\1)s", part))
    return found


class CatalogTests(SimpleTestCase):
    def entries(self, code):
        return parse_po(CATALOGS[code].read_text(encoding="utf-8"), CATALOGS[code])

    def test_every_template_string_is_translated_in_every_catalog(self):
        wanted = template_msgids()
        self.assertGreater(len(wanted), 40)
        for code in CATALOGS:
            translated = set()
            for item in self.entries(code):
                if any(item["msgstr"]) and not item["fuzzy"]:
                    translated.add(item["msgid"])
                    if item["msgid_plural"]:
                        translated.add(item["msgid_plural"])
            missing = sorted(wanted - translated)
            self.assertEqual(missing, [], f"{code} is missing translations")

    def test_placeholders_survive_translation(self):
        for code in CATALOGS:
            for item in self.entries(code):
                expected = sorted(re.findall(r"%\(\w+\)s", item["msgid"]))
                for text in item["msgstr"]:
                    if item["msgid"]:
                        self.assertEqual(sorted(re.findall(r"%\(\w+\)s", text)), expected, item["msgid"])

    def test_compiled_catalogs_are_current(self):
        out = io.StringIO()
        call_command("compile_translations", check=True, stdout=out)
        self.assertIn("up to date", out.getvalue())

    def test_catalogs_load_through_django(self):
        with translation.override("ms"):
            self.assertEqual(translation.gettext("Log in"), "Log masuk")
        with translation.override("zh-hans"):
            self.assertEqual(translation.gettext("Circles"), "圈子")
        with translation.override("en"):
            self.assertEqual(translation.gettext("Circles"), "Circles")


class CompilerTests(SimpleTestCase):
    PO = '''# comment
msgid ""
msgstr ""
"Content-Type: text/plain; charset=UTF-8\\n"
"Plural-Forms: nplurals=2; plural=(n != 1);\\n"

msgid "Hello"
msgstr "Hai"

msgid "Line one\\n"
"line \\"two\\""
msgstr "Baris satu\\n"
"baris \\"dua\\""

msgctxt "verb"
msgid "Map"
msgstr "Petakan"

msgid "%(n)s photo"
msgid_plural "%(n)s photos"
msgstr[0] "%(n)s foto"
msgstr[1] "%(n)s foto-foto"

#, fuzzy
msgid "Guess"
msgstr "Teka"

msgid "Untranslated"
msgstr ""
'''

    def catalog(self):
        return gettext.GNUTranslations(io.BytesIO(build_mo(parse_po(self.PO))))

    def test_round_trip_through_python_gettext(self):
        t = self.catalog()
        self.assertEqual(t.gettext("Hello"), "Hai")
        self.assertEqual(t.gettext('Line one\nline "two"'), 'Baris satu\nbaris "dua"')
        self.assertEqual(t.pgettext("verb", "Map"), "Petakan")
        self.assertEqual(t.gettext("Map"), "Map")
        self.assertEqual(t.ngettext("%(n)s photo", "%(n)s photos", 1), "%(n)s foto")
        self.assertEqual(t.ngettext("%(n)s photo", "%(n)s photos", 3), "%(n)s foto-foto")

    def test_fuzzy_and_empty_entries_fall_back_to_english(self):
        t = self.catalog()
        self.assertEqual(t.gettext("Guess"), "Guess")
        self.assertEqual(t.gettext("Untranslated"), "Untranslated")

    def test_output_is_deterministic(self):
        self.assertEqual(build_mo(parse_po(self.PO)), build_mo(parse_po(self.PO)))

    def test_bad_syntax_is_reported(self):
        for bad in ('msgid "x"\nmsgstr nope\n', 'msgid "x"\nmsgbogus "y"\n', '"orphan"\n', 'msgid "x"\n'):
            with self.subTest(bad=bad), self.assertRaises(PoSyntaxError):
                parse_po(bad)

    def test_check_flag_fails_when_a_catalog_is_stale(self):
        mo = CATALOGS["ms"].with_suffix(".mo")
        original = mo.read_bytes()
        try:
            mo.write_bytes(original + b"\0")
            with self.assertRaises(CommandError):
                call_command("compile_translations", check=True, stdout=io.StringIO())
        finally:
            mo.write_bytes(original)


class HeaderLayoutTests(MediaTestCase):
    """Pins the audit fixes that keep the header on one row in every language."""

    def test_nav_collapses_below_lg(self):
        html = self.client.get(reverse("login")).content.decode()
        self.assertIn('class="navbar navbar-expand-lg"', html)
        self.assertIn("order-lg-last", html)
        self.assertNotIn("navbar-expand-md", html)

    def test_signed_out_phone_menu_carries_log_in_and_sign_up(self):
        html = self.client.get(reverse("outing_map")).content.decode()
        collapse = html.split('id="mainNavigation"', 1)[1].split("</nav>", 1)[0]
        self.assertRegex(collapse, r'class="nav-link d-sm-none" href="/accounts/login/"')
        self.assertRegex(collapse, r'class="nav-link nav-signup-menu" href="/accounts/register/"')
        self.assertIn('class="btn btn-ghost btn-sm d-none d-sm-inline-flex">Log in</a>', html)
        self.assertIn('class="btn btn-primary btn-sm nav-signup">Sign up</a>', html)

    def test_signed_in_header_has_no_auth_links_in_the_menu(self):
        self.login(self.owner)
        html = self.client.get(reverse("outing_map")).content.decode()
        self.assertNotIn("nav-signup", html)
        self.assertIn("nav-tools d-flex align-items-center gap-1 ms-auto order-lg-last is-signed-in", html)
