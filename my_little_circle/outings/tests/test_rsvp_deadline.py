"""Optional RSVP deadline: validation, display, and closing self-service joins."""

from datetime import date, timedelta

from django.urls import reverse

from outings.forms import RSVP_AFTER_OUTING, RSVP_PAST, NextMeetupForm, OutingForm
from outings.models import JoinRequest, Notification, Outing

from .helpers import MediaTestCase, future


def yesterday():
    return date.today() - timedelta(days=1)


def outing_data(**overrides):
    data = {
        "title": "Beach day",
        "description": "",
        "proposed_date": future(10).isoformat(),
        "end_date": "",
        "rsvp_deadline": "",
        "visibility": Outing.PUBLIC,
    }
    data.update(overrides)
    return data


class RsvpModelTests(MediaTestCase):
    def test_no_deadline_never_closes(self):
        outing = self.make_outing(visibility=Outing.PUBLIC)
        self.assertIsNone(outing.rsvp_deadline)
        self.assertFalse(outing.rsvp_closed)
        self.assertTrue(outing.accepts_join_requests)

    def test_deadline_day_itself_is_still_open(self):
        outing = self.make_outing(visibility=Outing.PUBLIC, rsvp_deadline=date.today())
        self.assertFalse(outing.rsvp_closed)
        self.assertTrue(outing.accepts_join_requests)

    def test_closed_the_day_after(self):
        outing = self.make_outing(visibility=Outing.PUBLIC, rsvp_deadline=yesterday())
        self.assertTrue(outing.rsvp_closed)
        self.assertFalse(outing.accepts_join_requests)

    def test_private_and_archived_outings_never_accept_requests(self):
        private = self.make_outing(visibility=Outing.PRIVATE)
        self.assertFalse(private.accepts_join_requests)
        archived = self.make_outing(visibility=Outing.PUBLIC)
        archived.archived_at = archived.created_at
        self.assertFalse(archived.accepts_join_requests)

    def test_existing_outings_default_to_no_deadline(self):
        outing = Outing.objects.create(owner=self.owner, title="Old one")
        self.assertIsNone(Outing.objects.get(pk=outing.pk).rsvp_deadline)


class OutingFormRsvpTests(MediaTestCase):
    def test_blank_deadline_is_fine(self):
        form = OutingForm(outing_data())
        self.assertTrue(form.is_valid(), form.errors)
        self.assertIsNone(form.cleaned_data["rsvp_deadline"])

    def test_deadline_before_and_on_the_outing_date_is_valid(self):
        for deadline in (future(3), future(10)):
            form = OutingForm(outing_data(rsvp_deadline=deadline.isoformat()))
            self.assertTrue(form.is_valid(), form.errors)
            self.assertEqual(form.cleaned_data["rsvp_deadline"], deadline)

    def test_today_is_valid(self):
        form = OutingForm(outing_data(rsvp_deadline=date.today().isoformat()))
        self.assertTrue(form.is_valid(), form.errors)

    def test_past_deadline_rejected_on_create(self):
        form = OutingForm(outing_data(rsvp_deadline=yesterday().isoformat()))
        self.assertFalse(form.is_valid())
        self.assertEqual(form.errors["rsvp_deadline"], [RSVP_PAST])

    def test_deadline_after_the_outing_rejected(self):
        form = OutingForm(outing_data(rsvp_deadline=future(11).isoformat()))
        self.assertFalse(form.is_valid())
        self.assertEqual(form.errors["rsvp_deadline"], [RSVP_AFTER_OUTING])

    def test_deadline_compares_with_first_day_of_multi_day_outing(self):
        form = OutingForm(outing_data(
            end_date=future(14).isoformat(), rsvp_deadline=future(12).isoformat()
        ))
        self.assertFalse(form.is_valid())
        self.assertEqual(form.errors["rsvp_deadline"], [RSVP_AFTER_OUTING])

    def test_unchanged_past_deadline_is_kept_on_edit(self):
        outing = self.make_outing(
            visibility=Outing.PUBLIC, proposed_date=future(10), rsvp_deadline=yesterday()
        )
        form = OutingForm(
            outing_data(title="Renamed", rsvp_deadline=yesterday().isoformat()), instance=outing
        )
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.save().rsvp_deadline, yesterday())
        self.assertNotIn("min", form.fields["rsvp_deadline"].widget.attrs)

    def test_changing_to_another_past_day_is_rejected_on_edit(self):
        outing = self.make_outing(
            visibility=Outing.PUBLIC, proposed_date=future(10), rsvp_deadline=yesterday()
        )
        earlier = (date.today() - timedelta(days=2)).isoformat()
        form = OutingForm(outing_data(rsvp_deadline=earlier), instance=outing)
        self.assertFalse(form.is_valid())
        self.assertEqual(form.errors["rsvp_deadline"], [RSVP_PAST])

    def test_moving_outing_before_kept_deadline_is_rejected(self):
        outing = self.make_outing(
            visibility=Outing.PUBLIC, proposed_date=future(10), rsvp_deadline=future(8)
        )
        form = OutingForm(
            outing_data(proposed_date=future(5).isoformat(), rsvp_deadline=future(8).isoformat()),
            instance=outing,
        )
        self.assertFalse(form.is_valid())
        self.assertEqual(form.errors["rsvp_deadline"], [RSVP_AFTER_OUTING])

    def test_clearing_the_deadline_reopens_joins(self):
        outing = self.make_outing(visibility=Outing.PUBLIC, rsvp_deadline=yesterday())
        form = OutingForm(outing_data(rsvp_deadline=""), instance=outing)
        self.assertTrue(form.is_valid(), form.errors)
        self.assertFalse(form.save().rsvp_closed)

    def test_widget_is_a_date_input_with_min_today(self):
        widget = OutingForm().fields["rsvp_deadline"].widget
        self.assertEqual(widget.input_type, "date")
        self.assertEqual(widget.attrs["min"], date.today().isoformat())

    def test_create_and_edit_views_save_the_deadline(self):
        self.login(self.owner)
        self.client.post(reverse("outing_create"), outing_data(rsvp_deadline=future(5).isoformat()))
        outing = Outing.objects.get(title="Beach day")
        self.assertEqual(outing.rsvp_deadline, future(5))
        response = self.client.get(reverse("outing_update", args=[outing.public_id]))
        self.assertContains(response, 'name="rsvp_deadline"')
        self.assertContains(response, future(5).isoformat())

    def test_create_view_shows_error_for_late_deadline(self):
        self.login(self.owner)
        response = self.client.post(
            reverse("outing_create"), outing_data(rsvp_deadline=future(20).isoformat())
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "on or before the outing")
        self.assertFalse(Outing.objects.exists())


