"""Outing chat polish: older pages, deletion sync, rate limit, unread tracking."""

from datetime import timedelta
from unittest import mock

from django.urls import reverse
from django.utils import timezone

from outings import chat
from outings.models import (
    Circle,
    CircleMembership,
    JoinRequest,
    Outing,
    OutingChatRead,
    OutingMessage,
)

from .helpers import MediaTestCase

JSON = {"HTTP_ACCEPT": "application/json"}


class ChatPolishTestCase(MediaTestCase):
    def setUp(self):
        self.outing = self.make_outing(title="Picnic")
        self.outing.invited_members.add(self.friend)

    def messages_url(self, outing=None):
        return reverse("outing_chat_messages", args=[(outing or self.outing).public_id])

    def send_url(self):
        return reverse("outing_chat_send", args=[self.outing.public_id])

    def say(self, author, body="hi", outing=None, created_at=None):
        message = OutingMessage.objects.create(
            outing=outing or self.outing, author=author, body=body
        )
        if created_at:
            OutingMessage.objects.filter(pk=message.pk).update(created_at=created_at)
        return message

    def get(self, **params):
        return self.client.get(self.messages_url(), params, **JSON)

    def bulk(self, count, author=None):
        OutingMessage.objects.bulk_create(
            OutingMessage(outing=self.outing, author=author or self.owner, body=f"m{i}")
            for i in range(count)
        )
        return list(OutingMessage.objects.order_by("id").values_list("id", flat=True))


class OlderMessagesTests(ChatPolishTestCase):
    def setUp(self):
        super().setUp()
        self.login(self.friend)

    def test_before_returns_the_page_just_older(self):
        ids = self.bulk(chat.CHAT_PAGE_SIZE * 2 + 5)
        latest = self.get().json()
        self.assertTrue(latest["has_older"])
        first_shown = latest["messages"][0]["id"]
        self.assertEqual(latest["first_id"], first_shown)

        older = self.get(before=first_shown).json()
        expected = ids[-2 * chat.CHAT_PAGE_SIZE:-chat.CHAT_PAGE_SIZE]
        self.assertEqual([m["id"] for m in older["messages"]], expected)
        self.assertTrue(older["has_older"])
        self.assertFalse(older["has_more"])

        oldest = self.get(before=older["first_id"]).json()
        self.assertEqual([m["id"] for m in oldest["messages"]], ids[:5])
        self.assertFalse(oldest["has_older"])

    def test_before_the_first_message_is_empty(self):
        first = self.say(self.owner)
        data = self.get(before=first.pk).json()
        self.assertEqual(data["messages"], [])
        self.assertFalse(data["has_older"])
        self.assertIsNone(data["first_id"])

    def test_before_and_after_together_is_400(self):
        response = self.get(before=5, after=1)
        self.assertEqual(response.status_code, 400)
        self.assertIn("either", response.json()["error"])

    def test_bad_before_or_oldest_is_400(self):
        for params in ({"before": "x"}, {"before": "-3"}, {"oldest": "y"}):
            response = self.get(**params)
            self.assertEqual(response.status_code, 400, params)
            self.assertIn("must be a message id", response.json()["error"])

    def test_before_does_not_move_the_read_cursor(self):
        ids = self.bulk(3)
        self.get(before=ids[-1])
        self.assertFalse(OutingChatRead.objects.filter(user=self.friend).exists())

    def test_load_older_control_rendered_when_there_are_older_messages(self):
        self.bulk(chat.CHAT_PAGE_SIZE + 1)
        response = self.client.get(self.outing.get_absolute_url())
        self.assertContains(response, "data-chat-older")
        self.assertContains(response, "Load older messages")

    def test_no_load_older_control_for_short_chats(self):
        self.bulk(3)
        self.assertNotContains(self.client.get(self.outing.get_absolute_url()), "data-chat-older")

    def test_non_participant_cannot_page_back(self):
        ids = self.bulk(3)
        self.login(self.stranger)
        self.assertEqual(self.get(before=ids[-1]).status_code, 404)


