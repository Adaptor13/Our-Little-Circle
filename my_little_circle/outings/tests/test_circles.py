"""Phase 2: circles (lasting friend groups) with a bucket list and outings."""

import uuid

from django.db import IntegrityError, transaction
from django.urls import reverse

from outings.forms import OutingForm
from outings.models import (
    Activity,
    Circle,
    CircleIdea,
    CircleInvitation,
    CircleMembership,
    Friendship,
    Notification,
    Outing,
)

from .helpers import MediaTestCase, User, future

# Every circle route, the extra args it needs ("idea", "member") and method.
CIRCLE_ROUTES = [
    ("circle_detail", (), "get"),
    ("circle_update", (), "get"),
    ("circle_update", (), "post"),
    ("circle_delete", (), "post"),
    ("circle_add_members", (), "get"),
    ("circle_add_members", (), "post"),
    ("circle_remove_member", ("member",), "post"),
    ("circle_invite_accept", (), "post"),
    ("circle_invite_decline", (), "post"),
    ("circle_invite_cancel", ("member",), "post"),
    ("circle_idea_create", (), "post"),
    ("circle_idea_toggle", ("idea",), "post"),
    ("circle_idea_delete", ("idea",), "post"),
    ("circle_outing_create", (), "get"),
    ("circle_outing_create", (), "post"),
]
OWNER_ONLY = {"circle_update", "circle_delete", "circle_add_members", "circle_invite_cancel"}

MUTATING_POST = {
    "name": "Hijacked",
    "title": "Sneaky idea",
    "username": "stranger",
    "proposed_date": "2099-01-01",
    "visibility": Outing.PRIVATE,
}


class CircleTestCase(MediaTestCase):
    def setUp(self):
        self.circle = Circle.objects.create(name="Sunday hikers", owner=self.owner)
        CircleMembership.objects.create(circle=self.circle, user=self.owner)
        CircleMembership.objects.create(circle=self.circle, user=self.friend, added_by=self.owner)
        self.idea = CircleIdea.objects.create(
            circle=self.circle, title="Sunrise hike", notes="Bring headlamps", suggested_by=self.friend
        )

    def url(self, name, extra=(), circle=None):
        circle = circle or self.circle
        values = {"idea": self.idea.pk, "member": self.friend.pk}
        return reverse(name, args=[circle.public_id, *(values[e] for e in extra)])

    def outing_data(self, **overrides):
        data = {
            "title": "Lake loop",
            "proposed_date": future(10).isoformat(),
            "visibility": Outing.PRIVATE,
            "voting_mode": Outing.VOTE_SINGLE,
            "status": Outing.PLANNED,
        }
        data.update(overrides)
        return data