class JoinAfterDeadlineTests(MediaTestCase):
    def setUp(self):
        self.outing = self.make_outing(
            title="Open hike", visibility=Outing.PUBLIC, rsvp_deadline=yesterday()
        )
        self.join_url = reverse("join_outing", args=[self.outing.public_id])

    def test_join_post_rejected_with_clear_message(self):
        self.login(self.stranger)
        response = self.client.post(self.join_url, follow=True)
        self.assertFalse(JoinRequest.objects.exists())
        self.assertFalse(Notification.objects.filter(kind=Notification.JOIN_REQUESTED).exists())
        text = " ".join(str(m) for m in response.context["messages"])
        self.assertIn("RSVPs for this outing closed on", text)
        self.assertIn(yesterday().strftime("%b"), text)

    def test_join_works_on_the_deadline_day(self):
        self.outing.rsvp_deadline = date.today()
        self.outing.save()
        self.login(self.stranger)
        self.client.post(self.join_url)
        self.assertTrue(JoinRequest.objects.filter(user=self.stranger).exists())

    def test_join_works_without_a_deadline(self):
        self.outing.rsvp_deadline = None
        self.outing.save()
        self.login(self.stranger)
        self.client.post(self.join_url)
        self.assertEqual(JoinRequest.objects.get(user=self.stranger).status, JoinRequest.PENDING)

    def test_existing_requests_keep_their_status_message(self):
        JoinRequest.objects.create(outing=self.outing, user=self.stranger)
        self.login(self.stranger)
        response = self.client.post(self.join_url, follow=True)
        text = " ".join(str(m) for m in response.context["messages"])
        self.assertIn("still pending", text)
        self.assertEqual(JoinRequest.objects.count(), 1)

    def test_owner_and_invitees_get_their_usual_message(self):
        self.outing.invited_members.add(self.friend)
        self.login(self.friend)
        response = self.client.post(self.join_url, follow=True)
        text = " ".join(str(m) for m in response.context["messages"])
        self.assertIn("already invited", text)

    def test_organizer_can_still_invite_after_deadline(self):
        self.login(self.owner)
        response = self.client.post(
            reverse("invite_member", args=[self.outing.public_id]), {"username": "stranger"}
        )
        self.assertEqual(response.status_code, 302)
        self.assertTrue(self.outing.invited_members.filter(pk=self.stranger.pk).exists())

    def test_organizer_can_still_review_pending_requests(self):
        request = JoinRequest.objects.create(outing=self.outing, user=self.stranger)
        self.login(self.owner)
        listing = self.client.get(reverse("join_request_list", args=[self.outing.public_id]))
        self.assertContains(listing, "stranger")
        self.client.post(
            reverse("review_join_request", args=[self.outing.public_id, request.pk]),
            {"action": "approve"},
        )
        request.refresh_from_db()
        self.assertEqual(request.status, JoinRequest.APPROVED)
        self.assertTrue(self.outing.is_participant(self.stranger))


