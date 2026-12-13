"""Full-system translation: pages, forms, messages, notifications, emails, files.

``PseudoLocaleCrawlTests`` is the broad guard. It swaps gettext for one that
brackets every string, opens every page, and fails on any English left outside
the brackets, so a new hardcoded string is caught without listing it here.
"""

import importlib
import json
import re
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone as dt_timezone
from html.parser import HTMLParser
from unittest import mock

from django.apps import apps
from django.conf import settings
from django.core import mail
from django.template.loader import render_to_string
from django.test import RequestFactory, SimpleTestCase, override_settings
from django.urls import reverse
from django.utils import timezone, translation
from django.utils.safestring import SafeData, mark_safe

from outings.calendar import build_outing_ics
from outings.js_strings import JS_STRINGS, js_strings
from outings.management.commands.update_translations import (
    ExtractionError, extract_python, extract_template,
)
from outings.models import (
    Activity, ActivityComment, Circle, CircleIdea, CircleInvitation, CircleMembership, Friendship,
    JoinRequest, Notification, Outing, OutingImage, OutingMessage, Profile,
)
from outings.notifications import Day, Term, notice, notice_plural, notify, render_notice

from .helpers import PASSWORD, MediaTestCase, User, future

LANG_COOKIE = settings.LANGUAGE_COOKIE_NAME
BACKFILL = importlib.import_module("outings.migrations.0025_backfill_notification_data")


class LanguageMixin:
    def speak(self, code):
        self.client.cookies[LANG_COOKIE] = code

    def page(self, name, *args, query="", **kwargs):
        response = self.client.get(reverse(name, args=args) + query, **kwargs)
        self.assertEqual(response.status_code, 200)
        return response.content.decode()


class PagesTests(LanguageMixin, MediaTestCase):
    def test_list_detail_and_form_in_malay(self):
        outing = self.make_outing(title="Picnic at the Lake")
        self.login(self.owner)
        self.speak("ms")
        listing = self.page("outing_list")
        self.assertIn("1 acara", listing)
        self.assertIn("Guna penapis", listing)
        self.assertIn("Picnic at the Lake", listing)  # people's own words stay as typed
        detail = self.page("outing_detail", outing.public_id)
        for text in ("Dirancang", "Idea aktiviti", "Alat penganjur", "Tempat berjumpa"):
            with self.subTest(text):
                self.assertIn(text, detail if text != "Tempat berjumpa" else self.page("outing_create"))
        self.assertIn("Simpan perubahan", self.page("outing_update", outing.public_id))

    def test_pages_in_chinese(self):
        self.login(self.owner)
        self.speak("zh-hans")
        for name, text in (
            ("outing_map", "近期出游"), ("circle_list", "还没有圈子"), ("friend_list", "查找好友"),
            ("notification_list", "没有未读通知"), ("profile_edit", "保存资料"), ("circle_create", "创建圈子"),
        ):
            with self.subTest(name):
                self.assertIn(text, self.page(name))

    def test_dates_use_each_languages_order(self):
        outing = self.make_outing(
            proposed_date=datetime(2031, 3, 8).date(), start_time=datetime(2031, 1, 1, 18, 30).time()
        )
        self.login(self.owner)
        for code, day, time in (
            ("en", "Sat, Mar 8, 2031", "6:30 PM"),
            ("ms", "8 Mac 2031", "18:30"),
            ("zh-hans", "2031年3月8日 星期六", "18:30"),
        ):
            with self.subTest(code):
                self.speak(code)
                html = self.page("outing_detail", outing.public_id)
                self.assertIn(day, html)
                self.assertIn(time, html)

    def test_plural_and_single_counts_in_english(self):
        self.make_outing()
        self.login(self.owner)
        self.assertIn("1 outing", self.page("outing_list"))
        self.make_outing(title="Two")
        self.assertIn("2 outings", self.page("outing_list"))

    def test_not_found_page(self):
        self.speak("ms")
        self.login(self.owner)
        response = self.client.get("/nope/")
        self.assertContains(response, "Kami tidak menemui halaman itu", status_code=404)

    def test_server_error_page_renders_without_context(self):
        with translation.override("zh-hans"):
            html = render_to_string("500.html")
        self.assertIn('lang="zh-hans"', html)
        self.assertIn("我们这边出了点问题", html)

    def test_titles_are_still_escaped_inside_translated_sentences(self):
        outing = self.make_outing(title='<img src=x onerror="alert(1)">')
        self.login(self.owner)
        for code in ("en", "ms", "zh-hans"):
            self.speak(code)
            for name in ("outing_detail", "outing_update", "invite_member", "activity_create"):
                with self.subTest(code=code, page=name):
                    self.assertNotIn("<img src=x", self.page(name, outing.public_id))


