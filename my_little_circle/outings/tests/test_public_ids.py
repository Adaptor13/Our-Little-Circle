"""Outings are addressed by a random UUID (public_id), never the integer pk,
and every outing endpoint refuses direct-URL access by people who may not
see or change the outing."""

import re
import uuid

from django.urls import reverse

from outings.forms import OutingForm
from outings.models import (
    Activity,
    ActivityComment,
    ActivityVote,
    JoinRequest,
    Notification,
    Outing,
    OutingImage,
    OutingMessage,
)

from .helpers import MediaTestCase, make_image

# Every route that takes an outing in its URL, with the extra integer args it
# needs ("image", "request", "member" are filled in per test) and its method.
OUTING_ROUTES = [
    ("outing_detail", (), "get"),
    ("outing_ics", (), "get"),
    ("outing_qr_svg", (), "get"),
    ("outing_qr_png", (), "get"),
    ("outing_update", (), "get"),
    ("outing_update", (), "post"),
    ("outing_delete", (), "post"),
    ("outing_memory_add", (), "post"),
    ("outing_memory_caption", ("image",), "post"),
    ("outing_memory_delete", ("image",), "post"),
    ("outing_set_status", (), "post"),
    ("outing_archive", (), "post"),
    ("outing_plan_next", (), "get"),
    ("outing_plan_next", (), "post"),
    ("activity_create", (), "get"),
    ("activity_create", (), "post"),
    ("rank_activities", (), "post"),
    ("join_outing", (), "post"),
    ("join_request_list", (), "get"),
    ("review_join_request", ("request",), "post"),
    ("invite_member", (), "get"),
    ("invite_member", (), "post"),
    ("remove_member", ("member",), "post"),
    ("outing_chat_messages", (), "get"),
    ("outing_chat_send", (), "post"),
    ("outing_chat_delete", ("message",), "post"),
]

# Chat endpoints answer anonymous visitors with 404 too (no login redirect).
ANONYMOUS_404_ROUTES = {
    "outing_ics", "outing_qr_svg", "outing_qr_png",
    "outing_chat_messages", "outing_chat_send", "outing_chat_delete",
}

# Data that would change something if a view accepted it.
MUTATING_POST = {
    "title": "Hijacked",
    "proposed_date": "2099-01-01",
    "status": Outing.CONFIRMED,
    "action": "approve",
    "name": "Sneaky activity",
    "username": "stranger",
    "body": "hello",
}


class PublicIdModelTests(MediaTestCase):
    def test_each_outing_gets_a_distinct_uuid(self):
        outings = [self.make_outing(title=f"O{i}") for i in range(5)]
        ids = [o.public_id for o in outings]
        self.assertTrue(all(isinstance(i, uuid.UUID) for i in ids))
        self.assertEqual(len(set(ids)), 5)
        self.assertTrue(all(i.version == 4 for i in ids))

    def test_public_id_is_stable_and_not_editable(self):
        outing = self.make_outing()
        original = outing.public_id
        outing.title = "Renamed"
        outing.save()
        outing.refresh_from_db()
        self.assertEqual(outing.public_id, original)
        self.assertNotIn("public_id", OutingForm().fields)

    def test_get_absolute_url_uses_uuid(self):
        outing = self.make_outing()
        self.assertEqual(outing.get_absolute_url(), f"/{outing.public_id}/")


