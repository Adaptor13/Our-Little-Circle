"""Participant-only outing chat: access (404s), polling cursor, send, delete."""

import uuid

from django.urls import reverse
from django.utils import timezone

from outings.chat import CHAT_PAGE_SIZE
from outings.models import JoinRequest, Notification, Outing, OutingMessage

from .helpers import MediaTestCase

JSON = {"HTTP_ACCEPT": "application/json"}


class ChatTestCase(MediaTestCase):
    def setUp(self):
        self.outing = self.make_outing(title="Picnic", visibility=Outing.PRIVATE)
        self.outing.invited_members.add(self.friend)

    def messages_url(self, outing=None):
        return reverse("outing_chat_messages", args=[(outing or self.outing).public_id])

    def send_url(self, outing=None):
        return reverse("outing_chat_send", args=[(outing or self.outing).public_id])

    def delete_url(self, message, outing=None):
        return reverse(
            "outing_chat_delete", args=[(outing or self.outing).public_id, message.pk]
        )

    def say(self, author, body, outing=None):
        return OutingMessage.objects.create(outing=outing or self.outing, author=author, body=body)

    def poll(self, after=None, outing=None):
        params = {} if after is None else {"after": after}
        return self.client.get(self.messages_url(outing), params, **JSON)


class ChatModelTests(ChatTestCase):
    def test_messages_are_ordered_oldest_first(self):
        first = self.say(self.owner, "one")
        second = self.say(self.friend, "two")
        self.assertEqual(list(self.outing.chat_messages.all()), [first, second])

    def test_body_max_length(self):
        field = OutingMessage._meta.get_field("body")
        self.assertEqual(field.max_length, OutingMessage.MAX_LENGTH)

    def test_deleting_the_outing_deletes_its_chat(self):
        self.say(self.owner, "Bring a blanket")
        other = self.make_outing(title="Other")
        kept = self.say(self.owner, "Different outing", outing=other)
        self.login(self.owner)
        self.client.post(reverse("outing_delete", args=[self.outing.public_id]))
        self.assertEqual(list(OutingMessage.objects.all()), [kept])

    def test_deleting_the_author_deletes_their_messages(self):
        self.say(self.friend, "bye")
        self.friend.delete()
        self.assertFalse(OutingMessage.objects.exists())