class FlowsTests(LanguageMixin, MediaTestCase):
    def test_form_errors_ours_and_djangos(self):
        self.login(self.owner)
        self.speak("ms")
        response = self.client.post(reverse("outing_create"), {
            "title": "", "proposed_date": (timezone.localdate() - timedelta(days=2)).isoformat(),
            "visibility": "private",
        })
        self.assertContains(response, "Tarikh cadangan tidak boleh pada masa lalu.")
        self.assertContains(response, "Sila betulkan medan yang ditanda.")
        self.assertNotContains(response, "This field is required.")

    def test_short_password_message_fills_djangos_malay_gap(self):
        self.speak("ms")
        response = self.client.post(reverse("register"), {
            "username": "newbie", "email": "n@example.com", "password1": "x1y", "password2": "x1y",
        })
        self.assertContains(response, "Kata laluan ini terlalu pendek.")

    def test_flash_message(self):
        outing = self.make_outing(title="Picnic")
        self.login(self.owner)
        self.speak("zh-hans")
        response = self.client.post(reverse("outing_delete", args=[outing.public_id]), follow=True)
        self.assertContains(response, "“Picnic”已删除。")

    def test_vote_permission_and_ranking_errors(self):
        outing = self.make_outing(voting_mode=Outing.VOTE_RANKED)
        one = Activity.objects.create(outing=outing, name="A")
        two = Activity.objects.create(outing=outing, name="B")
        self.login(self.owner)
        self.speak("ms")
        response = self.client.post(
            reverse("rank_activities", args=[outing.public_id]),
            {f"rank-{one.id}": "1", f"rank-{two.id}": "1"}, follow=True,
        )
        self.assertContains(response, "Beri kedudukan berbeza kepada setiap pilihan.")

    def test_duplicate_activity(self):
        outing = self.make_outing()
        Activity.objects.create(outing=outing, name="Kayaking")
        self.login(self.owner)
        self.speak("zh-hans")
        response = self.client.post(reverse("activity_create", args=[outing.public_id]), {"name": "kayaking"})
        self.assertContains(response, "这次出游已经有人提议过该活动。")

    def test_chat_json_errors(self):
        outing = self.make_outing()
        self.login(self.owner)
        self.speak("ms")
        response = self.client.post(
            reverse("outing_chat_send", args=[outing.public_id]), {"body": " "}, headers={"accept": "application/json"}
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("Tulis sesuatu dahulu.", json.dumps(response.json(), ensure_ascii=False))

    def test_calendar_file(self):
        outing = self.make_outing(title="Picnic", location="Botanic Gardens", reminder_minutes=60)
        self.login(self.owner)
        self.speak("ms")
        text = self.client.get(reverse("outing_ics", args=[outing.public_id])).content.decode()
        unfolded = text.replace("\r\n ", "")
        self.assertIn("SUMMARY:Picnic", unfolded)
        self.assertIn("Dianjurkan oleh owner", unfolded)
        self.assertIn("Peringatan: Picnic", unfolded)
        for line in text.split("\r\n"):
            self.assertLessEqual(len(line.encode()), 75)

    def test_chinese_calendar_lines_fold_between_characters(self):
        outing = self.make_outing(title="周末一起去植物园野餐" * 6, location="植物园")
        with translation.override("zh-hans"):
            text = build_outing_ics(outing, url="https://example.com/x", host="example.com")
        raw = text.encode() if isinstance(text, str) else text
        for line in raw.split(b"\r\n"):
            self.assertLessEqual(len(line), 75)
            line.decode()  # raises if a character was cut in half


class LanguagePersistenceTests(LanguageMixin, MediaTestCase):
    def switch(self, code):
        return self.client.post(reverse("set_language"), {"language": code, "next": "/friends/"})

    def language(self, user):
        return Profile.objects.get(user=user).language

    def test_cookie_lasts_a_year_and_survives_navigation(self):
        response = self.switch("ms")
        cookie = response.cookies[LANG_COOKIE]
        self.assertEqual(int(cookie["max-age"]), 365 * 24 * 3600)
        self.assertEqual(cookie["samesite"], "Lax")
        self.login(self.owner)
        for name in ("outing_list", "friend_list", "outing_list"):
            self.assertIn('lang="ms"', self.page(name))

    def test_switching_saves_to_the_profile_only_when_signed_in(self):
        self.switch("ms")
        self.assertFalse(Profile.objects.exclude(language="").exists())
        self.login(self.owner)
        self.switch("zh-hans")
        self.assertEqual(self.language(self.owner), "zh-hans")
        self.switch("xx")
        self.assertEqual(self.language(self.owner), "zh-hans")

    def log_in(self):
        return self.client.post(reverse("login"), {"username": "owner", "password": PASSWORD})

    def test_login_on_a_new_device_brings_the_language_along(self):
        Profile.objects.filter(user=self.owner).update(language="ms")
        response = self.log_in()
        self.assertEqual(response.cookies[LANG_COOKIE].value, "ms")
        self.assertIn('lang="ms"', self.page("outing_list"))

    def test_login_never_overrides_a_choice_made_on_this_device(self):
        Profile.objects.filter(user=self.owner).update(language="ms")
        self.speak("zh-hans")
        self.log_in()
        self.assertIn('lang="zh-hans"', self.page("outing_list"))
        self.assertEqual(self.language(self.owner), "ms")

    def test_sign_up_remembers_the_language(self):
        self.speak("ms")
        self.client.post(reverse("register"), {
            "username": "newbie", "email": "n@example.com", "password1": "long-enough-77", "password2": "long-enough-77",
        })
        self.assertEqual(self.language(User.objects.get(username="newbie")), "ms")


class NotificationLanguageTests(LanguageMixin, MediaTestCase):
    def invite(self):
        outing = self.make_outing(title="Picnic")
        self.login(self.owner)
        self.speak("zh-hans")  # the actor's language must not leak to the reader
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse("invite_member", args=[outing.public_id]), {"username": "friend"})
        return Notification.objects.get(recipient=self.friend)

    def test_reader_sees_their_own_language(self):
        row = self.invite()
        self.assertEqual(row.message, "owner invited you to Picnic.")
        self.login(self.friend)
        for code, text in (
            ("en", "owner invited you to Picnic."), ("ms", "owner menjemput anda ke Picnic."),
            ("zh-hans", "owner 邀请你参加 Picnic。"),
        ):
            with self.subTest(code):
                self.speak(code)
                self.assertIn(text, self.page("notification_list"))

    @override_settings(NOTIFICATION_EMAILS_ENABLED=True, SITE_URL="https://circle.example")
    def test_email_uses_the_recipients_language(self):
        User.objects.filter(pk=self.friend.pk).update(email="f@example.com")
        Profile.objects.filter(user=self.friend).update(language="ms", email_notifications=True)
        self.invite()
        self.assertIn("owner menjemput anda ke Picnic.", mail.outbox[0].body)
        self.assertIn("owner menjemput anda ke Picnic.", mail.outbox[0].subject)
        self.assertIn("Anda boleh mematikan e-mel ini", mail.outbox[0].body)

    def test_password_reset_email(self):
        User.objects.filter(pk=self.friend.pk).update(email="f@example.com")
        self.speak("zh-hans")
        self.client.post(reverse("password_reset"), {"email": "f@example.com"})
        self.assertIn("密码", mail.outbox[0].subject)
        self.assertNotIn("\n", mail.outbox[0].subject)
        self.assertIn("你的用户名是：friend", mail.outbox[0].body)

    def test_terms_days_and_plurals(self):
        data = notice("%(outing)s is now %(status)s.", outing="Picnic", status=Term("Confirmed", lower=True))
        self.assertEqual(render_notice(data), "Picnic is now confirmed.")
        day = notice("Reminder: %(outing)s is on %(day)s.", outing="X", day=Day(datetime(2031, 3, 8).date(), "D j M"))
        many = notice_plural(
            "RSVPs for %(outing)s close tomorrow (%(day)s). %(n)s join request waiting for you.",
            "RSVPs for %(outing)s close tomorrow (%(day)s). %(n)s join requests waiting for you.",
            2, outing="X", day="D",
        )
        self.assertIn("2 join requests", render_notice(many))
        with translation.override("zh-hans"):
            self.assertIn("已确定", render_notice(data))
            self.assertIn("3月8日 星期六", render_notice(day))
            self.assertIn("2 个加入请求", render_notice(many))

    def test_plain_or_broken_payload_shows_the_stored_message(self):
        row = notify([self.friend], Notification.INVITED, "Plain words")[0]
        self.assertEqual(row.text, "Plain words")
        row.message_data = {"msgid": "%(gone)s", "params": {}}
        self.assertEqual(row.text, "Plain words")

    def test_percent_signs_in_names_are_safe(self):
        row = notify([self.friend], Notification.INVITED, notice("%(name)s asked to join %(outing)s.", name="100%s", outing="50% off"))[0]
        self.assertEqual(row.text, "100%s asked to join 50% off.")


