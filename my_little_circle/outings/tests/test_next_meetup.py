"""Phase 1: "Plan the next meetup" rolls an outing over into a new one."""

from datetime import date, timedelta
from decimal import Decimal

from django.urls import reverse
from django.utils import timezone

from outings.forms import NextMeetupForm
from outings.meetups import plan_next_outing
from outings.models import (
    Activity,
    ActivityComment,
    ActivityVote,
    Circle,
    CircleMembership,
    JoinRequest,
    Notification,
    Outing,
    OutingImage,
)

from .helpers import MediaTestCase, User, future, make_image


def plan_next_url(outing):
    return reverse("outing_plan_next", args=[outing.public_id])


class NextMeetupTestCase(MediaTestCase):
    def setUp(self):
        self.source = self.make_outing(
            title="Board games night",
            description="Bring snacks.",
            proposed_date=date.today() - timedelta(days=3),
            voting_mode=Outing.VOTE_RANKED,
            reminder_minutes=1440,
            location="40.7128, -74.0060",
            latitude=Decimal("40.712800"),
            longitude=Decimal("-74.006000"),
            coordinates_source=Outing.COORDS_PARSED,
            status=Outing.COMPLETED,
        )
        self.source.invited_members.add(self.friend)
        self.catan = Activity.objects.create(
            outing=self.source, name="Catan", description="Long one", suggested_by=self.friend
        )
        self.uno = Activity.objects.create(outing=self.source, name="Uno")
        ActivityVote.objects.create(activity=self.catan, user=self.friend, rank=1)
        ActivityComment.objects.create(activity=self.catan, author=self.friend, body="Yes!")

    def post_data(self, **overrides):
        data = {
            "title": "Board games night #2",
            "proposed_date": future(14).isoformat(),
            "keep_location": "on",
            "members": [self.friend.pk],
        }
        data.update(overrides)
        return data

    def newest(self):
        return Outing.objects.exclude(pk=self.source.pk).get()


class PlanNextAccessTests(NextMeetupTestCase):
    def test_owner_sees_form_prefilled(self):
        self.login(self.owner)
        response = self.client.get(plan_next_url(self.source))
        self.assertEqual(response.status_code, 200)
        form = response.context["form"]
        self.assertEqual(form.initial["title"], "Board games night")
        self.assertEqual(form.initial["members"], [self.friend.pk])
        self.assertTrue(form.initial["keep_location"])
        self.assertContains(response, "Plan the next meetup")

    def test_invited_member_can_plan_next_and_becomes_owner(self):
        self.login(self.friend)
        response = self.client.post(plan_next_url(self.source), self.post_data(members=[self.owner.pk]))
        new = self.newest()
        self.assertRedirects(response, new.get_absolute_url())
        self.assertEqual(new.owner, self.friend)
        self.assertEqual(list(new.invited_members.all()), [self.owner])

    def test_stranger_gets_404_and_nothing_is_created(self):
        self.login(self.stranger)
        self.assertEqual(self.client.get(plan_next_url(self.source)).status_code, 404)
        self.assertEqual(self.client.post(plan_next_url(self.source), self.post_data()).status_code, 404)
        self.assertEqual(Outing.objects.count(), 1)

    def test_non_participant_on_public_outing_gets_404(self):
        self.source.visibility = Outing.PUBLIC
        self.source.save()
        self.login(self.stranger)
        self.assertEqual(self.client.get(plan_next_url(self.source)).status_code, 404)

    def test_pending_join_request_is_not_enough(self):
        self.source.visibility = Outing.PUBLIC
        self.source.save()
        JoinRequest.objects.create(outing=self.source, user=self.stranger)
        self.login(self.stranger)
        self.assertEqual(self.client.get(plan_next_url(self.source)).status_code, 404)

    def test_anonymous_is_sent_to_login(self):
        response = self.client.get(plan_next_url(self.source))
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response["Location"].startswith(reverse("login")))

    def test_archived_outing_can_still_roll_over(self):
        self.source.archived_at = timezone.now()
        self.source.save()
        self.login(self.owner)
        self.client.post(plan_next_url(self.source), self.post_data())
        self.assertEqual(Outing.objects.count(), 2)
        self.assertIsNone(self.newest().archived_at)