class ChatAccessTests(ChatTestCase):
    """Only plannable_by(user) may read, poll, post or delete: others get 404."""

    def assert_all_404(self):
        message = self.say(self.owner, "secret plan")
        self.assertEqual(self.poll().status_code, 404)
        self.assertEqual(self.poll(after=0).status_code, 404)
        self.assertEqual(self.client.post(self.send_url(), {"body": "hi"}).status_code, 404)
        self.assertEqual(self.client.post(self.send_url(), {"body": "hi"}, **JSON).status_code, 404)
        self.assertEqual(self.client.post(self.delete_url(message)).status_code, 404)
        self.assertEqual(list(OutingMessage.objects.values_list("body", flat=True)), ["secret plan"])

    def test_anonymous_gets_404_not_login_redirect(self):
        self.assert_all_404()

    def test_stranger_on_private_outing_gets_404(self):
        self.login(self.stranger)
        self.assert_all_404()

    def test_non_participant_on_public_outing_gets_404(self):
        self.outing.visibility = Outing.PUBLIC
        self.outing.save()
        self.login(self.stranger)
        self.assert_all_404()

    def test_pending_or_rejected_requester_gets_404(self):
        self.outing.visibility = Outing.PUBLIC
        self.outing.save()
        request = JoinRequest.objects.create(outing=self.outing, user=self.stranger)
        self.login(self.stranger)
        self.assert_all_404()
        request.status = JoinRequest.REJECTED
        request.save()
        OutingMessage.objects.all().delete()
        self.assert_all_404()

    def test_approved_member_of_outing_turned_private_is_locked_out(self):
        self.outing.visibility = Outing.PUBLIC
        self.outing.save()
        JoinRequest.objects.create(
            outing=self.outing, user=self.stranger, status=JoinRequest.APPROVED
        )
        self.login(self.stranger)
        self.assertEqual(self.poll().status_code, 200)
        self.outing.visibility = Outing.PRIVATE
        self.outing.save()
        self.assert_all_404()

    def test_removed_member_loses_access(self):
        self.login(self.owner)
        self.client.post(
            reverse("remove_member", args=[self.outing.public_id, self.friend.pk])
        )
        self.login(self.friend)
        self.assert_all_404()

    def test_unknown_outing_404(self):
        self.login(self.owner)
        url = reverse("outing_chat_messages", args=[uuid.uuid4()])
        self.assertEqual(self.client.get(url, **JSON).status_code, 404)

    def test_participants_get_200(self):
        self.outing.visibility = Outing.PUBLIC
        self.outing.save()
        JoinRequest.objects.create(
            outing=self.outing, user=self.stranger, status=JoinRequest.APPROVED
        )
        for user in (self.owner, self.friend, self.stranger):
            self.login(user)
            self.assertEqual(self.poll().status_code, 200, user.username)

    def test_message_from_another_outing_cannot_be_deleted_through_this_one(self):
        other = self.make_outing(title="Other", owner=self.stranger)
        foreign = self.say(self.stranger, "not yours", outing=other)
        self.login(self.owner)
        response = self.client.post(self.delete_url(foreign))
        self.assertEqual(response.status_code, 404)
        self.assertTrue(OutingMessage.objects.filter(pk=foreign.pk).exists())

    def test_wrong_methods_rejected(self):
        self.login(self.friend)
        self.assertEqual(self.client.post(self.messages_url()).status_code, 405)
        self.assertEqual(self.client.get(self.send_url()).status_code, 405)