class CircleModelTests(CircleTestCase):
    def test_membership_is_unique(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            CircleMembership.objects.create(circle=self.circle, user=self.friend)

    def test_helpers(self):
        self.assertTrue(self.circle.is_owner(self.owner))
        self.assertFalse(self.circle.is_owner(self.friend))
        self.assertTrue(self.circle.is_member(self.friend))
        self.assertFalse(self.circle.is_member(self.stranger))
        self.assertEqual(self.circle.member_list(), [self.owner, self.friend])
        self.assertEqual(list(Circle.objects.for_member(self.friend)), [self.circle])
        self.assertFalse(Circle.objects.for_member(self.stranger).exists())
        self.assertEqual(self.circle.get_absolute_url(), f"/circles/{self.circle.public_id}/")

    def test_deleting_circle_keeps_outings(self):
        outing = self.make_outing(circle=self.circle)
        self.circle.delete()
        outing.refresh_from_db()
        self.assertIsNone(outing.circle)


class CircleAccessTests(CircleTestCase):
    def assert_untouched(self):
        circle = Circle.objects.get(pk=self.circle.pk)
        self.assertEqual(circle.name, "Sunday hikers")
        self.assertEqual(
            set(circle.memberships.values_list("user__username", flat=True)), {"owner", "friend"}
        )
        self.assertEqual(list(circle.ideas.values_list("title", flat=True)), ["Sunrise hike"])
        self.assertIsNone(circle.ideas.get().done_at)
        self.assertFalse(Outing.objects.exists())
        self.assertFalse(CircleInvitation.objects.exists())

    def test_stranger_gets_404_everywhere(self):
        self.login(self.stranger)
        for name, extra, method in CIRCLE_ROUTES:
            response = getattr(self.client, method)(self.url(name, extra), MUTATING_POST)
            self.assertEqual(response.status_code, 404, f"{method.upper()} {name}")
        self.assert_untouched()

    def test_anonymous_is_sent_to_login(self):
        login_url = reverse("login")
        for name, extra, method in CIRCLE_ROUTES + [("circle_list", None, "get")]:
            url = reverse(name) if extra is None else self.url(name, extra)
            response = getattr(self.client, method)(url, MUTATING_POST)
            self.assertEqual(response.status_code, 302, name)
            self.assertTrue(response["Location"].startswith(login_url), name)
        self.assert_untouched()

    def test_member_gets_404_on_owner_only_routes(self):
        self.login(self.friend)
        for name, extra, method in CIRCLE_ROUTES:
            if name not in OWNER_ONLY:
                continue
            response = getattr(self.client, method)(self.url(name, extra), MUTATING_POST)
            self.assertEqual(response.status_code, 404, f"{method.upper()} {name}")
        self.assert_untouched()

    def test_member_cannot_remove_someone_else(self):
        CircleMembership.objects.create(circle=self.circle, user=self.stranger)
        self.login(self.friend)
        response = self.client.post(
            reverse("circle_remove_member", args=[self.circle.public_id, self.stranger.pk])
        )
        self.assertEqual(response.status_code, 404)
        self.assertTrue(self.circle.is_member(self.stranger))

    def test_unknown_and_integer_ids_404(self):
        self.login(self.owner)
        for path in (f"/circles/{uuid.uuid4()}/", f"/circles/{self.circle.pk}/", "/circles/nope/"):
            self.assertEqual(self.client.get(path).status_code, 404, path)

    def test_idea_from_another_circle_404(self):
        other = Circle.objects.create(name="Other", owner=self.stranger)
        CircleMembership.objects.create(circle=other, user=self.stranger)
        foreign = CircleIdea.objects.create(circle=other, title="Theirs")
        self.login(self.owner)
        for name in ("circle_idea_toggle", "circle_idea_delete"):
            response = self.client.post(reverse(name, args=[self.circle.public_id, foreign.pk]))
            self.assertEqual(response.status_code, 404, name)
        self.assertTrue(CircleIdea.objects.filter(pk=foreign.pk, done_at__isnull=True).exists())


class CircleCrudTests(CircleTestCase):
    def test_create_makes_owner_a_member(self):
        self.login(self.stranger)
        response = self.client.post(reverse("circle_create"), {"name": "  Book   club ", "description": ""})
        circle = Circle.objects.get(name="Book club")
        self.assertRedirects(response, reverse("circle_add_members", args=[circle.public_id]))
        self.assertEqual(circle.owner, self.stranger)
        self.assertTrue(circle.is_member(self.stranger))

    def test_blank_name_rejected(self):
        self.login(self.owner)
        response = self.client.post(reverse("circle_create"), {"name": "   "})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Circle.objects.count(), 1)

    def test_list_shows_only_my_circles(self):
        Circle.objects.create(name="Secret society", owner=self.stranger)
        self.make_outing(title="Next hike", circle=self.circle)
        self.login(self.friend)
        response = self.client.get(reverse("circle_list"))
        self.assertContains(response, "Sunday hikers")
        self.assertNotContains(response, "Secret society")
        self.assertContains(response, "2 members")
        # The friend isn't invited to "Next hike", so it isn't teased here.
        self.assertNotContains(response, "Next hike")

    def test_update(self):
        self.login(self.owner)
        self.client.post(self.url("circle_update"), {"name": "Saturday hikers", "description": "x"})
        self.circle.refresh_from_db()
        self.assertEqual(self.circle.name, "Saturday hikers")

    def test_delete_keeps_outings(self):
        outing = self.make_outing(circle=self.circle)
        self.login(self.owner)
        response = self.client.post(self.url("circle_delete"))
        self.assertRedirects(response, reverse("circle_list"))
        self.assertFalse(Circle.objects.exists())
        outing.refresh_from_db()
        self.assertIsNone(outing.circle)

    def test_nav_has_circles_link_for_members_only(self):
        self.login(self.owner)
        self.assertContains(self.client.get(reverse("outing_list")), reverse("circle_list"))
        self.client.logout()
        self.assertNotContains(self.client.get(reverse("outing_list")), reverse("circle_list"))