class DeletionSyncTests(ChatPolishTestCase):
    def setUp(self):
        super().setUp()
        self.login(self.friend)

    def test_live_ids_only_when_asked(self):
        self.say(self.owner)
        self.assertNotIn("live_ids", self.get(after=0).json())

    def test_live_ids_list_existing_messages_from_oldest(self):
        a, b, c = (self.say(self.owner, body) for body in "abc")
        data = self.get(after=c.pk, oldest=b.pk).json()
        self.assertEqual(data["live_ids"], [b.pk, c.pk])
        self.assertEqual(data["live_from"], b.pk)

    def test_deleted_message_disappears_from_live_ids(self):
        a = self.say(self.owner, "keep")
        b = self.say(self.friend, "drop")
        c = self.say(self.owner, "keep too")
        self.client.post(
            reverse("outing_chat_delete", args=[self.outing.public_id, b.pk]), **JSON
        )
        data = self.get(after=c.pk, oldest=a.pk).json()
        self.assertEqual(data["live_ids"], [a.pk, c.pk])
        self.assertEqual(data["last_id"], c.pk)

    def test_deleted_oldest_message_still_covered(self):
        a = self.say(self.friend)
        b = self.say(self.owner)
        a_id = a.pk
        a.delete()
        data = self.get(after=b.pk, oldest=a_id).json()
        self.assertEqual(data["live_ids"], [b.pk])
        self.assertEqual(data["live_from"], a_id)

    def test_live_ids_are_capped_to_the_newest(self):
        ids = self.bulk(12)
        with mock.patch.object(chat, "LIVE_IDS_LIMIT", 5):
            data = self.get(after=ids[-1], oldest=ids[0]).json()
        self.assertEqual(data["live_ids"], ids[-5:])
        self.assertEqual(data["live_from"], ids[-5])

    def test_live_ids_ignore_other_outings(self):
        other = self.make_outing(title="Other")
        self.say(self.owner, outing=other)
        mine = self.say(self.owner)
        data = self.get(after=mine.pk, oldest=1).json()
        self.assertEqual(data["live_ids"], [mine.pk])


class RateLimitTests(ChatPolishTestCase):
    def setUp(self):
        super().setUp()
        self.login(self.friend)

    def fill_window(self, seconds_ago=5, outing=None):
        now = timezone.now()
        for _ in range(chat.RATE_LIMIT_MESSAGES):
            self.say(self.friend, outing=outing, created_at=now - timedelta(seconds=seconds_ago))

    def test_under_the_limit_sends(self):
        for _ in range(chat.RATE_LIMIT_MESSAGES - 1):
            self.say(self.friend)
        response = self.client.post(self.send_url(), {"body": "one more"}, **JSON)
        self.assertEqual(response.status_code, 201)

    def test_over_the_limit_is_429_with_retry_after(self):
        self.fill_window(seconds_ago=5)
        response = self.client.post(self.send_url(), {"body": "too fast"}, **JSON)
        self.assertEqual(response.status_code, 429)
        data = response.json()
        self.assertIn("sending messages quickly", data["error"])
        self.assertEqual(data["retry_after"], chat.RATE_LIMIT_WINDOW_SECONDS - 5)
        self.assertEqual(response["Retry-After"], str(data["retry_after"]))
        self.assertEqual(response["Cache-Control"], "private, no-store")
        self.assertFalse(OutingMessage.objects.filter(body="too fast").exists())

    def test_form_fallback_redirects_with_error(self):
        self.fill_window()
        response = self.client.post(self.send_url(), {"body": "too fast"}, follow=True)
        self.assertRedirects(response, self.outing.get_absolute_url() + "#chat")
        self.assertIn("sending messages quickly", " ".join(str(m) for m in response.context["messages"]))
        self.assertFalse(OutingMessage.objects.filter(body="too fast").exists())

    def test_limit_counts_across_outings(self):
        other = self.make_outing(title="Other")
        other.invited_members.add(self.friend)
        self.fill_window(outing=other)
        response = self.client.post(self.send_url(), {"body": "here"}, **JSON)
        self.assertEqual(response.status_code, 429)

    def test_window_expires(self):
        self.fill_window(seconds_ago=chat.RATE_LIMIT_WINDOW_SECONDS + 1)
        response = self.client.post(self.send_url(), {"body": "later"}, **JSON)
        self.assertEqual(response.status_code, 201)

    def test_limit_is_per_user(self):
        self.fill_window()
        self.login(self.owner)
        response = self.client.post(self.send_url(), {"body": "organizer"}, **JSON)
        self.assertEqual(response.status_code, 201)

    def test_seconds_until_can_send(self):
        self.assertEqual(chat.seconds_until_can_send(self.friend), 0)
        self.fill_window(seconds_ago=20)
        self.assertEqual(chat.seconds_until_can_send(self.friend), chat.RATE_LIMIT_WINDOW_SECONDS - 20)