class BackfillTests(MediaTestCase):
    def test_old_messages_become_translatable(self):
        outing = self.make_outing(title="Tea (with Sam).")
        known = Notification.objects.create(
            recipient=self.friend, kind="invited", outing=outing, message="owner invited you to Tea (with Sam).."
        )
        status = Notification.objects.create(
            recipient=self.friend, kind="status_changed", outing=outing, message="Tea (with Sam). is now confirmed."
        )
        odd = Notification.objects.create(recipient=self.friend, kind="invited", message="Something else")
        BACKFILL.backfill(apps, None)
        for row in (known, status, odd):
            row.refresh_from_db()
        self.assertEqual(known.message_data["params"], {"name": "owner", "outing": "Tea (with Sam)."})
        self.assertEqual(odd.message_data, {})
        with translation.override("ms"):
            self.assertEqual(known.text, "owner menjemput anda ke Tea (with Sam)..")
            self.assertIn("disahkan", status.text)
            self.assertEqual(odd.text, "Something else")

    def test_every_template_is_in_the_catalogs(self):
        for code in ("ms", "zh-hans"):
            with translation.override(code):
                for templates in BACKFILL.TEMPLATES.values():
                    for text in templates:
                        self.assertNotEqual(translation.gettext(text), text)


class ExtractorTests(SimpleTestCase):
    def test_python_calls(self):
        found = extract_python(
            'a = _("One")\nb = ngettext("%(n)s cat", "%(n)s cats", n)\nc = pgettext_lazy("ctx", "Show")\nd = _(variable)\n'
        )
        self.assertEqual(found, [(None, "One", None), (None, "%(n)s cat", "%(n)s cats"), ("ctx", "Show", None)])

    def test_formatting_before_translating_is_refused(self):
        for bad in ('_(f"Hi {name}")', '_("Hi %s" % name)', '_("Hi {}".format(name))'):
            with self.subTest(bad), self.assertRaises(ExtractionError):
                extract_python(bad)

    def test_template_tags(self):
        found = extract_template(
            '{% load i18n %}{% translate "It\'s" %}{{ d|date:_("M j") }}'
            "{% blocktranslate trimmed count n=x %}\n {{ n }} cat\n{% plural %}\n {{ n }} cats\n{% endblocktranslate %}"
        )
        self.assertCountEqual(
            found, [(None, "It's", None), (None, "M j", None), (None, "%(n)s cat", "%(n)s cats")]
        )


