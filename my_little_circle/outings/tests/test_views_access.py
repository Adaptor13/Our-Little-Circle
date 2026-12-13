"""Access control: who may see or change what."""

from django.urls import reverse

from outings.models import Activity, JoinRequest, Outing, OutingImage

from .helpers import MediaTestCase


class DetailAccessTests(MediaTestCase):
    def setUp(self):
        self.private = self.make_outing(title="Secret dinner")
        self.public = self.make_outing(title="Open hike", visibility=Outing.PUBLIC)

    def url(self, outing):
        return reverse("outing_detail", args=[outing.public_id])

    def test_anonymous_public_ok_private_asks_to_log_in(self):
        self.assertEqual(self.client.get(self.url(self.public)).status_code, 200)
        response = self.client.get(self.url(self.private))
        self.assertRedirects(
            response, f"{reverse('login')}?next={self.url(self.private)}",
            fetch_redirect_response=False,
        )
        self.assertNotContains(response, "Secret dinner", status_code=302)

    def test_stranger_gets_404_for_private(self):
        self.login(self.stranger)
        self.assertEqual(self.client.get(self.url(self.private)).status_code, 404)

    def test_owner_and_invited_can_view_private(self):
        self.private.invited_members.add(self.friend)
        for user in (self.owner, self.friend):
            self.login(user)
            response = self.client.get(self.url(self.private))
            self.assertContains(response, "Secret dinner")

    def test_owner_sees_organizer_tools(self):
        self.login(self.owner)
        self.assertContains(self.client.get(self.url(self.public)), "Organizer tools")

    def test_non_owner_does_not_see_organizer_tools(self):
        self.login(self.stranger)
        response = self.client.get(self.url(self.public))
        self.assertNotContains(response, "Organizer tools")
        self.assertContains(response, "Request to join")


class ListAccessTests(MediaTestCase):
    def test_list_hides_private_from_strangers(self):
        self.make_outing(title="Secret dinner")
        self.make_outing(title="Open hike", visibility=Outing.PUBLIC)
        self.login(self.stranger)
        response = self.client.get(reverse("outing_list"))
        self.assertContains(response, "Open hike")
        self.assertNotContains(response, "Secret dinner")

    def test_mine_filter(self):
        self.make_outing(title="Mine")
        self.make_outing(owner=self.friend, title="Theirs", visibility=Outing.PUBLIC)
        self.login(self.owner)
        response = self.client.get(reverse("outing_list"), {"visibility": "mine"})
        self.assertContains(response, "Mine")
        self.assertNotContains(response, "Theirs")

    def test_mine_filter_anonymous_is_empty(self):
        self.make_outing(title="Open", visibility=Outing.PUBLIC)
        response = self.client.get(reverse("outing_list"), {"visibility": "mine"})
        self.assertContains(response, "No outings are available yet.")

    def test_unknown_filter_falls_back_to_all(self):
        response = self.client.get(reverse("outing_list"), {"visibility": "bogus"})
        self.assertEqual(response.context["selected_visibility"], "all")


class LoginRequiredTests(MediaTestCase):
    def test_anonymous_redirected_to_login(self):
        outing = self.make_outing(visibility=Outing.PUBLIC)
        urls = [
            reverse("outing_create"),
            reverse("outing_update", args=[outing.public_id]),
            reverse("activity_create", args=[outing.public_id]),
            reverse("invite_member", args=[outing.public_id]),
            reverse("join_request_list", args=[outing.public_id]),
        ]
        for url in urls:
            response = self.client.get(url)
            self.assertEqual(response.status_code, 302, url)
            self.assertTrue(response["Location"].startswith(reverse("login")), url)


class OwnerOnlyTests(MediaTestCase):
    def setUp(self):
        self.outing = self.make_outing(visibility=Outing.PUBLIC)
        self.outing.invited_members.add(self.friend)
        self.login(self.friend)  # a participant, but not the owner

    def test_non_owner_gets_404_on_owner_views(self):
        photo = OutingImage.objects.create(outing=self.outing, image="outing_images/x.png")
        request = JoinRequest.objects.create(outing=self.outing, user=self.stranger)
        o = self.outing.public_id
        cases = [
            ("get", reverse("outing_update", args=[o])),
            ("post", reverse("outing_delete", args=[o])),
            ("post", reverse("outing_memory_delete", args=[o, photo.id])),
            ("get", reverse("invite_member", args=[o])),
            ("get", reverse("join_request_list", args=[o])),
            ("post", reverse("review_join_request", args=[o, request.id])),
            ("post", reverse("remove_member", args=[o, self.friend.id])),
        ]
        for method, url in cases:
            response = getattr(self.client, method)(url, {"action": "approve"})
            self.assertEqual(response.status_code, 404, url)

        self.assertTrue(Outing.objects.filter(public_id=o).exists())
        self.assertTrue(OutingImage.objects.filter(pk=photo.pk).exists())
        request.refresh_from_db()
        self.assertEqual(request.status, JoinRequest.PENDING)

    def test_post_only_views_reject_get(self):
        activity = Activity.objects.create(outing=self.outing, name="Hike")
        o = self.outing.public_id
        urls = [
            reverse("outing_delete", args=[o]),
            reverse("vote_activity", args=[activity.id]),
            reverse("join_outing", args=[o]),
            reverse("activity_delete", args=[activity.id]),
            reverse("remove_member", args=[o, self.friend.id]),
        ]
        for url in urls:
            self.assertEqual(self.client.get(url).status_code, 405, url)


class ParticipantOnlyTests(MediaTestCase):
    def setUp(self):
        self.outing = self.make_outing(visibility=Outing.PUBLIC)
        self.activity = Activity.objects.create(outing=self.outing, name="Hike")

    def test_stranger_cannot_suggest_or_vote(self):
        self.login(self.stranger)
        self.assertEqual(
            self.client.get(reverse("activity_create", args=[self.outing.public_id])).status_code,
            404,
        )
        self.assertEqual(
            self.client.post(reverse("vote_activity", args=[self.activity.id])).status_code,
            404,
        )
        self.assertFalse(self.activity.votes.exists())

    def test_pending_requester_cannot_vote(self):
        JoinRequest.objects.create(outing=self.outing, user=self.stranger)
        self.login(self.stranger)
        response = self.client.post(reverse("vote_activity", args=[self.activity.id]))
        self.assertEqual(response.status_code, 404)

    def test_activity_delete_only_owner_or_suggester(self):
        self.outing.invited_members.add(self.friend, self.stranger)
        activity = Activity.objects.create(
            outing=self.outing, name="Swim", suggested_by=self.friend
        )
        self.login(self.stranger)
        url = reverse("activity_delete", args=[activity.id])
        self.assertEqual(self.client.post(url).status_code, 404)
        self.login(self.friend)
        self.assertEqual(self.client.post(url).status_code, 302)
        self.assertFalse(Activity.objects.filter(pk=activity.pk).exists())

    def test_join_private_outing_404(self):
        private = self.make_outing(title="Private")
        self.login(self.stranger)
        response = self.client.post(reverse("join_outing", args=[private.public_id]))
        self.assertEqual(response.status_code, 404)
        self.assertFalse(JoinRequest.objects.exists())

    def test_open_redirect_is_blocked(self):
        self.login(self.stranger)
        response = self.client.post(
            reverse("join_outing", args=[self.outing.public_id]),
            {"next": "https://evil.example.com/"},
        )
        self.assertEqual(response["Location"], reverse("outing_list"))