class CircleMembershipTests(CircleTestCase):
    def test_add_friend_and_username(self):
        newbie = User.objects.create_user("newbie", password="x-pass-123")
        Friendship.objects.create(from_user=self.owner, to_user=self.stranger, status=Friendship.ACCEPTED)
        self.login(self.owner)
        form = self.client.get(self.url("circle_add_members")).context["form"]
        self.assertEqual(list(form.fields["friends"].queryset), [self.stranger])
        response = self.client.post(
            self.url("circle_add_members"), {"friends": [self.stranger.pk], "username": "NEWBIE"}
        )
        self.assertRedirects(response, self.circle.get_absolute_url())
        # Invited, not added: membership waits for consent.
        self.assertFalse(self.circle.is_member(self.stranger))
        self.assertFalse(self.circle.is_member(newbie))
        self.assertEqual(
            set(self.circle.invitations.pending().values_list("user__username", flat=True)),
            {"stranger", "newbie"},
        )
        notes = Notification.objects.filter(kind=Notification.CIRCLE_INVITED)
        self.assertEqual({n.recipient.username for n in notes}, {"stranger", "newbie"})
        self.assertTrue(all(n.url == reverse("circle_list") + "#invites" for n in notes))

    def test_existing_member_and_unknown_user_rejected(self):
        self.login(self.owner)
        for username, message in (("friend", "already in this circle"), ("ghost", "No account found")):
            response = self.client.post(self.url("circle_add_members"), {"username": username})
            self.assertContains(response, message)
        response = self.client.post(self.url("circle_add_members"), {})
        self.assertContains(response, "Enter a username or pick at least one friend.")

    def test_adding_to_circle_does_not_grant_outing_access(self):
        outing = self.make_outing(title="Private hike", circle=self.circle)
        CircleMembership.objects.create(circle=self.circle, user=self.stranger)
        self.login(self.stranger)
        self.assertEqual(self.client.get(outing.get_absolute_url()).status_code, 404)
        self.assertNotContains(self.client.get(self.circle.get_absolute_url()), "Private hike")

    def test_owner_removes_member_but_outing_invites_stay(self):
        outing = self.make_outing(circle=self.circle)
        outing.invited_members.add(self.friend)
        self.login(self.owner)
        response = self.client.post(self.url("circle_remove_member", ("member",)))
        self.assertRedirects(response, self.circle.get_absolute_url())
        self.assertFalse(self.circle.is_member(self.friend))
        self.assertTrue(outing.is_invited(self.friend))

    def test_member_can_leave(self):
        self.login(self.friend)
        response = self.client.post(self.url("circle_remove_member", ("member",)))
        self.assertRedirects(response, reverse("circle_list"))
        self.assertFalse(self.circle.is_member(self.friend))
        self.assertEqual(self.client.get(self.circle.get_absolute_url()).status_code, 404)

    def test_owner_cannot_leave(self):
        self.login(self.owner)
        self.client.post(reverse("circle_remove_member", args=[self.circle.public_id, self.owner.pk]))
        self.assertTrue(self.circle.is_member(self.owner))