class UuidRoutingTests(MediaTestCase):
    def setUp(self):
        self.outing = self.make_outing(title="Open hike", visibility=Outing.PUBLIC)

    def test_reverse_uses_uuid_not_integer(self):
        url = reverse("outing_detail", args=[self.outing.public_id])
        self.assertIn(str(self.outing.public_id), url)
        self.assertNotEqual(url, f"/{self.outing.pk}/")
        self.assertContains(self.client.get(url), "Open hike")

    def test_integer_urls_no_longer_resolve(self):
        self.login(self.owner)
        pk = self.outing.pk
        for path in (
            f"/{pk}/",
            f"/{pk}/calendar.ics",
            f"/{pk}/edit/",
            f"/outings/{pk}/activities/add/",
            f"/outings/{pk}/invite/",
            f"/outings/{pk}/requests/",
        ):
            self.assertEqual(self.client.get(path).status_code, 404, path)

    def test_malformed_and_unknown_uuids_404(self):
        self.login(self.owner)
        for path in (
            "/not-a-uuid/",
            f"/{str(self.outing.public_id)[:-1]}/",
            f"/{uuid.uuid4()}/",
            f"/{uuid.uuid4()}/edit/",
            f"/outings/{uuid.uuid4()}/invite/",
        ):
            self.assertEqual(self.client.get(path).status_code, 404, path)

    def test_pages_never_link_to_integer_outing_urls(self):
        self.login(self.owner)
        Activity.objects.create(outing=self.outing, name="Swim")
        pk_link = re.compile(rf'(href|action|formaction|value)="/(outings/)?{self.outing.pk}/')
        for url in (
            reverse("outing_list"),
            self.outing.get_absolute_url(),
            reverse("outing_update", args=[self.outing.public_id]),
            reverse("outing_map"),
            reverse("profile_detail", args=["owner"]),
        ):
            html = self.client.get(url).content.decode()
            self.assertIsNone(pk_link.search(html), url)
        self.assertContains(
            self.client.get(reverse("outing_list")), self.outing.get_absolute_url()
        )

    def test_vote_redirect_expands_by_uuid(self):
        self.outing.invited_members.add(self.friend)
        activity = Activity.objects.create(outing=self.outing, name="Swim")
        self.login(self.friend)
        response = self.client.post(reverse("vote_activity", args=[activity.pk]))
        self.assertIn(f"expanded={self.outing.public_id}", response["Location"])

    def test_new_notifications_store_uuid_links(self):
        self.login(self.stranger)
        self.client.post(reverse("join_outing", args=[self.outing.public_id]))
        note = Notification.objects.get(recipient=self.owner)
        self.assertIn(str(self.outing.public_id), note.url)
        self.login(self.owner)
        response = self.client.post(reverse("notification_open", args=[note.pk]))
        self.assertRedirects(
            response, reverse("join_request_list", args=[self.outing.public_id])
        )


class UnauthorizedDirectAccessTests(MediaTestCase):
    """Someone who guesses or is handed a URL still can't use it."""

    def setUp(self):
        self.outing = self.make_outing(title="Secret dinner")
        self.outing.invited_members.add(self.friend)
        self.photo = OutingImage.objects.create(outing=self.outing, image=make_image())
        self.activity = Activity.objects.create(outing=self.outing, name="Tapas")
        self.join_request = JoinRequest.objects.create(outing=self.outing, user=self.stranger)
        self.chat_message = OutingMessage.objects.create(
            outing=self.outing, author=self.owner, body="Secret meeting point"
        )

    def url(self, name, extra):
        values = {
            "image": self.photo.pk,
            "request": self.join_request.pk,
            "member": self.friend.pk,
            "message": self.chat_message.pk,
        }
        return reverse(name, args=[self.outing.public_id, *(values[e] for e in extra)])

    def assert_untouched(self):
        self.assertTrue(Outing.objects.filter(pk=self.outing.pk).exists())
        fresh = Outing.objects.get(pk=self.outing.pk)
        self.assertEqual(fresh.title, "Secret dinner")
        self.assertEqual(fresh.status, Outing.PLANNED)
        self.assertIsNone(fresh.archived_at)
        self.assertTrue(OutingImage.objects.filter(pk=self.photo.pk).exists())
        self.assertEqual(list(fresh.activities.values_list("name", flat=True)), ["Tapas"])
        self.assertTrue(fresh.invited_members.filter(pk=self.friend.pk).exists())
        self.assertFalse(fresh.invited_members.filter(pk=self.stranger.pk).exists())
        self.join_request.refresh_from_db()
        self.assertEqual(self.join_request.status, JoinRequest.PENDING)
        self.assertFalse(ActivityVote.objects.exists())
        self.assertEqual(
            list(OutingMessage.objects.values_list("body", flat=True)), ["Secret meeting point"]
        )

    def test_stranger_gets_404_everywhere_on_private_outing(self):
        self.login(self.stranger)
        for name, extra, method in OUTING_ROUTES:
            url = self.url(name, extra)
            response = getattr(self.client, method)(url, MUTATING_POST)
            self.assertEqual(response.status_code, 404, f"{method.upper()} {name}")
        self.assert_untouched()

    def test_stranger_cannot_reach_activities_of_private_outing(self):
        self.login(self.stranger)
        for name in ("vote_activity", "comment_create"):
            response = self.client.post(reverse(name, args=[self.activity.pk]), MUTATING_POST)
            self.assertEqual(response.status_code, 404, name)
        self.assertFalse(ActivityComment.objects.exists())
        self.assert_untouched()

    def test_anonymous_is_sent_to_login_or_404(self):
        login_url = reverse("login")
        for name, extra, method in OUTING_ROUTES:
            url = self.url(name, extra)
            response = getattr(self.client, method)(url, MUTATING_POST)
            if name in ANONYMOUS_404_ROUTES:
                self.assertEqual(response.status_code, 404, name)
            else:
                self.assertEqual(response.status_code, 302, f"{method.upper()} {name}")
                self.assertTrue(response["Location"].startswith(login_url), name)
        self.assert_untouched()

    def test_invited_member_still_gets_404_on_owner_endpoints(self):
        self.login(self.friend)
        owner_only = {
            "outing_update", "outing_delete", "outing_memory_delete",
            "outing_memory_caption", "outing_set_status", "outing_archive",
            "join_request_list", "review_join_request", "invite_member", "remove_member",
        }
        for name, extra, method in OUTING_ROUTES:
            if name not in owner_only:
                continue
            response = getattr(self.client, method)(self.url(name, extra), MUTATING_POST)
            self.assertEqual(response.status_code, 404, f"{method.upper()} {name}")
        self.assert_untouched()


