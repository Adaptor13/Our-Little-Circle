"""Share links: the "Copy link" button, and visitors from a shared link who
log in or sign up landing back on the outing, without gaining access."""

import uuid
from urllib.parse import quote

from django.contrib.auth import get_user_model
from django.urls import reverse

from outings.models import JoinRequest, Outing
from outings.views import AUTH_RETURN_SESSION_KEY

from .helpers import PASSWORD, MediaTestCase

User = get_user_model()


def login_url(next_url):
    return f"{reverse('login')}?next={quote(next_url)}"


class ShareLinkRenderingTests(MediaTestCase):
    def setUp(self):
        self.public = self.make_outing(title="Open hike", visibility=Outing.PUBLIC)
        self.private = self.make_outing(title="Secret dinner")

    def test_owner_sees_absolute_share_link_and_copy_button(self):
        self.login(self.owner)
        response = self.client.get(self.public.get_absolute_url())
        share_url = f"http://testserver/{self.public.public_id}/"
        self.assertEqual(response.context["share_url"], share_url)
        self.assertContains(response, 'data-testid="share-link"')
        self.assertContains(response, f'value="{share_url}"')
        self.assertContains(response, 'data-copy-target="shareUrl"')
        self.assertContains(response, 'data-copied-text="Copied!"')
        self.assertContains(response, "Copy link")
        self.assertContains(response, "Anyone with the link can see this outing")
        self.assertNotContains(response, f"/{self.public.pk}/\"")

    def test_private_outing_explains_who_can_open_the_link(self):
        self.login(self.owner)
        response = self.client.get(self.private.get_absolute_url())
        self.assertContains(response, "This outing is private")
        self.assertContains(response, reverse("invite_member", args=[self.private.public_id]))

    def test_members_see_share_link(self):
        self.private.invited_members.add(self.friend)
        self.login(self.friend)
        self.assertContains(self.client.get(self.private.get_absolute_url()), 'data-testid="share-link"')

    def test_non_members_and_anonymous_do_not(self):
        self.login(self.stranger)
        self.assertNotContains(self.client.get(self.public.get_absolute_url()), 'data-testid="share-link"')
        self.client.logout()
        self.assertNotContains(self.client.get(self.public.get_absolute_url()), 'data-testid="share-link"')

    def test_share_url_respects_https(self):
        self.login(self.owner)
        response = self.client.get(self.public.get_absolute_url(), secure=True)
        self.assertTrue(response.context["share_url"].startswith("https://testserver/"))


class SharedLinkLoginTests(MediaTestCase):
    def setUp(self):
        self.public = self.make_outing(title="Open hike", visibility=Outing.PUBLIC)
        self.private = self.make_outing(title="Secret dinner")
        self.private.invited_members.add(self.friend)

    def test_anonymous_private_link_redirects_to_login_with_next(self):
        url = self.private.get_absolute_url()
        response = self.client.get(url)
        self.assertRedirects(response, login_url(url), fetch_redirect_response=False)

    def test_unknown_outing_also_redirects_so_existence_is_not_revealed(self):
        url = f"/{uuid.uuid4()}/"
        response = self.client.get(url)
        self.assertRedirects(response, login_url(url), fetch_redirect_response=False)
        # After logging in it is simply not found.
        response = self.client.post(login_url(url), {"username": "stranger", "password": PASSWORD}, follow=True)
        self.assertEqual(response.status_code, 404)

    def test_invited_member_logs_in_and_lands_on_private_outing(self):
        url = self.private.get_absolute_url()
        login_page = self.client.get(self.client.get(url)["Location"])
        self.assertContains(login_page, f'name="next" value="{url}"')
        response = self.client.post(
            login_url(url), {"username": "friend", "password": PASSWORD, "next": url}
        )
        self.assertRedirects(response, url)
        self.assertContains(self.client.get(url), "Secret dinner")

    def test_logging_in_grants_no_access_to_private_outing(self):
        url = self.private.get_absolute_url()
        self.client.get(url)
        response = self.client.post(
            login_url(url), {"username": "stranger", "password": PASSWORD, "next": url}, follow=True
        )
        self.assertEqual(response.status_code, 404)
        self.assertNotContains(response, "Secret dinner", status_code=404)
        self.assertFalse(self.private.can_view(self.stranger))

    def test_public_outing_after_login_offers_join_request_only(self):
        url = self.public.get_absolute_url()
        anon = self.client.get(url)
        self.assertContains(anon, login_url(url))
        self.assertContains(anon, f"{reverse('register')}?next={quote(url)}")
        response = self.client.post(
            login_url(url), {"username": "stranger", "password": PASSWORD, "next": url}, follow=True
        )
        self.assertEqual(response.redirect_chain[-1][0], url)
        self.assertContains(response, "Request to join")
        self.assertFalse(self.public.is_participant(self.stranger))
        self.assertFalse(JoinRequest.objects.exists())

    def test_login_page_carries_next_to_register_link(self):
        url = self.private.get_absolute_url()
        response = self.client.get(login_url(url))
        self.assertContains(response, f"{reverse('register')}?next={quote(url)}")