class ChatPollingTests(ChatTestCase):
    def setUp(self):
        super().setUp()
        self.login(self.friend)

    def test_initial_poll_returns_latest_messages_oldest_first(self):
        first = self.say(self.owner, "Meet at the gate")
        second = self.say(self.friend, "On my way")
        response = self.poll()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/json")
        self.assertEqual(response["Cache-Control"], "private, no-store")
        data = response.json()
        self.assertEqual([m["id"] for m in data["messages"]], [first.pk, second.pk])
        self.assertEqual(data["last_id"], second.pk)
        self.assertFalse(data["has_more"])
        self.assertFalse(data["has_older"])
        self.assertTrue(data["can_post"])
        self.assertEqual(data["poll_seconds"], 25)

    def test_message_payload_fields(self):
        message = self.say(self.owner, "Parked outside")
        self.owner.profile.display_name = "Olive"
        self.owner.profile.save()
        payload = self.poll().json()["messages"][0]
        self.assertEqual(payload["author"], "owner")
        self.assertEqual(payload["author_name"], "Olive")
        self.assertEqual(payload["body"], "Parked outside")
        self.assertFalse(payload["is_mine"])
        self.assertFalse(payload["can_delete"])
        self.assertIn(f'data-message-id="{message.pk}"', payload["html"])
        self.assertIn("Olive", payload["html"])
        self.assertEqual(
            payload["created_at"], timezone.localtime(message.created_at).isoformat()
        )

    def test_after_cursor_returns_only_newer_messages(self):
        old = self.say(self.owner, "old")
        new = self.say(self.owner, "new")
        newer = self.say(self.friend, "newer")
        data = self.poll(after=old.pk).json()
        self.assertEqual([m["id"] for m in data["messages"]], [new.pk, newer.pk])
        self.assertEqual(data["last_id"], newer.pk)
        self.assertIsNone(data["has_older"])

    def test_after_latest_returns_nothing_and_keeps_cursor(self):
        last = self.say(self.owner, "hi")
        data = self.poll(after=last.pk).json()
        self.assertEqual(data["messages"], [])
        self.assertEqual(data["last_id"], last.pk)

    def test_empty_chat(self):
        data = self.poll().json()
        self.assertEqual(data["messages"], [])
        self.assertEqual(data["last_id"], 0)
        self.assertEqual(self.poll(after=0).json()["last_id"], 0)

    def test_cursor_ignores_other_outings(self):
        other = self.make_outing(title="Other")
        other.invited_members.add(self.friend)
        self.say(self.owner, "elsewhere", outing=other)
        mine = self.say(self.owner, "here")
        data = self.poll(after=0).json()
        self.assertEqual([m["id"] for m in data["messages"]], [mine.pk])

    def test_invalid_cursor_is_400(self):
        for bad in ("abc", "-1", "1.5"):
            response = self.poll(after=bad)
            self.assertEqual(response.status_code, 400, bad)
            self.assertIn("error", response.json())

    def test_blank_cursor_means_latest(self):
        self.say(self.owner, "hi")
        response = self.client.get(self.messages_url(), {"after": ""}, **JSON)
        self.assertEqual(len(response.json()["messages"]), 1)

    def test_pages_are_capped_and_flag_more(self):
        OutingMessage.objects.bulk_create(
            OutingMessage(outing=self.outing, author=self.owner, body=f"m{i}")
            for i in range(CHAT_PAGE_SIZE + 5)
        )
        ids = list(OutingMessage.objects.order_by("id").values_list("id", flat=True))

        latest = self.poll().json()
        self.assertEqual([m["id"] for m in latest["messages"]], ids[-CHAT_PAGE_SIZE:])
        self.assertTrue(latest["has_older"])

        first_page = self.poll(after=0).json()
        self.assertEqual([m["id"] for m in first_page["messages"]], ids[:CHAT_PAGE_SIZE])
        self.assertTrue(first_page["has_more"])
        rest = self.poll(after=first_page["last_id"]).json()
        self.assertEqual([m["id"] for m in rest["messages"]], ids[CHAT_PAGE_SIZE:])
        self.assertFalse(rest["has_more"])

    def test_html_is_escaped(self):
        self.say(self.owner, '<script>alert("x")</script>')
        payload = self.poll().json()["messages"][0]
        self.assertNotIn("<script>", payload["html"])
        self.assertIn("&lt;script&gt;", payload["html"])

    def test_archived_outing_is_readable_but_cannot_post(self):
        self.say(self.owner, "Thanks all")
        self.outing.archived_at = timezone.now()
        self.outing.save()
        data = self.poll().json()
        self.assertEqual(len(data["messages"]), 1)
        self.assertFalse(data["can_post"])