class PlanNextCopyTests(NextMeetupTestCase):
    def test_copies_settings_and_starts_fresh(self):
        OutingImage.objects.create(outing=self.source, image=make_image())
        self.login(self.owner)
        self.client.post(plan_next_url(self.source), self.post_data())
        new = self.newest()

        self.assertEqual(new.title, "Board games night #2")
        self.assertEqual(new.description, "Bring snacks.")
        self.assertEqual(new.visibility, Outing.PRIVATE)
        self.assertEqual(new.voting_mode, Outing.VOTE_RANKED)
        self.assertEqual(new.reminder_minutes, 1440)
        self.assertEqual(new.proposed_date, future(14))
        self.assertEqual(new.status, Outing.PLANNED)
        self.assertIsNone(new.reminder_sent_at)
        self.assertEqual(new.previous_outing, self.source)
        self.assertNotEqual(new.public_id, self.source.public_id)
        # Fresh: no votes, comments, photos, banner or activities by default.
        self.assertFalse(new.activities.exists())
        self.assertFalse(new.images.exists())
        self.assertFalse(new.banner_image)
        # The source is untouched.
        self.assertEqual(self.source.images.count(), 1)
        self.assertEqual(ActivityVote.objects.filter(activity__outing=self.source).count(), 1)
        self.assertEqual(ActivityComment.objects.count(), 1)

    def test_location_and_coordinates_copied_without_network(self):
        self.login(self.owner)
        self.client.post(plan_next_url(self.source), self.post_data())
        new = self.newest()
        self.assertEqual(new.location, "40.7128, -74.0060")
        self.assertEqual(new.latitude, Decimal("40.712800"))
        self.assertEqual(new.coordinates_source, Outing.COORDS_PARSED)
        self.blocked_fetch.assert_not_called()
        self.blocked_geocode.assert_not_called()

    def test_location_can_be_dropped(self):
        self.login(self.owner)
        data = self.post_data()
        del data["keep_location"]
        self.client.post(plan_next_url(self.source), data)
        new = self.newest()
        self.assertEqual(new.location, "")
        self.assertIsNone(new.latitude)

    def test_selected_activities_carry_over_without_votes(self):
        self.login(self.owner)
        self.client.post(plan_next_url(self.source), self.post_data(activities=[self.catan.pk]))
        new = self.newest()
        copied = new.activities.get()
        self.assertEqual(copied.name, "Catan")
        self.assertEqual(copied.description, "Long one")
        self.assertEqual(copied.suggested_by, self.friend)
        self.assertNotEqual(copied.pk, self.catan.pk)
        self.assertFalse(copied.votes.exists())
        self.assertFalse(copied.comments.exists())

    def test_activities_from_another_outing_are_rejected(self):
        other = Activity.objects.create(outing=self.make_outing(title="Other"), name="Secret")
        self.login(self.owner)
        response = self.client.post(plan_next_url(self.source), self.post_data(activities=[other.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertIn("activities", response.context["form"].errors)
        self.assertEqual(Outing.objects.count(), 2)  # source + "Other" only

    def test_deselected_member_is_not_invited(self):
        self.login(self.owner)
        self.client.post(plan_next_url(self.source), self.post_data(members=[]))
        self.assertFalse(self.newest().invited_members.exists())

    def test_strangers_cannot_be_smuggled_into_members(self):
        self.login(self.owner)
        response = self.client.post(
            plan_next_url(self.source), self.post_data(members=[self.stranger.pk])
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("members", response.context["form"].errors)

    def test_approved_join_request_members_become_invited(self):
        self.source.visibility = Outing.PUBLIC
        self.source.save()
        JoinRequest.objects.create(
            outing=self.source, user=self.stranger, status=JoinRequest.APPROVED
        )
        self.login(self.owner)
        form = self.client.get(plan_next_url(self.source)).context["form"]
        self.assertIn(self.stranger.pk, form.initial["members"])
        self.client.post(
            plan_next_url(self.source), self.post_data(members=[self.friend.pk, self.stranger.pk])
        )
        new = self.newest()
        self.assertEqual(new.visibility, Outing.PUBLIC)
        self.assertEqual(
            set(new.invited_members.values_list("username", flat=True)), {"friend", "stranger"}
        )
        self.assertFalse(new.join_requests.exists())

    def test_invitees_are_notified(self):
        self.login(self.owner)
        self.client.post(plan_next_url(self.source), self.post_data())
        note = Notification.objects.get(recipient=self.friend, kind=Notification.INVITED)
        self.assertIn("planned the next meetup", note.message)
        self.assertEqual(note.url, self.newest().get_absolute_url())
        self.assertFalse(Notification.objects.filter(recipient=self.owner).exists())

    def test_service_can_be_called_directly(self):
        form = NextMeetupForm(
            self.post_data(activities=[self.uno.pk]), source=self.source, user=self.owner
        )
        self.assertTrue(form.is_valid(), form.errors)
        new = plan_next_outing(self.source, self.owner, form.cleaned_data)
        self.assertEqual(list(new.activities.values_list("name", flat=True)), ["Uno"])


class PlanNextValidationTests(NextMeetupTestCase):
    def test_past_date_rejected(self):
        self.login(self.owner)
        response = self.client.post(
            plan_next_url(self.source),
            self.post_data(proposed_date=(date.today() - timedelta(days=1)).isoformat()),
        )
        self.assertContains(response, "cannot be in the past")
        self.assertEqual(Outing.objects.count(), 1)

    def test_end_before_start_rejected(self):
        self.login(self.owner)
        response = self.client.post(
            plan_next_url(self.source),
            self.post_data(end_date=future(10).isoformat()),
        )
        self.assertContains(response, "end date cannot be before")
        self.assertEqual(Outing.objects.count(), 1)

    def test_multi_day_with_time(self):
        self.login(self.owner)
        self.client.post(
            plan_next_url(self.source),
            self.post_data(end_date=future(16).isoformat(), start_time="18:30"),
        )
        new = self.newest()
        self.assertEqual(new.end_date, future(16))
        self.assertEqual(new.start_time.strftime("%H:%M"), "18:30")

    def test_blank_title_rejected(self):
        self.login(self.owner)
        response = self.client.post(plan_next_url(self.source), self.post_data(title="   "))
        self.assertEqual(response.status_code, 200)
        self.assertIn("title", response.context["form"].errors)


class PlanNextDetailPageTests(NextMeetupTestCase):
    def test_callout_shown_on_finished_outing_for_participants(self):
        self.login(self.friend)
        response = self.client.get(self.source.get_absolute_url())
        self.assertContains(response, 'data-testid="plan-next-callout"')
        self.assertContains(response, plan_next_url(self.source))

    def test_no_callout_on_upcoming_outing_but_link_in_tools(self):
        upcoming = self.make_outing(title="Soon")
        self.login(self.owner)
        response = self.client.get(upcoming.get_absolute_url())
        self.assertNotContains(response, 'data-testid="plan-next-callout"')
        self.assertContains(response, 'data-testid="plan-next-link"')

    def test_no_plan_next_for_non_participant_on_public_outing(self):
        self.source.visibility = Outing.PUBLIC
        self.source.save()
        self.login(self.stranger)
        response = self.client.get(self.source.get_absolute_url())
        self.assertNotContains(response, plan_next_url(self.source))

    def test_lineage_links_both_ways(self):
        self.login(self.owner)
        self.client.post(plan_next_url(self.source), self.post_data())
        new = self.newest()
        self.assertContains(self.client.get(new.get_absolute_url()), "Follows on from")
        response = self.client.get(self.source.get_absolute_url())
        self.assertContains(response, "Next meetup:")
        self.assertContains(response, new.get_absolute_url())

    def test_lineage_hides_outings_the_viewer_cannot_see(self):
        # The friend rolls over but leaves the owner out: the owner must not
        # see a link to the private follow-up from their own outing.
        self.login(self.friend)
        self.client.post(plan_next_url(self.source), self.post_data(members=[]))
        new = self.newest()
        self.login(self.owner)
        response = self.client.get(self.source.get_absolute_url())
        self.assertNotContains(response, str(new.public_id))
        self.assertNotContains(response, "Next meetup:")
        # And a stranger invited to the follow-up doesn't see the old private one.
        new.invited_members.add(self.stranger)
        self.login(self.stranger)
        response = self.client.get(new.get_absolute_url())
        self.assertNotContains(response, "Follows on from")
        self.assertNotContains(response, str(self.source.public_id))

    def test_deleting_the_source_keeps_the_follow_up(self):
        self.login(self.owner)
        self.client.post(plan_next_url(self.source), self.post_data())
        new = self.newest()
        self.client.post(reverse("outing_delete", args=[self.source.public_id]))
        new.refresh_from_db()
        self.assertIsNone(new.previous_outing)
        self.assertEqual(self.client.get(new.get_absolute_url()).status_code, 200)


class PlanNextCalendarAndMapTests(NextMeetupTestCase):
    def test_follow_up_ics_has_its_own_uid_and_respects_access(self):
        self.login(self.owner)
        self.client.post(plan_next_url(self.source), self.post_data())
        new = self.newest()
        self.login(self.friend)
        body = self.client.get(reverse("outing_ics", args=[new.public_id])).content.decode()
        self.assertIn(f"UID:outing-{new.public_id}@", body)
        self.assertNotIn(str(self.source.public_id), body)
        self.login(self.stranger)
        self.assertEqual(
            self.client.get(reverse("outing_ics", args=[new.public_id])).status_code, 404
        )

    def test_follow_up_pin_only_for_people_who_can_see_it(self):
        self.login(self.owner)
        self.client.post(plan_next_url(self.source), self.post_data())
        new = self.newest()
        for user, expected in ((self.friend, True), (self.stranger, False)):
            self.login(user)
            ids = {p["id"] for p in self.client.get(reverse("outing_map")).context["points"]}
            self.assertEqual(str(new.public_id) in ids, expected, user.username)
        # The past source never appears on the upcoming map.
        self.login(self.owner)
        ids = {p["id"] for p in self.client.get(reverse("outing_map")).context["points"]}
        self.assertNotIn(str(self.source.public_id), ids)


class PlanNextCircleTests(NextMeetupTestCase):
    def setUp(self):
        super().setUp()
        self.circle = Circle.objects.create(name="Gamers", owner=self.owner)
        for user in (self.owner, self.friend, self.stranger):
            CircleMembership.objects.create(circle=self.circle, user=user)
        self.source.circle = self.circle
        self.source.save()

    def test_circle_members_offered_and_circle_kept(self):
        self.login(self.owner)
        form = self.client.get(plan_next_url(self.source)).context["form"]
        offered = set(form.fields["members"].queryset.values_list("username", flat=True))
        self.assertEqual(offered, {"friend", "stranger"})
        # Only the source's participants are ticked by default.
        self.assertEqual(form.initial["members"], [self.friend.pk])
        self.client.post(plan_next_url(self.source), self.post_data(members=[self.friend.pk, self.stranger.pk]))
        new = self.newest()
        self.assertEqual(new.circle, self.circle)
        self.assertEqual(new.invited_members.count(), 2)

    def test_circle_dropped_when_user_left_it(self):
        CircleMembership.objects.filter(circle=self.circle, user=self.friend).delete()
        self.login(self.friend)
        form = self.client.get(plan_next_url(self.source)).context["form"]
        offered = set(form.fields["members"].queryset.values_list("username", flat=True))
        self.assertEqual(offered, {"owner"})
        self.client.post(plan_next_url(self.source), self.post_data(members=[self.owner.pk]))
        self.assertIsNone(self.newest().circle)

    def test_inactive_users_are_not_offered(self):
        User.objects.filter(pk=self.stranger.pk).update(is_active=False)
        self.login(self.owner)
        form = self.client.get(plan_next_url(self.source)).context["form"]
        self.assertNotIn(self.stranger, form.fields["members"].queryset)