class JavaScriptStringsTests(LanguageMixin, MediaTestCase):
    def sources(self):
        base = settings.BASE_DIR
        files = [*(base / "outings" / "static" / "outings" / "js").glob("*.js"), *(base / "outings" / "templates").rglob("*.html")]
        return {path.name: path.read_text(encoding="utf-8") for path in files}

    def test_every_key_used_exists_and_every_key_is_used(self):
        text = "\n".join(self.sources().values())
        used = set(re.findall(r'olcText\("(\w+)"', text))
        shared = {key for base in re.findall(r'copyInstead\("(\w+)"\)', text) for key in (base, f"{base}_copied")}
        self.assertEqual(used | shared, set(JS_STRINGS))

    def test_page_carries_the_strings_safely(self):
        self.speak("ms")
        html = self.page("login")
        payload = re.search(r'<script id="olc-strings" type="application/json">(.*?)</script>', html, re.S)[1]
        self.assertNotIn("<", payload)
        self.assertEqual(json.loads(payload)["copied"], "Disalin!")
        self.assertLess(html.index("window.olcText ="), html.index("js/app.js"))

    def test_strings_follow_the_active_language(self):
        with translation.override("zh-hans"):
            self.assertEqual(js_strings()["geo_undo"], "撤销")


# --- pseudo-locale crawl ------------------------------------------------------------


def _mark(text, source=None):
    text = f"⟦{text}⟧"
    return mark_safe(text) if isinstance(source, SafeData) else text


