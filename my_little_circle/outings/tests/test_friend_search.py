"""Friends page search: case-insensitive, partial matching on usernames and
names, with friend-status-aware actions, plus a case-insensitive but
unambiguous add-by-username."""

from django.urls import reverse

from outings.forms import FriendRequestForm
from outings.models import (
    Friendship,
    are_friends,
    member_search_filter,
    search_members,
    search_terms,
)

from .helpers import MediaTestCase, User


class MemberSearchHelperTests(MediaTestCase):
    def setUp(self):
        self.adapter = User.objects.create_user("ADAPTER", password="x" * 12)
        self.adapter.profile.display_name = "Ada Lovelace"
        self.adapter.profile.save()
        self.jo = User.objects.create_user("jo_bloggs", first_name="Joanna", last_name="Smythe")
        self.inactive = User.objects.create_user("adapter_old", is_active=False)

    def names(self, query, viewer=None):
        return [u.username for u in search_members(viewer or self.owner, query)]

    def test_lowercase_query_matches_uppercase_username(self):
        self.assertEqual(self.names("adapter"), ["ADAPTER"])
        self.assertEqual(self.names("Adapter"), ["ADAPTER"])
        self.assertEqual(self.names("ADAPTER"), ["ADAPTER"])

    def test_partial_matches_on_username_and_names(self):
        self.assertEqual(self.names("dap"), ["ADAPTER"])  # Middle of the username
        self.assertEqual(self.names("lovel"), ["ADAPTER"])  # Profile display name
        self.assertEqual(self.names("JOANNA"), ["jo_bloggs"])  # First name
        self.assertEqual(self.names("smy"), ["jo_bloggs"])  # Last name

    def test_every_word_must_match_somewhere(self):
        self.assertEqual(self.names("ada lovelace"), ["ADAPTER"])
        self.assertEqual(self.names("joanna lovelace"), [])

    def test_at_sign_and_extra_spaces_are_ignored(self):
        self.assertEqual(search_terms("  @Adapter   lovelace "), ["Adapter", "lovelace"])
        self.assertEqual(self.names("@adapter"), ["ADAPTER"])

    def test_excludes_viewer_inactive_users_and_email(self):
        self.owner.email = "secret-adapter@example.com"
        self.owner.save()
        self.assertNotIn("owner", self.names("owner"))
        self.assertNotIn("adapter_old", self.names("adapter"))
        # Email addresses are private: never searched.
        self.assertEqual(self.names("secret-adapter", viewer=self.friend), [])

    def test_short_queries_and_anonymous_return_nothing(self):
        from django.contrib.auth.models import AnonymousUser

        self.assertEqual(self.names("a"), [])
        self.assertEqual(self.names(""), [])
        self.assertEqual(self.names("adapter", viewer=AnonymousUser()), [])

    def test_exact_then_prefix_then_rest(self):
        User.objects.create_user("xadapter")
        User.objects.create_user("adapter")  # A different account: case differs
        self.assertEqual(self.names("adapter"), ["adapter", "ADAPTER", "xadapter"])

    def test_filter_works_through_a_relation(self):
        Friendship.objects.create(from_user=self.owner, to_user=self.adapter)
        qs = Friendship.objects.filter(member_search_filter(["dapt"], prefix="to_user__"))
        self.assertEqual(qs.count(), 1)