class SharedLinkRegistrationTests(MediaTestCase):
    def setUp(self):
        self.public = self.make_outing(title="Open hike", visibility=Outing.PUBLIC)
        self.private = self.make_outing(title="Secret dinner")

    def register(self, username="newbie", next_url=None):
        data = {"username": username, "email": f"{username}@example.com", "password1": "a-Strong-pass-42", "password2": "a-Strong-pass-42"}
        target = reverse("register")
        if next_url is not None:
            data["next"] = next_url
            target = f"{target}?next={quote(next_url)}"
        return self.client.post(target, data)

    def test_register_page_keeps_next_in_form_and_login_link(self):
        url = self.public.get_absolute_url()
        response = self.client.get(f"{reverse('register')}?next={quote(url)}")
        self.assertContains(response, f'name="next" value="{url}"')
        self.assertContains(response, login_url(url))

    def test_registering_returns_to_public_outing(self):
        url = self.public.get_absolute_url()
        response = self.register(next_url=url)
        self.assertRedirects(response, url)
        page = self.client.get(url)
        self.assertContains(page, "Open hike")
        self.assertContains(page, "Request to join")

    def test_new_account_cannot_open_private_outing(self):
        url = self.private.get_absolute_url()
        response = self.register(next_url=url)
        self.assertRedirects(response, url, target_status_code=404)
        self.assertTrue(User.objects.filter(username="newbie").exists())

    def test_without_next_goes_to_outing_list(self):
        self.assertRedirects(self.register(), reverse("outing_list"))


class SessionFallbackTests(MediaTestCase):
    """The navbar's Log in / Sign up links carry no next; the session does."""

    def setUp(self):
        self.public = self.make_outing(title="Open hike", visibility=Outing.PUBLIC)
        self.url = self.public.get_absolute_url()

    def test_viewing_shared_outing_remembers_it(self):
        self.client.get(self.url)
        self.assertEqual(self.client.session[AUTH_RETURN_SESSION_KEY], self.url)

    def test_plain_login_returns_to_remembered_outing_once(self):
        self.client.get(self.url)
        response = self.client.post(reverse("login"), {"username": "stranger", "password": PASSWORD})
        self.assertRedirects(response, self.url)
        self.assertNotIn(AUTH_RETURN_SESSION_KEY, self.client.session)

        self.client.logout()
        response = self.client.post(reverse("login"), {"username": "stranger", "password": PASSWORD})
        self.assertRedirects(response, "/")

    def test_plain_register_returns_to_remembered_outing(self):
        self.client.get(self.url)
        response = self.client.post(
            reverse("register"),
            {"username": "newbie", "email": "newbie@example.com", "password1": "a-Strong-pass-42", "password2": "a-Strong-pass-42"},
        )
        self.assertRedirects(response, self.url)
        self.assertNotIn(AUTH_RETURN_SESSION_KEY, self.client.session)

    def test_explicit_next_beats_session(self):
        self.client.get(self.url)
        response = self.client.post(
            reverse("login"),
            {"username": "stranger", "password": PASSWORD, "next": reverse("friend_list")},
        )
        self.assertRedirects(response, reverse("friend_list"))
        self.assertNotIn(AUTH_RETURN_SESSION_KEY, self.client.session)

    def test_unsafe_session_value_is_ignored(self):
        session = self.client.session
        session[AUTH_RETURN_SESSION_KEY] = "https://evil.example/phish"
        session.save()
        response = self.client.post(reverse("login"), {"username": "stranger", "password": PASSWORD})
        self.assertRedirects(response, "/")


class OpenRedirectTests(MediaTestCase):
    EVIL = [
        "https://evil.example/",
        "//evil.example/",
        "http:evil.example",
        "\\\\evil.example",
        "/\\evil.example",
        "javascript:alert(1)",
    ]

    def test_login_ignores_external_next(self):
        for evil in self.EVIL:
            self.client.logout()
            response = self.client.post(
                f"{reverse('login')}?next={quote(evil)}",
                {"username": "stranger", "password": PASSWORD, "next": evil},
            )
            self.assertRedirects(response, "/", msg_prefix=evil, fetch_redirect_response=False)

    def test_register_ignores_external_next(self):
        for i, evil in enumerate(self.EVIL):
            self.client.logout()
            response = self.client.post(
                f"{reverse('register')}?next={quote(evil)}",
                {"username": f"user{i}", "email": f"user{i}@example.com", "password1": "a-Strong-pass-42",
                 "password2": "a-Strong-pass-42", "next": evil},
            )
            self.assertRedirects(response, reverse("outing_list"), msg_prefix=evil)

    def test_register_page_does_not_echo_external_next(self):
        response = self.client.get(f"{reverse('register')}?next={quote(self.EVIL[0])}")
        self.assertNotContains(response, "evil.example")

    def test_signed_in_user_visiting_register_is_redirected_safely(self):
        self.login(self.stranger)
        response = self.client.get(f"{reverse('register')}?next={quote(self.EVIL[0])}")
        self.assertRedirects(response, reverse("outing_list"))