@contextmanager
def pseudo_locale():
    """Every translation comes back in ⟦brackets⟧."""
    trans = translation._trans
    trans.gettext  # noqa: B018 - resolve the real backend before patching it
    trans.ngettext, trans.pgettext, trans.npgettext  # noqa: B018
    with (
        mock.patch.object(trans, "gettext", lambda m: _mark(m, m) if m else m),
        mock.patch.object(trans, "ngettext", lambda one, many, n: _mark(one if n == 1 else many, one)),
        mock.patch.object(trans, "pgettext", lambda c, m: _mark(m, m)),
        mock.patch.object(trans, "npgettext", lambda c, one, many, n: _mark(one if n == 1 else many, one)),
    ):
        yield


class VisibleText(HTMLParser):
    """Text and text attributes a person can see or hear."""

    ATTRIBUTES = {
        "aria-label", "title", "placeholder", "alt", "data-confirm", "data-busy-text", "data-copied-text",
    }
    SKIPPED = {"script", "style", "code", "noscript"}

    def __init__(self):
        super().__init__()
        self.body, self.attributes, self.skipping, self.depth = [], [], None, 0

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        self.attributes += [attrs[name] for name in self.ATTRIBUTES & set(attrs) if attrs[name]]
        if tag in self.SKIPPED and self.skipping is None:
            self.skipping = tag

    def handle_endtag(self, tag):
        if tag == self.skipping:
            self.skipping = None

    def handle_data(self, data):
        if self.skipping is None:
            self.body.append(data)


def untranslated(html):
    """Visible words outside ⟦brackets⟧, minus names people typed (and avatar initials) and brands."""
    parser = VisibleText()
    parser.feed(html)
    found = []
    for text in ["\n".join(parser.body), *parser.attributes]:
        previous = None
        while previous != text:
            previous, text = text, re.sub(r"⟦[^⟦⟧]*⟧", " ", text)
        text = re.sub(r"Our Little Circle|English|Bahasa Melayu|@?\b(owner|friend|stranger|OW|FR|ST)\b|\bben\b", " ", text)
        found += [line.strip() for line in text.splitlines() if re.search(r"[A-Za-z]{2,}", line)]
    return found