class FriendListSearchViewTests(MediaTestCase):
    def setUp(self):
        self.adapter = User.objects.create_user("ADAPTER")
        self.asker = User.objects.create_user("adamant_asker")
        self.waiting = User.objects.create_user("adaline")
        self.friend.profile.display_name = "Adam Friendly"
        self.friend.profile.save()
        Friendship.objects.create(from_user=self.owner, to_user=self.friend, status=Friendship.ACCEPTED)
        Friendship.objects.create(from_user=self.asker, to_user=self.owner)  # They asked me
        Friendship.objects.create(from_user=self.owner, to_user=self.waiting)  # I asked them
        self.login(self.owner)

    def search(self, query):
        return self.client.get(reverse("friend_list"), {"q": query})

    def test_page_without_query_has_search_box_and_no_results_section(self):
        response = self.client.get(reverse("friend_list"))
        self.assertContains(response, 'data-testid="friend-search"')
        self.assertContains(response, 'name="q"')
        self.assertNotContains(response, 'data-testid="search-results"')
        self.assertContains(response, "Adam Friendly")

    def test_lowercase_search_finds_uppercase_member_with_add_button(self):
        response = self.search("adapter")
        self.assertContains(response, 'data-testid="search-results"')
        results = response.context["search_results"]
        self.assertEqual([(r["user"].username, r["state"]) for r in results], [("ADAPTER", "none")])
        self.assertContains(response, 'name="username" value="ADAPTER"')
        self.assertContains(response, "Add friend")
        # The Add button comes back to the same search.
        self.assertContains(response, f'name="next" value="{reverse('friend_list')}?q=adapter"')

    def test_friend_status_drives_each_result(self):
        response = self.search("ADA")
        states = {r["user"].username: r["state"] for r in response.context["search_results"]}
        self.assertEqual(
            states, {"ADAPTER": "none", "adamant_asker": "received", "adaline": "sent"}
        )
        self.assertContains(response, "Accept request")
        self.assertContains(response, "Request sent")

    def test_friends_are_filtered_on_the_left_not_repeated_on_the_right(self):
        response = self.search("adam fri")
        self.assertEqual(list(response.context["friends"]), [self.friend])
        self.assertEqual(response.context["search_results"], [])
        self.assertContains(response, "Showing friends matching “adam fri”")

        response = self.search("adapter")
        self.assertEqual(list(response.context["friends"]), [])
        self.assertContains(response, "None of your friends match “adapter”.")

    def test_short_query_filters_friends_but_does_not_list_everyone(self):
        response = self.search("a")
        self.assertTrue(response.context["search_too_short"])
        self.assertEqual(response.context["search_results"], [])
        self.assertContains(response, "Type at least 2 characters to search everyone.")
        self.assertEqual(list(response.context["friends"]), [self.friend])

    def test_no_match_message_and_query_is_escaped(self):
        response = self.search("<script>zz")
        self.assertContains(response, "No one else matches")
        self.assertNotContains(response, "<script>zz")
        self.assertContains(response, "&lt;script&gt;zz")

    def test_adding_from_results_and_accepting_return_to_search(self):
        next_url = reverse("friend_list") + "?q=adapter"
        response = self.client.post(
            reverse("friend_request_send"), {"username": "ADAPTER", "next": next_url}
        )
        self.assertRedirects(response, next_url)
        self.assertTrue(
            Friendship.objects.filter(from_user=self.owner, to_user=self.adapter, status=Friendship.PENDING).exists()
        )
        self.client.post(reverse("friend_request_send"), {"username": "adamant_asker", "next": next_url})
        self.assertTrue(are_friends(self.owner, self.asker))

    def test_search_needs_login(self):
        self.client.logout()
        self.assertEqual(self.search("adapter").status_code, 302)


class AddByUsernameCaseTests(MediaTestCase):
    def form(self, username, user=None):
        return FriendRequestForm({"username": username}, user=user or self.owner)

    def test_any_capitalisation_and_at_sign(self):
        target = User.objects.create_user("ADAPTER")
        for typed in ("adapter", "Adapter", "@adapter", "  ADAPTER "):
            form = self.form(typed)
            self.assertTrue(form.is_valid(), typed)
            self.assertEqual(form.cleaned_data["target"], target)

    def test_exact_match_wins_when_capitalisations_collide(self):
        upper = User.objects.create_user("ADAPTER")
        lower = User.objects.create_user("adapter")
        form = self.form("ADAPTER")
        self.assertTrue(form.is_valid())
        self.assertEqual(form.cleaned_data["target"], upper)
        form = self.form("adapter")
        self.assertTrue(form.is_valid())
        self.assertEqual(form.cleaned_data["target"], lower)

    def test_ambiguous_capitalisation_asks_to_pick_instead_of_crashing(self):
        User.objects.create_user("ADAPTER")
        User.objects.create_user("adapter")
        form = self.form("Adapter")
        self.assertFalse(form.is_valid())
        self.assertIn("More than one account matches", form.errors["username"][0])
        # Through the view: a friendly message, not a 500.
        self.login(self.owner)
        response = self.client.post(reverse("friend_request_send"), {"username": "Adapter"}, follow=True)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "More than one account matches")
        self.assertFalse(Friendship.objects.exists())

    def test_unknown_inactive_and_self(self):
        User.objects.create_user("ghost", is_active=False)
        self.assertIn("No account found", self.form("ghost").errors["username"][0])
        self.assertIn("No account found", self.form("nobody").errors["username"][0])
        self.assertIn("can't add yourself", self.form("OWNER").errors["username"][0])