class ChatSendTests(ChatTestCase):
    def setUp(self):
        super().setUp()
        self.login(self.friend)

    def test_json_send_creates_message(self):
        response = self.client.post(self.send_url(), {"body": "  Running 10 mins late  "}, **JSON)
        self.assertEqual(response.status_code, 201)
        message = OutingMessage.objects.get()
        self.assertEqual(message.body, "Running 10 mins late")
        self.assertEqual(message.author, self.friend)
        self.assertEqual(message.outing, self.outing)
        payload = response.json()["message"]
        self.assertEqual(payload["id"], message.pk)
        self.assertTrue(payload["is_mine"])
        self.assertTrue(payload["can_delete"])
        self.assertIn("Delete this message", payload["html"])

    def test_form_fallback_redirects_to_chat_anchor(self):
        response = self.client.post(self.send_url(), {"body": "Parked outside"})
        self.assertRedirects(response, self.outing.get_absolute_url() + "#chat")
        self.assertEqual(OutingMessage.objects.get().body, "Parked outside")

    def test_sent_message_appears_on_the_page(self):
        self.client.post(self.send_url(), {"body": "Parked outside"})
        response = self.client.get(self.outing.get_absolute_url())
        self.assertContains(response, "Parked outside")

    def test_blank_message_rejected(self):
        response = self.client.post(self.send_url(), {"body": "   "}, **JSON)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"], "Write something first.")
        response = self.client.post(self.send_url(), {"body": ""}, follow=True)
        self.assertRedirects(response, self.outing.get_absolute_url() + "#chat")
        self.assertFalse(OutingMessage.objects.exists())

    def test_too_long_message_rejected(self):
        body = "x" * (OutingMessage.MAX_LENGTH + 1)
        response = self.client.post(self.send_url(), {"body": body}, **JSON)
        self.assertEqual(response.status_code, 400)
        self.assertIn("at most 1000", response.json()["error"])
        self.client.post(self.send_url(), {"body": "x" * OutingMessage.MAX_LENGTH}, **JSON)
        self.assertEqual(OutingMessage.objects.count(), 1)

    def test_archived_outing_rejects_send(self):
        self.outing.archived_at = timezone.now()
        self.outing.save()
        response = self.client.post(self.send_url(), {"body": "hi"}, **JSON)
        self.assertEqual(response.status_code, 409)
        self.assertIn("read-only", response.json()["error"])
        response = self.client.post(self.send_url(), {"body": "hi"})
        self.assertRedirects(response, self.outing.get_absolute_url() + "#chat")
        self.assertFalse(OutingMessage.objects.exists())

    def test_sending_does_not_create_notifications(self):
        self.client.post(self.send_url(), {"body": "hi"}, **JSON)
        self.assertFalse(Notification.objects.exists())

    def test_owner_and_approved_member_can_send(self):
        self.outing.visibility = Outing.PUBLIC
        self.outing.save()
        JoinRequest.objects.create(
            outing=self.outing, user=self.stranger, status=JoinRequest.APPROVED
        )
        for user in (self.owner, self.stranger):
            self.login(user)
            response = self.client.post(self.send_url(), {"body": f"from {user}"}, **JSON)
            self.assertEqual(response.status_code, 201)
        self.assertEqual(OutingMessage.objects.count(), 2)

    def test_sent_message_is_picked_up_by_others_polling(self):
        before = self.poll().json()["last_id"]
        self.client.post(self.send_url(), {"body": "On my way"}, **JSON)
        self.login(self.owner)
        data = self.poll(after=before).json()
        self.assertEqual([m["body"] for m in data["messages"]], ["On my way"])
        self.assertTrue(data["messages"][0]["can_delete"])  # organizer can moderate
        self.assertFalse(data["messages"][0]["is_mine"])


class ChatDeleteTests(ChatTestCase):
    def test_author_deletes_own_message(self):
        message = self.say(self.friend, "oops")
        self.login(self.friend)
        response = self.client.post(self.delete_url(message), **JSON)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"deleted": message.pk})
        self.assertFalse(OutingMessage.objects.exists())

    def test_organizer_deletes_anyones_message(self):
        message = self.say(self.friend, "off topic")
        self.login(self.owner)
        response = self.client.post(self.delete_url(message))
        self.assertRedirects(response, self.outing.get_absolute_url() + "#chat")
        self.assertFalse(OutingMessage.objects.exists())

    def test_other_participant_cannot_delete(self):
        self.outing.invited_members.add(self.stranger)
        message = self.say(self.friend, "mine")
        self.login(self.stranger)
        self.assertEqual(self.client.post(self.delete_url(message), **JSON).status_code, 404)
        self.assertTrue(OutingMessage.objects.filter(pk=message.pk).exists())

    def test_delete_needs_post(self):
        message = self.say(self.friend, "mine")
        self.login(self.friend)
        self.assertEqual(self.client.get(self.delete_url(message)).status_code, 405)

    def test_delete_works_on_archived_outing(self):
        message = self.say(self.friend, "mine")
        self.outing.archived_at = timezone.now()
        self.outing.save()
        self.login(self.friend)
        self.assertEqual(self.client.post(self.delete_url(message), **JSON).status_code, 200)
        self.assertFalse(OutingMessage.objects.exists())

    def test_deleted_message_is_gone_from_polls(self):
        keep = self.say(self.owner, "keep")
        drop = self.say(self.friend, "drop")
        self.login(self.friend)
        self.client.post(self.delete_url(drop), **JSON)
        data = self.poll(after=0).json()
        self.assertEqual([m["id"] for m in data["messages"]], [keep.pk])


