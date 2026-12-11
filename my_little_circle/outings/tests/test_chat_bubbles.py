"""Outing chat messaging layout: your bubbles on the right, everyone else's on the left."""

import re
from pathlib import Path

from django.conf import settings
from django.urls import reverse

from outings.models import JoinRequest, OutingMessage

from .helpers import MediaTestCase

JSON = {"HTTP_ACCEPT": "application/json"}
CSS = Path(settings.BASE_DIR, "outings", "static", "outings", "css", "app.css")


def message_item(html, message):
    """The <li> markup for one message, from a page or a JSON html fragment."""
    match = re.search(
        rf'<li class="(?P<cls>[^"]*)" id="chat-message-{message.id}"[^>]*>(?P<body>.*?)</li>',
        html,
        re.S,
    )
    assert match, f"message {message.id} not rendered"
    return match.group("cls").split(), match.group("body")


class ChatBubbleTestCase(MediaTestCase):
    def setUp(self):
        self.outing = self.make_outing(title="Picnic")
        self.outing.invited_members.add(self.friend)
        self.from_owner = OutingMessage.objects.create(outing=self.outing, author=self.owner, body="Bring snacks")
        self.from_friend = OutingMessage.objects.create(outing=self.outing, author=self.friend, body="On it")

    def page(self, user):
        self.login(user)
        return self.client.get(self.outing.get_absolute_url()).content.decode()

    def poll_html(self, user):
        self.login(user)
        url = reverse("outing_chat_messages", args=[self.outing.public_id])
        payload = self.client.get(url, **JSON).json()
        return "".join(m["html"] for m in payload["messages"])


class AlignmentTests(ChatBubbleTestCase):
    def test_own_message_is_marked_mine_and_others_are_not(self):
        html = self.page(self.friend)
        mine_cls, _ = message_item(html, self.from_friend)
        theirs_cls, _ = message_item(html, self.from_owner)
        self.assertIn("is-mine", mine_cls)
        self.assertNotIn("is-mine", theirs_cls)

    def test_others_show_avatar_and_linked_name(self):
        _, body = message_item(self.page(self.friend), self.from_owner)
        self.assertIn('class="avatar', body)
        self.assertIn(reverse("profile_detail", args=[self.owner.username]), body)
        self.assertIn('class="chat-author', body)

    def test_own_message_has_no_avatar_or_profile_link_but_a_hidden_you(self):
        _, body = message_item(self.page(self.friend), self.from_friend)
        self.assertNotIn('class="avatar', body)
        self.assertNotIn(reverse("profile_detail", args=[self.friend.username]), body)
        self.assertIn('<span class="visually-hidden">You</span>', body)

    def test_bubble_and_timestamp_stay_in_every_message(self):
        html = self.page(self.friend)
        for message in (self.from_owner, self.from_friend):
            _, body = message_item(html, message)
            self.assertIn('class="chat-body"', body)
            self.assertIn("<time datetime=", body)

    def test_alignment_follows_the_viewer_not_the_author(self):
        owner_view = self.page(self.owner)
        self.assertIn("is-mine", message_item(owner_view, self.from_owner)[0])
        self.assertNotIn("is-mine", message_item(owner_view, self.from_friend)[0])

    def test_json_fragments_use_the_same_layout_for_the_requester(self):
        html = self.poll_html(self.friend)
        self.assertIn("is-mine", message_item(html, self.from_friend)[0])
        cls, body = message_item(html, self.from_owner)
        self.assertNotIn("is-mine", cls)
        self.assertIn('class="avatar', body)

    def test_approved_member_sees_their_own_bubble_on_the_right(self):
        self.outing.visibility = self.outing.PUBLIC
        self.outing.save()
        JoinRequest.objects.create(outing=self.outing, user=self.stranger, status=JoinRequest.APPROVED)
        said = OutingMessage.objects.create(outing=self.outing, author=self.stranger, body="Hello all")
        html = self.page(self.stranger)
        self.assertIn("is-mine", message_item(html, said)[0])
        self.assertNotIn("is-mine", message_item(html, self.from_owner)[0])

    def test_body_is_still_escaped_inside_the_bubble(self):
        evil = OutingMessage.objects.create(outing=self.outing, author=self.owner, body="<b>hi</b>\nthere")
        _, body = message_item(self.page(self.friend), evil)
        self.assertIn("&lt;b&gt;hi&lt;/b&gt;<br>there", body)


class DeleteControlTests(ChatBubbleTestCase):
    def test_author_can_delete_own_bubble_only(self):
        html = self.page(self.friend)
        self.assertIn("data-chat-delete", message_item(html, self.from_friend)[1])
        self.assertNotIn("data-chat-delete", message_item(html, self.from_owner)[1])

    def test_organizer_can_delete_every_bubble(self):
        html = self.page(self.owner)
        for message in (self.from_owner, self.from_friend):
            self.assertIn("data-chat-delete", message_item(html, message)[1])


class BubbleTranslationTests(ChatBubbleTestCase):
    def test_controls_follow_the_active_language(self):
        self.client.cookies[settings.LANGUAGE_COOKIE_NAME] = "ms"
        _, body = message_item(self.page(self.friend), self.from_friend)
        self.assertIn('aria-label="Padam mesej ini"', body)
        self.assertIn('<span class="visually-hidden">Anda</span>', body)

    def test_json_fragments_are_translated_too(self):
        self.client.cookies[settings.LANGUAGE_COOKIE_NAME] = "zh-hans"
        html = self.poll_html(self.friend)
        self.assertIn("删除这条消息", message_item(html, self.from_friend)[1])


class BubbleStylesheetTests(MediaTestCase):
    """Guards the layout contract in app.css (no divider rules, right-aligned mine)."""

    def setUp(self):
        self.css = CSS.read_text(encoding="utf-8")

    def rule(self, selector):
        match = re.search(re.escape(selector) + r"\s*\{([^}]*)\}", self.css)
        self.assertIsNotNone(match, selector)
        return match.group(1)

    def test_rows_are_spaced_not_ruled(self):
        row = self.rule(".chat-message")
        self.assertNotIn("border-top", row)
        self.assertIn("margin-top", row)

    def test_mine_aligns_right_with_lichen_tint(self):
        self.assertIn("justify-content: flex-end", self.rule(".chat-message.is-mine"))
        self.assertIn("align-items: flex-end", self.rule(".chat-message.is-mine .chat-stack"))
        self.assertIn("var(--olc-brand-soft)", self.rule(".chat-message.is-mine .chat-body"))

    def test_bubbles_are_width_capped(self):
        self.assertIn("max-width", self.rule(".chat-stack"))
