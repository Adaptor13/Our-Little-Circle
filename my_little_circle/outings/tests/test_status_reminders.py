"""Outing status, archiving, start times, reminders and the .ics changes."""

from datetime import date, datetime, time, timedelta
from io import StringIO

from django.core.management import call_command
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from outings.calendar import build_outing_ics
from outings.models import Activity, Notification, Outing

from .helpers import MediaTestCase, future


class StatusTests(MediaTestCase):
    def setUp(self):
        self.outing = self.make_outing(visibility=Outing.PUBLIC)
        self.outing.invited_members.add(self.friend)
        self.url = reverse("outing_set_status", args=[self.outing.public_id])

    def test_owner_confirms_and_members_are_notified(self):
        self.login(self.owner)
        self.client.post(self.url, {"status": Outing.CONFIRMED})
        self.outing.refresh_from_db()
        self.assertEqual(self.outing.status, Outing.CONFIRMED)
        note = Notification.objects.get(kind=Notification.STATUS_CHANGED)
        self.assertEqual(note.recipient, self.friend)
        self.assertIn("confirmed", note.message)

    def test_future_outing_cannot_be_completed(self):
        self.login(self.owner)
        self.client.post(self.url, {"status": Outing.COMPLETED})
        self.outing.refresh_from_db()
        self.assertEqual(self.outing.status, Outing.PLANNED)

    def test_unknown_status_and_non_owner(self):
        self.login(self.owner)
        self.client.post(self.url, {"status": "party"})
        self.outing.refresh_from_db()
        self.assertEqual(self.outing.status, Outing.PLANNED)
        self.login(self.friend)
        self.assertEqual(self.client.post(self.url, {"status": Outing.CONFIRMED}).status_code, 404)

    def test_status_via_edit_form_validates_and_notifies(self):
        self.login(self.owner)
        data = {"title": "Picnic", "proposed_date": self.outing.proposed_date.isoformat(),
                "visibility": Outing.PUBLIC, "status": Outing.COMPLETED}
        response = self.client.post(reverse("outing_update", args=[self.outing.public_id]), data)
        self.assertFormError(response.context["form"], "status",
                             "An outing can only be marked completed once it has started.")
        data["status"] = Outing.CONFIRMED
        self.client.post(reverse("outing_update", args=[self.outing.public_id]), data)
        self.assertEqual(Notification.objects.filter(kind=Notification.STATUS_CHANGED).count(), 1)

    def test_detail_shows_status_badge(self):
        self.outing.status = Outing.CONFIRMED
        self.outing.save()
        self.assertContains(self.client.get(reverse("outing_detail", args=[self.outing.public_id])), "Confirmed")


class ArchiveTests(MediaTestCase):
    def setUp(self):
        self.past = self.make_outing(title="Old hike", visibility=Outing.PUBLIC,
                                     proposed_date=date.today() - timedelta(days=5))
        self.past.invited_members.add(self.friend)
        self.activity = Activity.objects.create(outing=self.past, name="Hike")
        self.url = reverse("outing_archive", args=[self.past.public_id])

    def test_archive_and_unarchive(self):
        self.login(self.owner)
        self.client.post(self.url, {"action": "archive"})
        self.past.refresh_from_db()
        self.assertTrue(self.past.is_archived)
        self.client.post(self.url, {"action": "unarchive"})
        self.past.refresh_from_db()
        self.assertFalse(self.past.is_archived)

    def test_upcoming_planned_outing_cannot_be_archived(self):
        upcoming = self.make_outing()
        self.login(self.owner)
        self.client.post(reverse("outing_archive", args=[upcoming.public_id]), {"action": "archive"})
        upcoming.refresh_from_db()
        self.assertFalse(upcoming.is_archived)

    def test_archived_outing_is_read_only(self):
        self.past.archived_at = timezone.now()
        self.past.save()
        self.login(self.friend)
        self.client.post(reverse("vote_activity", args=[self.activity.pk]))
        self.client.post(reverse("comment_create", args=[self.activity.pk]), {"body": "Hi"})
        response = self.client.get(reverse("activity_create", args=[self.past.public_id]))
        self.assertRedirects(response, reverse("outing_detail", args=[self.past.public_id]))
        self.assertFalse(self.activity.votes.exists())
        self.assertFalse(self.activity.comments.exists())
        detail = self.client.get(reverse("outing_detail", args=[self.past.public_id]))
        self.assertContains(detail, 'data-testid="archived-notice"')
        self.assertNotContains(detail, "Suggest an activity")

    def test_archived_outing_takes_no_join_requests(self):
        self.past.archived_at = timezone.now()
        self.past.save()
        self.login(self.stranger)
        self.client.post(reverse("join_outing", args=[self.past.public_id]))
        self.assertFalse(self.past.join_requests.exists())

    def test_archived_outings_leave_the_map(self):
        outing = self.make_outing(visibility=Outing.PUBLIC, location="48.85, 2.29")
        outing.sync_location_data()
        outing.archived_at = timezone.now()
        outing.save()
        self.assertEqual(self.client.get(reverse("outing_map")).context["points"], [])

    def test_archive_past_outings_command(self):
        recent = self.make_outing(title="Yesterday", proposed_date=date.today() - timedelta(days=1))
        out = StringIO()
        call_command("archive_past_outings", "--days", "3", "--dry-run", stdout=out)
        self.assertIn("Old hike", out.getvalue())
        self.assertFalse(Outing.objects.archived().exists())
        call_command("archive_past_outings", "--days", "3", stdout=StringIO())
        self.assertEqual(list(Outing.objects.archived()), [self.past])
        recent.refresh_from_db()
        self.assertFalse(recent.is_archived)


