"""RSVP deadline follow-ups: list/circle badges and the "RSVPs close tomorrow" notice."""

from datetime import date, timedelta
from io import StringIO

from django.core import mail
from django.core.management import call_command
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from outings.forms import OutingForm
from outings.models import Circle, CircleMembership, JoinRequest, Notification, Outing

from .helpers import MediaTestCase, future


def days(n):
    return date.today() + timedelta(days=n)


def run_reminders(*args):
    out = StringIO()
    call_command("send_outing_reminders", *args, stdout=out)
    return out.getvalue()


class RsvpHelperTests(MediaTestCase):
    def test_days_left_and_closes_soon(self):
        outing = self.make_outing(rsvp_deadline=days(0))
        self.assertEqual(outing.rsvp_days_left, 0)
        self.assertTrue(outing.rsvp_closes_soon)
        outing.rsvp_deadline = days(1)
        self.assertTrue(outing.rsvp_closes_soon)
        outing.rsvp_deadline = days(2)
        self.assertFalse(outing.rsvp_closes_soon)
        outing.rsvp_deadline = days(-1)
        self.assertEqual(outing.rsvp_days_left, -1)
        self.assertFalse(outing.rsvp_closes_soon)
        outing.rsvp_deadline = None
        self.assertIsNone(outing.rsvp_days_left)
        self.assertFalse(outing.rsvp_closes_soon)


class RsvpCardBadgeTests(MediaTestCase):
    def badge(self, response):
        html = response.content.decode()
        start = html.find('data-testid="rsvp-badge"')
        return html[start:start + 700] if start != -1 else ""

    def list_page(self):
        return self.client.get(reverse("outing_list"))

    def test_open_deadline_badge(self):
        self.make_outing(visibility=Outing.PUBLIC, rsvp_deadline=days(5), proposed_date=days(9))
        badge = self.badge(self.list_page())
        self.assertIn('data-rsvp="open"', badge)
        self.assertIn(f"RSVP by {days(5).strftime('%b')} {days(5).day}", badge)

    def test_closes_tomorrow_and_today_badges(self):
        self.make_outing(visibility=Outing.PUBLIC, rsvp_deadline=days(1))
        badge = self.badge(self.list_page())
        self.assertIn('data-rsvp="soon"', badge)
        self.assertIn("RSVP by tomorrow", badge)
        Outing.objects.update(rsvp_deadline=days(0))
        self.assertIn("RSVP by today", self.badge(self.list_page()))

    def test_closed_badge_and_no_request_button_on_card(self):
        outing = self.make_outing(visibility=Outing.PUBLIC, rsvp_deadline=days(-1))
        self.login(self.stranger)
        response = self.list_page()
        self.assertIn('data-rsvp="closed"', self.badge(response))
        self.assertNotContains(response, reverse("join_outing", args=[outing.public_id]))

    def test_open_card_still_offers_request_to_join(self):
        outing = self.make_outing(visibility=Outing.PUBLIC, rsvp_deadline=days(3))
        self.login(self.stranger)
        self.assertContains(self.list_page(), reverse("join_outing", args=[outing.public_id]))

    def test_closed_card_hides_signed_out_join_prompt(self):
        self.make_outing(visibility=Outing.PUBLIC, rsvp_deadline=days(-1))
        self.assertNotContains(self.list_page(), "to ask to join")

    def test_no_badge_without_deadline_or_for_past_outings(self):
        self.make_outing(visibility=Outing.PUBLIC)
        self.make_outing(
            title="Over", visibility=Outing.PUBLIC,
            proposed_date=days(-3), rsvp_deadline=days(-5),
        )
        self.assertNotContains(self.list_page(), 'data-testid="rsvp-badge"')

    def test_badge_on_circle_upcoming_rows(self):
        circle = Circle.objects.create(name="Walkers", owner=self.owner)
        CircleMembership.objects.create(circle=circle, user=self.owner)
        self.make_outing(circle=circle, rsvp_deadline=days(1))
        self.login(self.owner)
        response = self.client.get(circle.get_absolute_url())
        self.assertIn("RSVP by tomorrow", self.badge(response))