class UnreadTrackingTests(ChatPolishTestCase):
    def read_id(self, user=None):
        row = OutingChatRead.objects.filter(outing=self.outing, user=user or self.friend).first()
        return row.last_read_id if row else None

    def test_opening_the_outing_marks_chat_read_and_shows_count_once(self):
        self.say(self.owner, "one")
        last = self.say(self.owner, "two")
        self.say(self.friend, "my own")  # own messages never count
        self.login(self.friend)
        response = self.client.get(self.outing.get_absolute_url())
        self.assertContains(response, 'data-testid="chat-unread"')
        self.assertContains(response, "2 new since your last visit")
        self.assertGreaterEqual(self.read_id(), last.pk)
        response = self.client.get(self.outing.get_absolute_url())
        self.assertNotContains(response, 'data-testid="chat-unread"')

    def test_after_poll_moves_cursor_forward_only(self):
        a = self.say(self.owner)
        b = self.say(self.owner)
        self.login(self.friend)
        self.get(after=0)
        self.assertEqual(self.read_id(), b.pk)
        self.get(after=a.pk)  # older cursor: no change backwards
        self.assertEqual(self.read_id(), b.pk)
        self.assertEqual(OutingChatRead.objects.count(), 1)

    def test_idle_poll_does_not_write(self):
        b = self.say(self.owner)
        self.login(self.friend)
        self.get(after=0)
        row = OutingChatRead.objects.get()
        stamp = row.updated_at
        self.get(after=b.pk)
        row.refresh_from_db()
        self.assertEqual(row.updated_at, stamp)

    def test_unread_badge_on_outing_list_cards(self):
        self.say(self.owner, "news")
        self.say(self.owner, "more news")
        self.login(self.friend)
        response = self.client.get(reverse("outing_list"))
        self.assertContains(response, 'data-testid="unread-chat-badge"')
        self.assertContains(response, "2 new messages")
        self.client.get(self.outing.get_absolute_url())
        self.assertNotContains(self.client.get(reverse("outing_list")), 'data-testid="unread-chat-badge"')

    def test_no_badge_for_non_participants(self):
        self.outing.visibility = Outing.PUBLIC
        self.outing.save()
        self.say(self.owner, "members only")
        JoinRequest.objects.create(outing=self.outing, user=self.stranger)
        self.login(self.stranger)
        response = self.client.get(reverse("outing_list"))
        self.assertContains(response, "Picnic")
        self.assertNotContains(response, 'data-testid="unread-chat-badge"')
        self.client.logout()
        self.assertNotContains(self.client.get(reverse("outing_list")), 'data-testid="unread-chat-badge"')

    def test_annotation_counts_for_approved_members_and_owner(self):
        self.outing.visibility = Outing.PUBLIC
        self.outing.save()
        JoinRequest.objects.create(outing=self.outing, user=self.stranger, status=JoinRequest.APPROVED)
        self.say(self.friend, "from friend")
        counts = {}
        for user in (self.owner, self.stranger, self.friend):
            qs = chat.annotate_unread_chat(Outing.objects.filter(pk=self.outing.pk), user)
            counts[user.username] = qs.get().unread_chat_count
        self.assertEqual(counts, {"owner": 1, "stranger": 1, "friend": 0})

    def test_unread_badge_on_circle_outing_rows(self):
        circle = Circle.objects.create(name="Picnickers", owner=self.owner)
        for user in (self.owner, self.friend):
            CircleMembership.objects.create(circle=circle, user=user)
        self.outing.circle = circle
        self.outing.save()
        self.say(self.owner, "see you there")
        self.login(self.friend)
        response = self.client.get(circle.get_absolute_url())
        self.assertContains(response, 'data-testid="unread-chat-badge"')

    def test_reads_cascade_with_outing(self):
        self.say(self.owner)
        self.login(self.friend)
        self.client.get(self.outing.get_absolute_url())
        self.assertTrue(OutingChatRead.objects.exists())
        self.outing.delete()
        self.assertFalse(OutingChatRead.objects.exists())

    def test_non_participant_poll_does_not_create_cursor(self):
        self.say(self.owner)
        self.login(self.stranger)
        self.assertEqual(self.get(after=0).status_code, 404)
        self.assertFalse(OutingChatRead.objects.exists())