class RsvpDetailDisplayTests(MediaTestCase):
    def detail(self, outing):
        return self.client.get(outing.get_absolute_url())

    def test_open_deadline_shown_in_facts_and_join_card(self):
        outing = self.make_outing(visibility=Outing.PUBLIC, rsvp_deadline=future(3))
        self.login(self.stranger)
        response = self.detail(outing)
        self.assertContains(response, 'data-testid="rsvp-deadline"')
        self.assertContains(response, "RSVP by")
        self.assertContains(response, 'data-testid="rsvp-by-note"')
        self.assertContains(response, "Request to join")
        self.assertNotContains(response, 'data-testid="rsvp-closed"')

    def test_closed_deadline_hides_request_button(self):
        outing = self.make_outing(visibility=Outing.PUBLIC, rsvp_deadline=yesterday())
        self.login(self.stranger)
        response = self.detail(outing)
        self.assertContains(response, "RSVPs closed")
        self.assertContains(response, 'data-testid="rsvp-closed"')
        self.assertNotContains(response, "Request to join")
        self.assertNotContains(response, reverse("join_outing", args=[outing.public_id]))

    def test_pending_requester_still_sees_request_sent(self):
        outing = self.make_outing(visibility=Outing.PUBLIC, rsvp_deadline=yesterday())
        JoinRequest.objects.create(outing=outing, user=self.stranger)
        self.login(self.stranger)
        response = self.detail(outing)
        self.assertContains(response, "Request sent")
        self.assertNotContains(response, 'data-testid="rsvp-closed"')

    def test_no_deadline_no_rsvp_markup(self):
        outing = self.make_outing(visibility=Outing.PUBLIC)
        self.login(self.stranger)
        response = self.detail(outing)
        self.assertNotContains(response, 'data-testid="rsvp-deadline"')
        self.assertNotContains(response, "RSVP by")
        self.assertNotContains(response, "RSVPs closed")

    def test_organizer_sees_closed_note_and_still_has_invite_tools(self):
        outing = self.make_outing(visibility=Outing.PUBLIC, rsvp_deadline=yesterday())
        self.login(self.owner)
        response = self.detail(outing)
        self.assertContains(response, 'data-testid="rsvp-closed-owner"')
        self.assertContains(response, reverse("invite_member", args=[outing.public_id]))
        self.assertContains(response, reverse("join_request_list", args=[outing.public_id]))

    def test_participant_sees_the_deadline(self):
        outing = self.make_outing(visibility=Outing.PUBLIC, rsvp_deadline=future(2))
        outing.invited_members.add(self.friend)
        self.login(self.friend)
        response = self.detail(outing)
        self.assertContains(response, "RSVP by")
        self.assertContains(response, "You're going")

    def test_anonymous_sees_closed_note(self):
        outing = self.make_outing(visibility=Outing.PUBLIC, rsvp_deadline=yesterday())
        response = self.detail(outing)
        self.assertContains(response, "RSVPs for this outing closed on")
        self.assertContains(response, "Log in")


class NextMeetupRsvpTests(MediaTestCase):
    def setUp(self):
        self.source = self.make_outing(
            title="Board games",
            proposed_date=date.today() - timedelta(days=3),
            rsvp_deadline=date.today() - timedelta(days=5),
        )
        self.source.invited_members.add(self.friend)
        self.url = reverse("outing_plan_next", args=[self.source.public_id])

    def data(self, **overrides):
        data = {
            "title": "Board games again",
            "proposed_date": future(14).isoformat(),
            "end_date": "",
            "start_time": "",
            "rsvp_deadline": "",
            "members": [self.friend.pk],
        }
        data.update(overrides)
        return data

    def form(self, **overrides):
        return NextMeetupForm(self.data(**overrides), source=self.source, user=self.owner)

    def test_deadline_is_not_carried_over(self):
        form = NextMeetupForm(source=self.source, user=self.owner)
        self.assertIsNone(form["rsvp_deadline"].value())
        self.login(self.owner)
        self.client.post(self.url, self.data())
        new = Outing.objects.exclude(pk=self.source.pk).get()
        self.assertIsNone(new.rsvp_deadline)

    def test_new_deadline_is_saved(self):
        self.login(self.owner)
        self.client.post(self.url, self.data(rsvp_deadline=future(10).isoformat()))
        new = Outing.objects.exclude(pk=self.source.pk).get()
        self.assertEqual(new.rsvp_deadline, future(10))

    def test_past_deadline_rejected(self):
        form = self.form(rsvp_deadline=yesterday().isoformat())
        self.assertFalse(form.is_valid())
        self.assertEqual(form.errors["rsvp_deadline"], [RSVP_PAST])

    def test_deadline_after_new_date_rejected(self):
        form = self.form(rsvp_deadline=future(15).isoformat())
        self.assertFalse(form.is_valid())
        self.assertEqual(form.errors["rsvp_deadline"], [RSVP_AFTER_OUTING])

    def test_plan_next_page_shows_the_field(self):
        self.login(self.owner)
        response = self.client.get(self.url)
        self.assertContains(response, 'name="rsvp_deadline"')
        self.assertContains(response, "doesn’t carry over")