class ChatCardTests(ChatTestCase):
    def detail(self):
        return self.client.get(self.outing.get_absolute_url())

    def test_participants_see_the_chat_card(self):
        self.say(self.owner, "Meet at noon")
        for user in (self.owner, self.friend):
            self.login(user)
            response = self.detail()
            self.assertContains(response, 'data-testid="outing-chat"')
            self.assertContains(response, "Outing chat")
            self.assertContains(response, "Meet at noon")
            self.assertContains(response, f'data-poll-url="{self.messages_url()}"')
            self.assertContains(response, f'action="{self.send_url()}"')
            self.assertContains(response, 'data-poll-seconds="25"')

    def test_last_id_is_rendered_for_the_poller(self):
        last = self.say(self.owner, "latest")
        self.login(self.friend)
        self.assertContains(self.detail(), f'data-last-id="{last.pk}"')

    def test_empty_state(self):
        self.login(self.friend)
        response = self.detail()
        self.assertContains(response, 'data-last-id="0"')
        self.assertContains(response, "No messages yet.")

    def test_non_participants_never_see_chat(self):
        self.outing.visibility = Outing.PUBLIC
        self.outing.save()
        self.say(self.owner, "members only")
        JoinRequest.objects.create(outing=self.outing, user=self.stranger)
        self.login(self.stranger)
        response = self.detail()
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'data-testid="outing-chat"')
        self.assertNotContains(response, "members only")
        self.client.logout()
        response = self.detail()
        self.assertNotContains(response, 'data-testid="outing-chat"')
        self.assertNotContains(response, "members only")

    def test_delete_buttons_only_for_author_or_organizer(self):
        self.outing.invited_members.add(self.stranger)
        mine = self.say(self.friend, "from friend")
        theirs = self.say(self.stranger, "from stranger")
        self.login(self.friend)
        response = self.detail()
        self.assertContains(response, self.delete_url(mine))
        self.assertNotContains(response, self.delete_url(theirs))
        self.login(self.owner)
        response = self.detail()
        self.assertContains(response, self.delete_url(mine))
        self.assertContains(response, self.delete_url(theirs))

    def test_archived_outing_shows_read_only_chat(self):
        self.say(self.owner, "Thanks all")
        self.outing.archived_at = timezone.now()
        self.outing.save()
        self.login(self.friend)
        response = self.detail()
        self.assertContains(response, "Thanks all")
        self.assertContains(response, 'data-testid="chat-readonly"')
        self.assertNotContains(response, f'action="{self.send_url()}"')

    def test_only_latest_page_rendered(self):
        OutingMessage.objects.bulk_create(
            OutingMessage(outing=self.outing, author=self.owner, body=f"msg-{i:03d}")
            for i in range(CHAT_PAGE_SIZE + 2)
        )
        self.login(self.friend)
        response = self.detail()
        self.assertNotContains(response, "msg-000")
        self.assertContains(response, f"msg-{CHAT_PAGE_SIZE + 1:03d}")
        self.assertContains(response, f"Showing the latest {CHAT_PAGE_SIZE} messages")

    def test_chat_page_never_uses_integer_outing_urls(self):
        self.say(self.owner, "hi")
        self.login(self.owner)
        html = self.detail().content.decode()
        self.assertNotIn(f"/{self.outing.pk}/chat", html)
        self.assertIn(f"/{self.outing.public_id}/chat/", html)