class PseudoLocaleCrawlTests(MediaTestCase):
    """User content is digits, so any Latin word outside brackets is a leak."""

    def setUp(self):
        yesterday = timezone.localdate() - timedelta(days=1)
        self.circle = Circle.objects.create(name="100", description="101", owner=self.owner)
        for user in (self.owner, self.friend):
            CircleMembership.objects.create(circle=self.circle, user=user)
        CircleIdea.objects.create(circle=self.circle, title="102", suggested_by=self.owner)
        CircleIdea.objects.create(circle=self.circle, title="103", done_at=timezone.now())
        CircleInvitation.objects.create(circle=self.circle, user=self.stranger, invited_by=self.owner)
        Friendship.objects.create(from_user=self.owner, to_user=self.friend, status=Friendship.ACCEPTED)
        Friendship.objects.create(from_user=self.stranger, to_user=self.owner)
        self.outings = {}
        for mode in (Outing.VOTE_SINGLE, Outing.VOTE_MULTIPLE, Outing.VOTE_RANKED):
            outing = self.make_outing(
                title="200", description="201", visibility=Outing.PUBLIC, voting_mode=mode, circle=self.circle,
                location="1.3521, 103.8198", latitude="1.3521", longitude="103.8198", reminder_minutes=60,
                start_time=datetime(2031, 1, 1, 18, 30).time(), rsvp_deadline=future(1),
            )
            outing.invited_members.add(self.friend)
            activity = Activity.objects.create(outing=outing, name="300", suggested_by=self.friend)
            ActivityComment.objects.create(activity=activity, author=self.friend, body="301")
            OutingMessage.objects.create(outing=outing, author=self.friend, body="302")
            self.outings[mode] = outing
        self.requested = self.outings[Outing.VOTE_SINGLE]
        JoinRequest.objects.create(outing=self.requested, user=self.stranger)
        self.private = self.make_outing(title="202")
        self.past = self.make_outing(title="203", visibility=Outing.PUBLIC, proposed_date=yesterday, circle=self.circle)
        self.archived = self.make_outing(
            title="204", visibility=Outing.PUBLIC, proposed_date=yesterday, archived_at=timezone.now(),
        )
        self.closed = self.make_outing(title="205", visibility=Outing.PUBLIC, rsvp_deadline=yesterday)
        self.full = self.make_outing(title="206", visibility=Outing.PUBLIC, max_participants=2, circle=self.circle)
        JoinRequest.objects.create(outing=self.past, user=self.stranger)
        self.full.invited_members.add(self.friend)
        JoinRequest.objects.create(outing=self.full, user=self.stranger)
        for outing in (self.past, self.archived):
            outing.invited_members.add(self.friend)
            OutingImage.objects.create(outing=outing, image="outing_images/1/1.png", alt_text="303", uploaded_by=self.friend)
            OutingImage.objects.create(outing=outing, image="outing_images/1/2.png")
        notify([self.owner, self.friend], Notification.INVITED, notice("%(name)s asked to join %(outing)s.", name="1", outing="2"))

    def crawl(self, paths, status=200):
        with pseudo_locale():
            for path in paths:
                with self.subTest(path=path, user=self.client.session.get("_auth_user_id")):
                    response = self.client.get(path)
                    self.assertEqual(response.status_code, status)
                    self.assertEqual(untranslated(response.content.decode()), [])

    def detail_pages(self):
        everything = [*self.outings.values(), self.past, self.archived, self.closed, self.full]
        return [outing.get_absolute_url() for outing in everything]

    LIST = ["/", "/?q=203", "/?visibility=private", "/?q=zzz", "/map/"]

    def test_signed_out(self):
        self.crawl([*self.LIST, *self.detail_pages(), *(reverse(name) for name in (
            "login", "register", "password_reset", "password_reset_done", "password_reset_complete",
        )), reverse("password_reset_confirm", args=["x", "y"])])

    def test_owner(self):
        self.login(self.owner)
        inner = ("outing_update", "invite_member", "join_request_list", "activity_create", "outing_plan_next")
        circle = ("circle_detail", "circle_update", "circle_add_members", "circle_outing_create")
        self.crawl([
            *self.LIST, "/?visibility=mine", "/?visibility=mine&when=past", "/?visibility=mine&q=zzz",
            "/?visibility=mine&show=archived", "/?visibility=mine&status=completed",
            *self.detail_pages(), self.private.get_absolute_url(),
            *(reverse(name, args=[self.requested.public_id]) for name in inner),
            *(reverse(name, args=[self.full.public_id]) for name in inner),
            *(reverse(name, args=[self.past.public_id]) for name in inner),
            *(reverse(name, args=[self.circle.public_id]) for name in circle),
            *(reverse(name) for name in (
                "outing_create", "circle_list", "circle_create", "friend_list", "notification_list", "profile_edit",
            )),
            "/friends/?q=str", "/friends/?q=zzz", "/friends/?q=z",
            reverse("profile_detail", args=["owner"]), reverse("profile_detail", args=["friend"]),
            reverse("profile_detail", args=["stranger"]),
        ])

    def test_participant_and_stranger(self):
        for user in (self.friend, self.stranger):
            self.login(user)
            self.crawl([*self.LIST, "/?visibility=mine", "/?visibility=mine&when=past", *self.detail_pages(), "/circles/", "/friends/", reverse("profile_detail", args=["owner"])])

    def test_not_found(self):
        self.login(self.owner)
        self.crawl(["/nope/"], status=404)

    def test_form_errors(self):
        self.login(self.owner)
        posts = [
            (reverse("outing_create"), {"title": "", "proposed_date": "2001-01-01", "end_date": "2000-01-01",
                                        "rsvp_deadline": "2000-01-01", "location": "ftp://x"}),
            (reverse("activity_create", args=[self.private.public_id]), {"name": ""}),
            (reverse("invite_member", args=[self.private.public_id]), {"username": "nobody"}),
            (reverse("profile_edit"), {"email": "not-an-email"}),
            (reverse("circle_create"), {"name": ""}),
        ]
        with pseudo_locale():
            for path, data in posts:
                with self.subTest(path):
                    response = self.client.post(path, data)
                    self.assertEqual(response.status_code, 200)
                    self.assertTrue(response.context["form"].errors)
                    self.assertEqual(untranslated(response.content.decode()), [])

    def test_detector_catches_a_hardcoded_string(self):
        self.assertEqual(untranslated('<p>⟦Fine ⟦12⟧⟧ Oops</p><a title="Bad title"></a>'), ["Oops", "Bad title"])