class PlannableAccessTests(MediaTestCase):
    """Planning needs participation and visibility."""

    def setUp(self):
        self.outing = self.make_outing(visibility=Outing.PUBLIC, voting_mode=Outing.VOTE_RANKED)
        self.activity = Activity.objects.create(outing=self.outing, name="Kayak")

    def planning_responses(self):
        return [
            self.client.get(reverse("activity_create", args=[self.outing.public_id])),
            self.client.post(
                reverse("rank_activities", args=[self.outing.public_id]),
                {f"rank-{self.activity.pk}": "1"},
            ),
            self.client.post(reverse("vote_activity", args=[self.activity.pk])),
            self.client.post(reverse("comment_create", args=[self.activity.pk]), {"body": "Hi"}),
        ]

    def test_non_participant_on_public_outing_gets_404(self):
        self.login(self.stranger)
        for response in self.planning_responses():
            self.assertEqual(response.status_code, 404)
        self.assertFalse(ActivityVote.objects.exists())
        self.assertFalse(ActivityComment.objects.exists())

    def test_approved_member_loses_planning_when_outing_turns_private(self):
        JoinRequest.objects.create(
            outing=self.outing, user=self.stranger, status=JoinRequest.APPROVED
        )
        self.login(self.stranger)
        self.assertEqual(
            self.client.get(reverse("activity_create", args=[self.outing.public_id])).status_code,
            200,
        )
        self.assertTrue(self.outing.can_plan(self.stranger))

        self.outing.visibility = Outing.PRIVATE
        self.outing.save(update_fields=["visibility"])
        self.assertFalse(self.outing.can_plan(self.stranger))
        self.assertFalse(Outing.objects.plannable_by(self.stranger).exists())
        for response in self.planning_responses():
            self.assertEqual(response.status_code, 404)
        self.assertFalse(ActivityVote.objects.exists())
        self.assertFalse(ActivityComment.objects.exists())

    def test_owner_and_invited_can_still_plan_private_outing(self):
        self.outing.visibility = Outing.PRIVATE
        self.outing.save(update_fields=["visibility"])
        self.outing.invited_members.add(self.friend)
        for user in (self.owner, self.friend):
            self.assertIn(self.outing, Outing.objects.plannable_by(user))
            self.login(user)
            response = self.client.get(reverse("activity_create", args=[self.outing.public_id]))
            self.assertEqual(response.status_code, 200)
