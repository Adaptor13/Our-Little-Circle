# 2026-12-09: A richer signed-out hero, and a signed-in list that goes straight to the outings

> The hero's look was replaced on 2026-12-14: see `2026-12-14-immersive-landing-hero.md`. Who sees it is unchanged.

## Goal

The outing list (`/`) doubles as the landing page. Signed-out visitors should get a welcome hero that feels a little richer while the page background stays clean and solid. Signed-in members should skip the marketing and land on a plain header, the search and filter bar, and their outings. The work ran as two Ralph Loop passes, logged as Iterations 5 and 6 in `docs/ralph-ui-log.md`, with the `frontend-design` and `impeccable` skills as yardsticks. The project has no PRODUCT.md or DESIGN.md, so the tokens in `app.css` and CLAUDE.md's UI layer were the authority.

## What changed

### Who sees the hero (`outing_list` view)
- `is_filtered` is true for a search, the Public/Private segment, or any advanced filter.
  - "Mine" is a *view* of your own outings, not a filter, so an empty "Mine" still says "You haven't organized anything yet" and offers **Plan your first outing**.
  - `is_filtered` now drives "N outings match your filters", **Clear filters** and the "No outings match these filters." empty state. Before, the Public/Private segment didn't count.
- `show_landing_hero` = signed out **and** not filtering **and** on the "All" view.
  - **Members never see the hero.** They get the `<h1>` "Outings" (or "My outings") with a one-line subtitle, then the filter bar 24 px below.
  - **Visitors who start searching** lose the hero too, so results aren't pushed below the fold.

### The hero (`outing_list.html`, `app.css`)
- The hero is now a **lichen band** on the solid fog page:
  - `--olc-brand-soft` background, a 1px lichen border, the 14 px card radius and responsive padding;
  - the pine 4-step panel inside it steps down to the 10 px radius.
- **Texture, inside the hero only:**
  - `.hero-texture` is an empty `aria-hidden` layer behind the content. It is filled with fern and *masked* by the existing `img/contours-hero.svg` artwork, so the pine panel's contour lines appear to carry on, very faintly, across the band.
  - A radial-gradient **mask** feathers it: strongest around the panel (behind it on phones), fading to nothing under the headline. The gradient is never painted as a fill, so the rule against decorative gradients still holds.
  - Peak strength is about 7.8% fern.
  - **Fail-safe:** the texture is `display: none` unless `@supports (mask-image)` passes, because an unmasked fern layer would be a solid green block. It is also off under `forced-colors`.
- **One `<h1>`:** next to the hero, the directory heading is an `<h2>` "Public outings" ("Ask to join any of these. Log in to see outings you've been invited to.").
- **No duplicate call to action:** under the hero, the empty directory is text only, because the hero already has **Create an account**.
- **Polish from Loop 2:**
  - The lead uses `--olc-text`.
  - The grid is `1fr 1fr` at `lg`, so the step text doesn't wrap into one-word lines.
  - `text-wrap: balance` on the headline, and `pretty` on the lead and steps.
  - Full-width buttons below 576 px.

## Why

- **Solid page, texture in one place:** the brief asked for it, and it matches the identity rules: one bold element, flat surfaces, depth from borders. Reusing the product's own topographic art keeps the hero specific to a park-day app instead of a generic wash.
- **Contrast was measured, not assumed.** Over the worst-case textured background `rgb(216, 229, 218)`:
  - pine headline: **9.48:1**;
  - the old muted lead: **4.38:1**, which fails AA, so the lead now uses `--olc-text` at **9.19:1**.

  On plain lichen the figures are 10.48, 4.85 and 10.17.
- **Hiding the hero while searching** respects intent: someone typing in the search box wants results, not the pitch again.
- **One `<h1>`** gives screen-reader and search outlines a clear page title.

## Tests
- New `outings/tests/test_landing.py` (16 tests):
  - **Signed out:**
    - the hero, the four steps, the texture layer, and sign-up;
    - exactly one `h1` with the directory as an `h2`;
    - hero → header → filters order;
    - an empty directory without a second sign-up button;
    - search, Public, status or "show" hiding the hero;
    - invalid filter values keeping it;
    - a typed `?visibility=mine` URL;
    - the no-match state;
    - the mobile button hook.
  - **CSS guards:** the texture is hidden outside `@supports` and under `forced-colors`, and the `body` background stays solid.
  - **Signed in:**
    - no hero or marketing copy;
    - the header leads straight into the filter bar with no section in between;
    - "Mine" is not a filter, and empty "Mine" shows Plan your first outing;
    - the hero returns after logout.
- Full suite: **409 tests pass**. `makemigrations --check`: no changes.
- Browser checks at 1280 and 390 px in Chromium (Playwright, scratch DB):
  - for signed out, signed out searching, signed out with no match, and signed in "All" and "Mine": one `h1`, 0 px horizontal overflow, `body` is `rgb(242, 244, 241)`, the texture sits inside the hero's box, and there are no console errors;
  - spacing: hero → header 48 px (24 px on phones), header → filter bar 24 px.

## Also fixed
- The Friends page search hint had been removed from `friend_list.html`, but the input still had `aria-describedby="friendSearchHelp"`, pointing at nothing, and one test still asserted the hint. The dangling reference and the stale assertion are gone. The removal itself was kept.

## Not changed
- At 390 px on Windows Chromium, long pages show a 15 px scrollbar. That narrows the signed-out navbar enough that "Log in / Sign up" wraps onto a second row. Phones use overlay scrollbars, and this predates the change.
