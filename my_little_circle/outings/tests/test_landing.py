"""The outing list as a landing page: signed-out visitors get the welcome hero,
signed-in members go straight to their outings, and searching hides the hero."""

import re

from django.urls import reverse

from outings.models import Outing

from .helpers import MediaTestCase

HERO_HEADLINE = "Pick a day, pick a place, bring your people."


def h1_count(response):
    return len(re.findall(r"<h1[\s>]", response.content.decode()))


class SignedOutLandingTests(MediaTestCase):
    def setUp(self):
        self.make_outing(title="Open hike", visibility=Outing.PUBLIC)

    def get(self, **params):
        return self.client.get(reverse("outing_list"), params)

    def test_hero_with_steps_texture_and_sign_up(self):
        response = self.get()
        self.assertTrue(response.context["show_landing_hero"])
        self.assertFalse(response.context["is_filtered"])
        self.assertContains(response, 'data-testid="landing-hero"')
        self.assertContains(response, 'class="hero hero-band')
        self.assertContains(response, HERO_HEADLINE)
        self.assertContains(response, '<div class="hero-texture" aria-hidden="true"></div>', html=False)
        for step in ("Suggest an outing", "Invite your circle", "Vote on what to do", "Meet up"):
            self.assertContains(response, step)
        self.assertContains(response, reverse("register"))
        self.assertContains(response, "Open hike")

    def test_one_h1_and_directory_heading_is_h2(self):
        response = self.get()
        self.assertEqual(h1_count(response), 1)
        self.assertContains(response, f'<h1 id="hero-title">{HERO_HEADLINE}</h1>', html=False)
        self.assertContains(response, '<h2 class="page-title">Public outings</h2>', html=False)
        self.assertContains(response, "Log in to see outings you've been invited to.")

    def test_hero_comes_before_header_and_filters(self):
        html = self.get().content.decode()
        self.assertLess(html.index('data-testid="landing-hero"'), html.index('data-testid="list-header"'))
        self.assertLess(html.index('data-testid="list-header"'), html.index('data-testid="outing-filters"'))

    def test_empty_directory_does_not_repeat_the_sign_up_button(self):
        Outing.objects.all().delete()
        response = self.get()
        self.assertContains(response, 'data-testid="landing-hero"')
        self.assertContains(response, "Public outings will show up here as soon as someone shares one.")
        # Only the hero's own "Create an account" button; the navbar says "Sign up".
        self.assertContains(response, "Create an account", count=1)

    def test_searching_or_filtering_hides_the_hero(self):
        for params in ({"q": "hike"}, {"visibility": "public"}, {"status": Outing.PLANNED}, {"show": "all"}):
            response = self.get(**params)
            self.assertFalse(response.context["show_landing_hero"], params)
            self.assertTrue(response.context["is_filtered"], params)
            self.assertNotContains(response, 'data-testid="landing-hero"')
            self.assertNotContains(response, HERO_HEADLINE)
            self.assertEqual(h1_count(response), 1, params)
            self.assertContains(response, '<h1 class="page-title">Outings</h1>', html=False)
            self.assertContains(response, "match your filters")

    def test_invalid_filter_values_still_show_the_hero(self):
        response = self.get(visibility="bogus", date_from="not-a-date")
        self.assertTrue(response.context["show_landing_hero"])

    def test_hand_typed_mine_view_signed_out(self):
        # "Mine" isn't offered signed out; a typed URL gets a plain empty list.
        response = self.get(visibility="mine")
        self.assertFalse(response.context["show_landing_hero"])
        self.assertEqual(h1_count(response), 1)
        self.assertContains(response, "No outings are available yet.")
        self.assertContains(response, reverse("register"))

    def test_filtered_with_no_results(self):
        response = self.get(q="zzz-nothing")
        self.assertNotContains(response, 'data-testid="landing-hero"')
        self.assertContains(response, "0 outings match your filters")
        self.assertContains(response, "No outings match these filters.")
        self.assertContains(response, "Clear filters")

    def test_hero_buttons_share_a_row_class_for_mobile_sizing(self):
        self.assertContains(self.get(), 'class="hero-actions d-flex flex-wrap gap-2"')


class HeroTextureCssTests(MediaTestCase):
    """The texture is a fern fill shaped by a mask. Without mask support it
    would paint a solid fern block over the hero, so it must stay hidden by
    default and only be switched on inside the @supports guard."""

    def css(self):
        from pathlib import Path

        path = Path(__file__).resolve().parents[1] / "static" / "outings" / "css" / "app.css"
        return path.read_text(encoding="utf-8")

    def test_texture_hidden_unless_masks_are_supported(self):
        css = self.css()
        hidden = css.index(".hero-texture { display: none; }")
        guard = css.index('@supports ((mask-image: url("")) or (-webkit-mask-image: url("")))')
        shown = css.index("display: block; position: absolute; inset: 0;", guard)
        self.assertLess(hidden, guard)
        self.assertLess(guard, shown)
        self.assertIn("@media (forced-colors: active) { .hero-texture { display: none; } }", css)

    def test_page_background_stays_solid(self):
        # The texture lives on the hero only; body keeps the solid fog token.
        css = self.css()
        self.assertIn("--bs-body-bg: var(--olc-bg);", css)
        self.assertNotRegex(css, r"body\s*\{[^}]*background-image")


class SignedInListTests(MediaTestCase):
    def setUp(self):
        self.outing = self.make_outing(title="Team picnic")
        self.login(self.owner)

    def get(self, **params):
        return self.client.get(reverse("outing_list"), params)

    def test_no_marketing_hero_for_members(self):
        response = self.get()
        self.assertFalse(response.context["show_landing_hero"])
        for absent in ('data-testid="landing-hero"', HERO_HEADLINE, "hero-texture", "Create an account", "How it works"):
            self.assertNotContains(response, absent)
        self.assertContains(response, "Team picnic")

    def test_streamlined_header_leads_straight_into_filters(self):
        html = self.get().content.decode()
        self.assertEqual(len(re.findall(r"<h1[\s>]", html)), 1)
        self.assertIn('<h1 class="page-title">Outings</h1>', html)
        self.assertIn("Everything you've been invited to", html)
        header = html.index('data-testid="list-header"')
        filters = html.index('data-testid="outing-filters"')
        self.assertLess(header, filters)
        # Nothing but the header sits between the page start and the filter bar.
        main = html[html.index('id="main"') if 'id="main"' in html else 0:filters]
        self.assertNotIn("<section", main)
        # Phones get New outing in the header (the navbar has it from sm up).
        self.assertIn('btn btn-primary d-sm-none', html)

    def test_mine_view_is_not_a_filter(self):
        response = self.get(visibility="mine")
        self.assertContains(response, '<h1 class="page-title">My outings</h1>', html=False)
        self.assertNotContains(response, 'data-testid="landing-hero"')
        self.assertFalse(response.context["is_filtered"])
        self.assertNotContains(response, "match your filters")
        Outing.objects.all().delete()
        response = self.get(visibility="mine")
        self.assertContains(response, "You haven't organized anything yet.")
        self.assertContains(response, "Plan your first outing")

    def test_member_with_no_outings_gets_plan_your_first(self):
        Outing.objects.all().delete()
        response = self.get()
        self.assertNotContains(response, 'data-testid="landing-hero"')
        self.assertContains(response, "Plan your first outing")

    def test_logging_out_brings_the_hero_back(self):
        self.client.logout()
        self.assertContains(self.get(), 'data-testid="landing-hero"')