class StartTimeAndIcsTests(MediaTestCase):
    def ics(self, outing):
        return build_outing_ics(outing, url="https://x.test/1/", host="x.test")

    def test_all_day_without_time(self):
        outing = self.make_outing(proposed_date=date(2027, 3, 1))
        body = self.ics(outing)
        self.assertIn("DTSTART;VALUE=DATE:20270301", body)
        self.assertIn("STATUS:TENTATIVE", body)
        self.assertNotIn("VALARM", body)

    def test_timed_single_day_event_with_alarm(self):
        outing = self.make_outing(proposed_date=date(2027, 3, 1), start_time=time(18, 30),
                                  reminder_minutes=1440, status=Outing.CONFIRMED)
        body = self.ics(outing)
        self.assertIn("DTSTART:20270301T183000\r\n", body)
        self.assertIn("DTEND:20270301T203000\r\n", body)
        self.assertIn("STATUS:CONFIRMED", body)
        self.assertIn("BEGIN:VALARM\r\nACTION:DISPLAY\r\n", body)
        self.assertIn("TRIGGER:-PT1440M", body)

    def test_timed_multi_day_event_ends_after_last_day(self):
        outing = self.make_outing(proposed_date=date(2027, 3, 1), end_date=date(2027, 3, 3),
                                  start_time=time(9, 0))
        self.assertIn("DTEND:20270304T000000", self.ics(outing))

    def test_form_saves_time_and_detail_shows_it(self):
        self.login(self.owner)
        self.client.post(reverse("outing_create"), {
            "title": "Dinner", "proposed_date": future().isoformat(), "start_time": "19:15",
            "reminder_minutes": "180", "visibility": Outing.PRIVATE,
        })
        outing = Outing.objects.get(title="Dinner")
        self.assertEqual(outing.start_time, time(19, 15))
        self.assertEqual(outing.reminder_minutes, 180)
        response = self.client.get(reverse("outing_detail", args=[outing.public_id]))
        self.assertContains(response, "Starts 7:15 PM")
        self.assertContains(response, "3 hours before")


@override_settings(TIME_ZONE="UTC")
class ReminderTests(MediaTestCase):
    def make_due(self, **kwargs):
        start = timezone.now() + timedelta(minutes=30)
        kwargs.setdefault("reminder_minutes", 60)
        return self.make_outing(proposed_date=start.date(), start_time=start.time().replace(microsecond=0),
                                **kwargs)

    def test_reminder_due_window(self):
        outing = self.make_due()
        self.assertTrue(outing.reminder_due())
        outing.reminder_minutes = 10
        self.assertFalse(outing.reminder_due())  # not yet
        outing.reminder_minutes = 60
        self.assertFalse(outing.reminder_due(now=outing.starts_at + timedelta(minutes=1)))  # too late

    def test_command_notifies_participants_once(self):
        outing = self.make_due()
        outing.invited_members.add(self.friend)
        call_command("send_outing_reminders", stdout=StringIO())
        call_command("send_outing_reminders", stdout=StringIO())
        notes = Notification.objects.filter(kind=Notification.REMINDER)
        self.assertEqual({n.recipient for n in notes}, {self.owner, self.friend})
        outing.refresh_from_db()
        self.assertIsNotNone(outing.reminder_sent_at)

    def test_completed_archived_and_no_reminder_are_skipped(self):
        self.make_due(status=Outing.COMPLETED)
        self.make_due(archived_at=timezone.now())
        self.make_due(reminder_minutes=None)
        call_command("send_outing_reminders", stdout=StringIO())
        self.assertFalse(Notification.objects.exists())

    def test_dry_run_sends_nothing(self):
        self.make_due()
        out = StringIO()
        call_command("send_outing_reminders", "--dry-run", stdout=out)
        self.assertIn("Would remind", out.getvalue())
        self.assertFalse(Notification.objects.exists())

    def test_changing_the_time_resets_the_reminder(self):
        outing = self.make_outing(reminder_minutes=60, reminder_sent_at=timezone.now(),
                                  start_time=time(10, 0))
        self.login(self.owner)
        self.client.post(reverse("outing_update", args=[outing.public_id]), {
            "title": outing.title, "proposed_date": outing.proposed_date.isoformat(),
            "start_time": "11:00", "reminder_minutes": "60", "visibility": Outing.PRIVATE,
        })
        outing.refresh_from_db()
        self.assertIsNone(outing.reminder_sent_at)

    def test_starts_at_is_midnight_without_time(self):
        outing = self.make_outing(proposed_date=date(2027, 1, 2))
        self.assertEqual(timezone.localtime(outing.starts_at).replace(tzinfo=None),
                         datetime(2027, 1, 2, 0, 0))
