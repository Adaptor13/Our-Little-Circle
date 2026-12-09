"""Notifications, activity comments, and multi-choice / ranked voting."""

from django.core import mail
from django.test import override_settings
from django.urls import reverse

from outings.models import (
    Activity,
    ActivityComment,
    ActivityVote,
    JoinRequest,
    Notification,
    Outing,
)
from outings.notifications import notify

from .helpers import MediaTestCase


class NotificationTests(MediaTestCase):
    def setUp(self):
        self.outing = self.make_outing(visibility=Outing.PUBLIC)

    def test_notify_skips_actor_and_duplicates(self):
        created = notify([self.owner, self.friend, self.friend], Notification.INVITED, "Hi",
                         actor=self.owner)
        self.assertEqual([n.recipient for n in created], [self.friend])

    def test_join_request_and_decision_notify(self):
        self.login(self.friend)
        self.client.post(reverse("join_outing", args=[self.outing.public_id]))
        note = Notification.objects.get(recipient=self.owner)
        self.assertEqual(note.kind, Notification.JOIN_REQUESTED)
        self.assertEqual(note.url, reverse("join_request_list", args=[self.outing.public_id]))

        self.login(self.owner)
        request = JoinRequest.objects.get()
        self.client.post(reverse("review_join_request", args=[self.outing.public_id, request.pk]),
                         {"action": "reject"})
        self.assertEqual(Notification.objects.get(recipient=self.friend).kind, Notification.JOIN_REJECTED)

    def test_new_activity_notifies_other_participants(self):
        self.outing.invited_members.add(self.friend)
        self.login(self.friend)
        self.client.post(reverse("activity_create", args=[self.outing.public_id]), {"name": "Swim"})
        note = Notification.objects.get()
        self.assertEqual((note.recipient, note.kind), (self.owner, Notification.ACTIVITY_ADDED))
        self.assertIn("Swim", note.message)

    def test_list_open_and_mark_read(self):
        note, = notify([self.friend], Notification.INVITED, "Come along",
                       actor=self.owner, outing=self.outing,
                       url=reverse("outing_detail", args=[self.outing.public_id]))
        self.login(self.friend)
        page = self.client.get(reverse("notification_list"))
        self.assertContains(page, "Come along")
        self.assertContains(page, 'data-unread-count="1"')  # navbar badge

        response = self.client.post(reverse("notification_open", args=[note.pk]))
        self.assertRedirects(response, note.url)
        note.refresh_from_db()
        self.assertFalse(note.is_unread)

        notify([self.friend], Notification.INVITED, "Again")
        self.client.post(reverse("notification_mark_all_read"))
        self.assertFalse(Notification.objects.unread().exists())

    def test_others_cannot_open_and_unsafe_urls_are_ignored(self):
        note, = notify([self.friend], Notification.INVITED, "x", url="https://evil.test/")
        self.login(self.stranger)
        self.assertEqual(self.client.post(reverse("notification_open", args=[note.pk])).status_code, 404)
        self.login(self.friend)
        response = self.client.post(reverse("notification_open", args=[note.pk]))
        self.assertRedirects(response, reverse("notification_list"))
        note2, = notify([self.friend], Notification.INVITED, "x", url="//evil.test/")
        response = self.client.post(reverse("notification_open", args=[note2.pk]))
        self.assertRedirects(response, reverse("notification_list"))

    def test_emails_only_when_enabled_and_opted_in(self):
        self.friend.email = "f@example.com"
        self.friend.save()
        with self.captureOnCommitCallbacks(execute=True):
            notify([self.friend], Notification.INVITED, "Off by default")
        self.assertEqual(len(mail.outbox), 0)

        with override_settings(NOTIFICATION_EMAILS_ENABLED=True):
            with self.captureOnCommitCallbacks(execute=True):
                notify([self.friend], Notification.INVITED, "Not opted in")
            self.assertEqual(len(mail.outbox), 0)

            self.friend.profile.email_notifications = True
            self.friend.profile.save()
            with self.captureOnCommitCallbacks(execute=True):
                notify([self.friend], Notification.INVITED, "Opted in", url="/1/")
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["f@example.com"])
        self.assertIn("Opted in", mail.outbox[0].subject)