class CircleIdeaTests(CircleTestCase):
    def test_member_adds_idea(self):
        self.login(self.friend)
        response = self.client.post(self.url("circle_idea_create"), {"title": " Night   market "})
        self.assertRedirects(response, f"{self.circle.get_absolute_url()}#ideas")
        idea = self.circle.ideas.get(title="Night market")
        self.assertEqual(idea.suggested_by, self.friend)

    def test_duplicate_open_idea_rejected_but_done_one_can_return(self):
        self.login(self.owner)
        self.client.post(self.url("circle_idea_create"), {"title": "sunrise HIKE"})
        self.assertEqual(self.circle.ideas.count(), 1)
        self.client.post(self.url("circle_idea_toggle", ("idea",)))
        self.client.post(self.url("circle_idea_create"), {"title": "Sunrise hike"})
        self.assertEqual(self.circle.ideas.count(), 2)

    def test_toggle_done_and_back(self):
        self.login(self.friend)
        self.client.post(self.url("circle_idea_toggle", ("idea",)))
        self.idea.refresh_from_db()
        self.assertTrue(self.idea.is_done)
        self.client.post(self.url("circle_idea_toggle", ("idea",)))
        self.idea.refresh_from_db()
        self.assertFalse(self.idea.is_done)

    def test_delete_by_suggester_or_owner_only(self):
        mine = CircleIdea.objects.create(circle=self.circle, title="Owner's idea", suggested_by=self.owner)
        self.login(self.friend)
        response = self.client.post(
            reverse("circle_idea_delete", args=[self.circle.public_id, mine.pk])
        )
        self.assertEqual(response.status_code, 404)
        self.assertTrue(CircleIdea.objects.filter(pk=mine.pk).exists())
        self.client.post(self.url("circle_idea_delete", ("idea",)))
        self.assertFalse(CircleIdea.objects.filter(pk=self.idea.pk).exists())
        self.login(self.owner)
        self.client.post(reverse("circle_idea_delete", args=[self.circle.public_id, mine.pk]))
        self.assertFalse(self.circle.ideas.exists())

    def test_detail_page_shows_ideas_and_members(self):
        self.login(self.friend)
        response = self.client.get(self.circle.get_absolute_url())
        self.assertContains(response, "Sunrise hike")
        self.assertContains(response, 'data-testid="circle-members"')
        self.assertContains(response, "Leave this circle")
        self.assertNotContains(response, "Delete circle")