class RsvpClosingReminderTests(MediaTestCase):
    def setUp(self):
        self.outing = self.make_outing(
            title="Open hike", visibility=Outing.PUBLIC,
            proposed_date=future(5), rsvp_deadline=days(1),
        )
        self.outing.invited_members.add(self.friend)

    def notes(self):
        return Notification.objects.filter(kind=Notification.RSVP_CLOSING)

    def test_sends_to_organizer_and_participants_once(self):
        JoinRequest.objects.create(outing=self.outing, user=self.stranger)
        out = run_reminders()
        self.assertIn("RSVP notices sent: 1", out)
        recipients = {n.recipient.username: n.message for n in self.notes()}
        self.assertEqual(set(recipients), {"owner", "friend"})
        self.assertIn("close tomorrow", recipients["owner"])
        self.assertIn("1 join request waiting", recipients["owner"])
        self.assertIn("Share the link", recipients["friend"])
        self.assertTrue(all(n.url == self.outing.get_absolute_url() for n in self.notes()))
        self.outing.refresh_from_db()
        self.assertIsNotNone(self.outing.rsvp_reminder_sent_at)
        run_reminders()
        self.assertEqual(self.notes().count(), 2)

    def test_pending_requesters_are_not_notified(self):
        JoinRequest.objects.create(outing=self.outing, user=self.stranger)
        run_reminders()
        self.assertFalse(self.notes().filter(recipient=self.stranger).exists())

    def test_dry_run_sends_nothing(self):
        out = run_reminders("--dry-run")
        self.assertIn("Would send RSVP notice: Open hike", out)
        self.assertFalse(self.notes().exists())
        self.outing.refresh_from_db()
        self.assertIsNone(self.outing.rsvp_reminder_sent_at)

    def test_skips_other_days_private_archived_and_completed(self):
        Outing.objects.filter(pk=self.outing.pk).update(rsvp_deadline=days(2))
        self.make_outing(title="Today", visibility=Outing.PUBLIC, rsvp_deadline=days(0))
        self.make_outing(title="Private", visibility=Outing.PRIVATE, rsvp_deadline=days(1))
        self.make_outing(
            title="Archived", visibility=Outing.PUBLIC, rsvp_deadline=days(1),
            archived_at=timezone.now(),
        )
        self.make_outing(
            title="Done", visibility=Outing.PUBLIC, rsvp_deadline=days(1),
            status=Outing.COMPLETED,
        )
        self.assertIn("RSVP notices sent: 0", run_reminders())
        self.assertFalse(self.notes().exists())

    def test_changing_the_deadline_rearms_the_notice(self):
        run_reminders()
        form = OutingForm(
            {
                "title": "Open hike", "proposed_date": future(5).isoformat(),
                "rsvp_deadline": days(3).isoformat(), "visibility": Outing.PUBLIC,
            },
            instance=self.outing,
        )
        self.assertTrue(form.is_valid(), form.errors)
        self.assertIsNone(form.save().rsvp_reminder_sent_at)

    def test_unchanged_deadline_keeps_sent_marker(self):
        run_reminders()
        self.outing.refresh_from_db()
        form = OutingForm(
            {
                "title": "Renamed", "proposed_date": future(5).isoformat(),
                "rsvp_deadline": days(1).isoformat(), "visibility": Outing.PUBLIC,
            },
            instance=self.outing,
        )
        self.assertTrue(form.is_valid(), form.errors)
        self.assertIsNotNone(form.save().rsvp_reminder_sent_at)

    @override_settings(NOTIFICATION_EMAILS_ENABLED=True)
    def test_opted_in_participants_get_email(self):
        self.friend.email = "friend@example.com"
        self.friend.save()
        self.friend.profile.email_notifications = True
        self.friend.profile.save()
        with self.captureOnCommitCallbacks(execute=True):
            run_reminders()
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["friend@example.com"])
        self.assertIn("close tomorrow", mail.outbox[0].body)

    def test_notification_page_shows_rsvp_notice(self):
        run_reminders()
        self.login(self.friend)
        self.assertContains(self.client.get(reverse("notification_list")), "close tomorrow")