class CommentTests(MediaTestCase):
    def setUp(self):
        self.outing = self.make_outing(visibility=Outing.PUBLIC)
        self.outing.invited_members.add(self.friend)
        self.activity = Activity.objects.create(outing=self.outing, name="Swim", suggested_by=self.owner)
        self.url = reverse("comment_create", args=[self.activity.pk])

    def test_participant_comments_and_others_are_notified(self):
        self.login(self.friend)
        response = self.client.post(self.url, {"body": "  Bring towels  "})
        self.assertRedirects(
            response, f"{reverse('outing_detail', args=[self.outing.public_id])}#activity-{self.activity.pk}",
            fetch_redirect_response=False,
        )
        comment = ActivityComment.objects.get()
        self.assertEqual((comment.author, comment.body), (self.friend, "Bring towels"))
        self.assertEqual(Notification.objects.get().recipient, self.owner)

    def test_outsiders_cannot_comment_or_read_comments(self):
        ActivityComment.objects.create(activity=self.activity, author=self.friend, body="Private chat")
        self.login(self.stranger)
        self.assertEqual(self.client.post(self.url, {"body": "hi"}).status_code, 404)
        detail = self.client.get(reverse("outing_detail", args=[self.outing.public_id]))
        self.assertNotContains(detail, "Private chat")
        self.login(self.friend)
        self.assertContains(self.client.get(reverse("outing_detail", args=[self.outing.public_id])), "Private chat")

    def test_blank_comment_rejected(self):
        self.login(self.friend)
        self.client.post(self.url, {"body": "   "})
        self.assertFalse(ActivityComment.objects.exists())

    def test_author_or_owner_can_delete(self):
        comment = ActivityComment.objects.create(activity=self.activity, author=self.friend, body="x")
        url = reverse("comment_delete", args=[comment.pk])
        self.login(self.stranger)
        self.assertEqual(self.client.post(url).status_code, 404)
        self.login(self.owner)
        self.client.post(url)
        self.assertFalse(ActivityComment.objects.exists())


class VotingModeTests(MediaTestCase):
    def setUp(self):
        self.outing = self.make_outing(visibility=Outing.PUBLIC)
        self.outing.invited_members.add(self.friend)
        self.a, self.b, self.c, self.d = (
            Activity.objects.create(outing=self.outing, name=name) for name in "ABCD"
        )
        self.login(self.friend)

    def vote(self, activity):
        return self.client.post(reverse("vote_activity", args=[activity.pk]))

    def set_mode(self, mode):
        self.outing.voting_mode = mode
        self.outing.save()

    def rank(self, **ranks):
        data = {f"rank-{getattr(self, name).pk}": value for name, value in ranks.items()}
        return self.client.post(reverse("rank_activities", args=[self.outing.public_id]), data)

    def test_single_mode_still_one_vote(self):
        self.vote(self.a)
        self.vote(self.b)
        self.assertEqual(list(ActivityVote.objects.values_list("activity__name", flat=True)), ["B"])

    def test_multiple_mode_allows_many_and_toggles(self):
        self.set_mode(Outing.VOTE_MULTIPLE)
        self.vote(self.a)
        self.vote(self.b)
        self.assertEqual(ActivityVote.objects.count(), 2)
        self.vote(self.a)
        self.assertEqual(list(ActivityVote.objects.values_list("activity__name", flat=True)), ["B"])

    def test_ranked_ballot_scores_borda_points(self):
        self.set_mode(Outing.VOTE_RANKED)
        self.rank(a="1", b="2", c="3")
        self.login(self.owner)
        self.rank(b="1", a="2")

        response = self.client.get(reverse("outing_detail", args=[self.outing.public_id]))
        scores = {a.name: a.score for a in response.context["activity_list"]}
        self.assertEqual(scores, {"A": 3 + 2, "B": 2 + 3, "C": 1, "D": 0})
        self.assertEqual(response.context["leading_ids"], {self.a.pk, self.b.pk})
        self.assertContains(response, "5 pts · 2 ballots")
        self.assertContains(response, 'id="rankingForm"')

    def test_ranked_ballot_replaces_and_can_be_withdrawn(self):
        self.set_mode(Outing.VOTE_RANKED)
        self.rank(a="1", b="2")
        self.rank(c="1")
        self.assertEqual(list(ActivityVote.objects.values_list("activity__name", "rank")), [("C", 1)])
        self.rank()
        self.assertFalse(ActivityVote.objects.exists())

    def test_ranked_rejects_duplicates_and_out_of_range(self):
        self.set_mode(Outing.VOTE_RANKED)
        for ranks in ({"a": "1", "b": "1"}, {"a": "4"}, {"a": "zero"}, {"a": "0"}):
            with self.subTest(ranks=ranks):
                self.rank(**ranks)
                self.assertFalse(ActivityVote.objects.exists())

    def test_plain_vote_endpoint_refuses_ranked_outings(self):
        self.set_mode(Outing.VOTE_RANKED)
        self.vote(self.a)
        self.assertFalse(ActivityVote.objects.exists())

    def test_rank_endpoint_refuses_other_modes_and_non_participants(self):
        self.rank(a="1")
        self.assertFalse(ActivityVote.objects.exists())
        self.set_mode(Outing.VOTE_RANKED)
        self.login(self.stranger)
        self.assertEqual(self.rank(a="1").status_code, 404)

    def test_changing_voting_mode_clears_votes(self):
        self.vote(self.a)
        self.login(self.owner)
        response = self.client.post(reverse("outing_update", args=[self.outing.public_id]), {
            "title": self.outing.title, "proposed_date": self.outing.proposed_date.isoformat(),
            "visibility": Outing.PUBLIC, "voting_mode": Outing.VOTE_RANKED,
        }, follow=True)
        self.assertFalse(ActivityVote.objects.exists())
        self.assertContains(response, "earlier vote was cleared")

    def test_list_card_links_to_ranking(self):
        self.set_mode(Outing.VOTE_RANKED)
        response = self.client.get(reverse("outing_list"), {"expanded": str(self.outing.public_id)})
        self.assertContains(response, "Rank choices")
        self.assertNotContains(response, "Vote for this")