class CircleOutingTests(CircleTestCase):
    def setUp(self):
        super().setUp()
        CircleMembership.objects.create(circle=self.circle, user=self.stranger)

    def test_form_prefills_members_and_private(self):
        self.login(self.friend)
        response = self.client.get(self.url("circle_outing_create"))
        options = response.context["circle_options_form"]
        self.assertEqual(set(options.initial["members"]), {self.owner.pk, self.stranger.pk})
        self.assertEqual(response.context["form"].initial["visibility"], Outing.PRIVATE)
        self.assertContains(response, 'data-testid="circle-options"')

    def test_create_invites_members_and_imports_ideas(self):
        self.login(self.friend)
        response = self.client.post(
            self.url("circle_outing_create"),
            self.outing_data(**{
                "circle-members": [self.owner.pk],
                "circle-ideas": [self.idea.pk],
                "circle-mark_ideas_done": "on",
            }),
        )
        outing = Outing.objects.get()
        self.assertRedirects(response, outing.get_absolute_url())
        self.assertEqual(outing.owner, self.friend)
        self.assertEqual(outing.circle, self.circle)
        self.assertEqual(outing.visibility, Outing.PRIVATE)
        self.assertEqual(list(outing.invited_members.all()), [self.owner])
        activity = outing.activities.get()
        self.assertEqual((activity.name, activity.description), ("Sunrise hike", "Bring headlamps"))
        self.assertEqual(activity.suggested_by, self.friend)
        self.idea.refresh_from_db()
        self.assertTrue(self.idea.is_done)
        self.assertTrue(
            Notification.objects.filter(recipient=self.owner, kind=Notification.INVITED).exists()
        )
        self.assertFalse(Notification.objects.filter(recipient=self.stranger).exists())

    def test_ideas_stay_open_unless_asked(self):
        self.login(self.owner)
        self.client.post(
            self.url("circle_outing_create"),
            self.outing_data(**{"circle-ideas": [self.idea.pk]}),
        )
        self.idea.refresh_from_db()
        self.assertFalse(self.idea.is_done)
        self.assertEqual(Activity.objects.count(), 1)

    def test_non_members_and_foreign_ideas_rejected(self):
        outsider = User.objects.create_user("outsider", password="x-pass-123")
        other = Circle.objects.create(name="Other", owner=outsider)
        foreign = CircleIdea.objects.create(circle=other, title="Theirs")
        self.login(self.owner)
        response = self.client.post(
            self.url("circle_outing_create"),
            self.outing_data(**{"circle-members": [outsider.pk], "circle-ideas": [foreign.pk]}),
        )
        self.assertEqual(response.status_code, 200)
        errors = response.context["circle_options_form"].errors
        self.assertIn("members", errors)
        self.assertIn("ideas", errors)
        self.assertFalse(Outing.objects.exists())

    def test_invalid_outing_form_creates_nothing(self):
        self.login(self.owner)
        response = self.client.post(self.url("circle_outing_create"), self.outing_data(title=""))
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Outing.objects.exists())

    def test_circle_page_lists_only_visible_outings(self):
        mine = self.make_outing(title="Invited hike", circle=self.circle)
        mine.invited_members.add(self.friend)
        self.make_outing(title="Not invited hike", circle=self.circle)
        self.make_outing(title="Open picnic", circle=self.circle, visibility=Outing.PUBLIC)
        self.login(self.friend)
        response = self.client.get(self.circle.get_absolute_url())
        self.assertContains(response, "Invited hike")
        self.assertContains(response, "Open picnic")
        self.assertNotContains(response, "Not invited hike")

    def test_outing_detail_chip_only_for_circle_members(self):
        outing = self.make_outing(title="Public hike", circle=self.circle, visibility=Outing.PUBLIC)
        self.login(self.friend)
        self.assertContains(self.client.get(outing.get_absolute_url()), 'data-testid="circle-chip"')
        outsider = User.objects.create_user("outsider", password="x-pass-123")
        self.login(outsider)
        response = self.client.get(outing.get_absolute_url())
        self.assertNotContains(response, 'data-testid="circle-chip"')
        self.assertNotContains(response, "Sunday hikers")


class OutingFormCircleFieldTests(CircleTestCase):
    def test_only_my_circles_are_offered(self):
        Circle.objects.create(name="Not mine", owner=self.stranger)
        form = OutingForm(user=self.friend)
        self.assertEqual(list(form.fields["circle"].queryset), [self.circle])
        self.assertFalse(OutingForm(user=self.stranger).fields["circle"].queryset.exists())

    def test_link_existing_outing_without_inviting_anyone(self):
        outing = self.make_outing()
        self.login(self.owner)
        data = self.outing_data(title="Picnic", circle=self.circle.pk)
        self.client.post(reverse("outing_update", args=[outing.public_id]), data)
        outing.refresh_from_db()
        self.assertEqual(outing.circle, self.circle)
        self.assertFalse(outing.invited_members.exists())

    def test_foreign_circle_rejected(self):
        other = Circle.objects.create(name="Not mine", owner=self.stranger)
        self.login(self.owner)
        response = self.client.post(reverse("outing_create"), self.outing_data(circle=other.pk))
        self.assertEqual(response.status_code, 200)
        self.assertIn("circle", response.context["form"].errors)

    def test_omitting_circle_keeps_it_and_blank_clears_it(self):
        outing = self.make_outing(circle=self.circle)
        self.login(self.owner)
        url = reverse("outing_update", args=[outing.public_id])
        self.client.post(url, self.outing_data(title="Picnic"))
        outing.refresh_from_db()
        self.assertEqual(outing.circle, self.circle)
        self.client.post(url, self.outing_data(title="Picnic", circle=""))
        outing.refresh_from_db()
        self.assertIsNone(outing.circle)

    def test_current_circle_stays_valid_after_owner_left(self):
        outing = self.make_outing(owner=self.friend, circle=self.circle)
        CircleMembership.objects.filter(circle=self.circle, user=self.friend).delete()
        form = OutingForm(instance=outing, user=self.friend)
        self.assertEqual(list(form.fields["circle"].queryset), [self.circle])
