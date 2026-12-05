# 2026-12-05: UI polish (Ralph Loop)

Decision log for the visual and UX pass over Our Little Circle. The work ran as a Ralph Loop: three review-and-improve iterations and a documentation pass, then a fourth pass. That last pass was an audit with the **frontend-design** skill to remove generic "AI slop" and give the app its own identity. Each iteration took screenshots, scored the pages against a rubric, fixed the highest-impact problems, and checked again. The full working notes for each round are in [`ralph-ui-log.md`](ralph-ui-log.md). This file is the summary.

## Goal and quality bar

The goal was to make the app look and feel like a real product instead of a tutorial project. Every page was scored against this rubric:

| Code | Criterion |
|---|---|
| R1 | Looks like a real product |
| R2 | Consistent spacing and layout |
| R3 | Professional palette and typography |
| R4 | A first-time user knows what to do |
| R5 | Nothing feels randomly placed |
| R6 | Works on desktop and mobile |
| R7 | Loading, empty and error states |
| R8 | Navigation: branding, quick create, account |
| R9 | Outing cards and detail: privacy, status, membership, map |
| R10 | Voting gives clear counts and feedback |
| R11 | Banner, gallery and FilePond polish |

Iterations 1–3 used this rubric and real screenshots as the yardstick. Iteration 4 added the frontend-design skill's checklist of generated-UI tells (see below).

## How quality was verified

- **Isolated demo data.** A `demo_settings.py` in the session scratchpad points at its own SQLite file and media folder, so the real `db.sqlite3` and `media/` were never touched. A seed script creates 4 users (alice, ben, chloe, dan) and 5 outings that cover every state: gallery plus captions, banner only, ranked voting, multiple voting, a multi-day outing, and a past completed outing. It also creates votes, comments, a pending join request, friendships and notifications.
- **Playwright screenshots** at 1280 px (desktop) and 390 px (phone), before and after each round. The browser cache was turned off through CDP so stale CSS couldn't hide changes. Screenshots are saved in `myworld/.playwright-mcp/`, which git ignores.
- **Overflow measurement.** `scrollWidth − clientWidth` was checked on every page at both widths, and must be 0.
- **Role coverage.** The detail page was viewed as the owner, a participant, a visitor with a pending request, a visitor without one, and a signed-out user.
- **Real interactions in the browser:** voting, ranked ballots, thumbnail sync, removing a gallery photo, accepting a friend, inviting with friend checkboxes, and opening a notification.
- **DEBUG off.** A second server ran with `DEBUG=False --insecure` to check the real 404 page.
- **Automated checks every round:** `manage.py test` (302 tests pass), `manage.py check`, and `makemigrations --check`.

## Iteration 1: foundation (design system, navigation, cards, auth)

**Found:**
- Stock Bootstrap blue clashed with the brand, and there was no type scale.
- The header duplicated "create" with two different labels. It used a yellow warning-style bell and had no account menu.
- List cards had 5–6 equal-weight buttons, including Delete. Raw coordinates appeared as place names.
- Signed-out visitors got no explanation of what the app is.
- The auth pages were bare forms.

**Improved:**
- **Design system.** `outings/static/outings/css/app.css` defines teal and coral tokens mapped onto Bootstrap's CSS variables, a system font stack, pills, surfaces, empty states, toasts, avatars, skeletons, and `prefers-reduced-motion` support.
- **Inline icon and avatar tags.** `{% icon %}` and `{% avatar %}` need no extra dependency.
- **`app.js`.** Submit buttons show a busy state and can't be double-posted. Toasts auto-dismiss. Filters can auto-submit, and destructive actions can ask for confirmation.
- **Header.** It's sticky, with a logo mark, active states, one **New outing** button, a bell with a count, and an account dropdown.
- **Signed-out home.** A hero section plus a how-it-works strip.
- **Cards.** A cover image, privacy and status pills, a date line, your membership status, one primary action, and an overflow menu that holds the destructive actions.
- **Auth pages.** A branded card, a password show/hide toggle, an error summary, and the username is kept after a failed login.

**Verified:**
- R1, R3, R4, R5, R8 and R9 pass for the list and auth pages, with no overflow at 390 px.
- A bug was caught by measurement: placeholder-cover pill icons rendered at 40 px. Fixed with a child selector.

## Iteration 2: outing detail page and create/edit form

**Found:**
- The meeting place showed raw coordinates above a blank iframe about 400 px tall.
- Organizer tools were six equal buttons, with Delete at the same weight as Edit.
- Voting rows had no visual weight. The carousel caption was a full-width black bar.
- On mobile, the join and organizer actions only appeared after the whole activity list.
- The form was one long column. FilePond's label ran together ("browseWide…"), the gallery-remove buttons were detached from their photos, and inputs were grey on white.

**Improved:**
- **Detail layout.** A hero (banner, then gallery, then a tinted placeholder), followed by the pills, the title and the organizer avatar. Below that, a facts grid (when, time, reminder) that turns into a compact list on phones, and a mobile-only action row.
- **Gallery.** Built as a partial with a caption over a gradient, a photo counter, and a thumbnail strip kept in sync by `app.js`.
- **Meeting place.** A card with "Pinned location" for coordinates and an "approximate" note for geocoded places. The map embed sits on a striped "Loading map…" fallback, and the buttons have icons.
- **Voting.** A proportional vote meter (the view passes `top_score`), a Leading pill, and a tint plus "✓ Voted" on your own vote with `aria-pressed`. Ranked mode has "Rank…" selects and a save bar. Comments expand as a threaded list with avatars. Delete is a quiet trash icon with a confirmation.
- **Sticky sidebar.** Organizer tools have one primary action, with Archive and Delete tucked into a footer. A role-aware RSVP card, and a people list with avatars, roles and a confirm-to-remove button.
- **Form.** Five numbered sections. Privacy is chosen with radio cards that explain each option. One error summary, with invalid fields outlined through `:has()`. A sticky action bar.
- **Gallery editor.** Each card has its own Remove button (a `formaction` submit, so it needs no JS), a Cover badge that follows drag order, and a grip handle.
- **FilePond.** A themed drop zone, proper idle and error labels, and red invalid items.
- Anchors clear the sticky header thanks to `scroll-padding-top`.

**Verified:**
- All roles render at both widths with no overflow.
- A vote moved and Leading switched rows. A thumbnail click activated the right slide. Removing a photo through `formaction` worked. The Google map rendered over its fallback.
- Two overflow bugs in the sticky action bar (4 px, then 832 px) were caught by measurement. They were fixed with a box-shadow plus clip-path full-bleed.
- One test was updated on purpose: the detail page now shows 12-hour time ("Starts 7:15 PM") to match the list cards.

## Iteration 3: remaining pages, error pages, cross-page sweep

**Found:**
- Leaflet's blue pins clashed with the palette. The map list repeated raw coordinates and sat below the map, off-screen on desktop.
- "Unfriend" was a red underlined link with no confirmation, and none of these pages had avatars.
- Notifications showed unread items as yellow warning rows with no icons.
- Join requests gave Approve and Reject equal weight.
- The invite page told alice to "add friends" even though all her friends were already members.
- There was no custom 404 or 500 page.
- Cards with zero ideas still showed an expandable "(0)" toggle.

**Improved:**
- **Map.** The map and an "On the map" list sit side by side, with coral numbered pins that match the list numbers. The view adds a `pinned_only` flag so the list says "Pinned location" (the JSON `place` is unchanged because tests rely on it). There's a loading layer, themed popups, and a proper empty state.
- **Shared list layout.** `.row-list` and `.surface-head` give friends, profile, join requests and notifications one consistent look.
- **Notifications.** Each kind has its own icon. Unread rows are tinted and bold, with a coral dot.
- **Profile.** An `avatar-xl` hero and friendship pills.
- **Forms.** Invite, activity and profile-edit share the card-and-action-bar pattern. Invite shows friends as checkbox cards, and a new `has_friends` value makes its copy accurate.
- **Join requests.** Approve is primary. Decline asks for confirmation and warns that the person can't ask again.
- **Error pages.** A branded `templates/404.html` that explains private outings also return 404. A standalone `templates/500.html`, because 500 pages render without context processors.
- **Card cleanup.** Cards with no ideas show a quiet "No activity ideas yet" line instead of the toggle.

**Verified:**
- All 18 page and width combinations return 200 with no overflow, and the 404 page works with DEBUG off.
- Measurement caught a bug: Bootstrap's `m-0 !important` was beating `margin-left: auto` on row actions. Fixed and re-measured.
- End to end: accept a friend, invite them through a check-card, then open a notification. Each step showed the right toast and redirect.
- A grep sweep found no legacy `text-bg-*`, `&larr;`, emoji icons, `list-group`, or `<h2>` page titles left in the templates.

## Iteration 4: frontend-design audit (removing AI slop)

The frontend-design skill describes how generated UIs tend to look. Its tells include a terracotta accent, gradient washes, the "SaaS card kit" (identical rounded cards with soft shadows and hover lifts), tracked all-caps labels, `A · B · C` meta strings, monospace data labels, em-dash fragments, and decorative numbering. The skill also requires a written design plan that is reviewed against the brief before any code. After iterations 1–3 the app still showed many of these tells.

**Audit results:**

| Tell | Where it was | Resolution |
|---|---|---|
| Terracotta or clay accent | Coral `#e9765b` everywhere | A park-day palette: pine, fern, lichen, fog, berry, and **marigold** as the only accent |
| Gradient washes and AI purple | Hero radial gradient, five 135° cover gradients (one purple), purple "Completed" pill | Flat palette tones and generated **contour-line** artwork. Completed is neutral |
| SaaS card kit | The same shadow on every card, a hover lift on every card, the hero as four mini-cards | Hairline borders and no surface shadows, with a radius that steps down by hierarchy. No lift. The hero steps became an ordered list |
| All-caps labels | Hero eyebrow, sidebar titles, fact labels, card dates, Cover badge | Sentence case throughout, plus a `.side-title` with a count chip |
| `·` meta strings | "Who's going · 3", "On the map · 2", request and notification metadata, card time | Commas and count chips. The tested "5 pts · 2 ballots" stays as a data unit |
| Monospace data | Coordinates | Tabular numerals in the body face |
| Default type | Segoe/Inter system stack | **Bricolage Grotesque Variable**: body at normal width, headings at 84%, display at 76%, weight 800 |
| Decorative numbering | Create-form sections 1–5 | Removed, because these are sections, not steps. The hero keeps numbers because that content really is a sequence |
| Stock AI icon | ✨ on "Activity ideas" | The lightbulb, already the app's symbol for ideas |
| Boilerplate copy | "Made for good times together", "without the group-chat chaos", "Create a free account", "Outing updated.", "Unknown action." | Plain, specific copy. "Changes saved." echoes its button. The error says what to do |
| Override fights | `!important` versus `m-0`. Bootstrap's focus style turned inputs grey | Fixed at the source (markup, plus an explicit focus background) |

**Design plan, after self-review.** The subject is friends turning "we should do something" into a date, a place and a plan, so the visual vernacular comes from trail maps. The one bold element is the topographic contour drawing: card and detail covers, and the hero's pine panel. Everything else stays quiet. Marigold marks only "what matters now": the leading idea and its bar, the active nav underline, unread dots, the active map row, and the Cover badge. The first draft kept the hero step cards, which the self-review flagged as the card kit again. They were rebuilt as a plain list.

**Verified:**
- The font loads, checked with `document.fonts.check`.
- 32 views (13 signed-in pages and 3 signed-out pages, each at 1280 px and 390 px) return 200 with no horizontal overflow.
- A grep sweep finds none of the tells above in the CSS or templates.
- Focused inputs compute to white.
- Voting still moves the Leading and own-vote states, and saving shows "Changes saved."
- 302 tests pass, `check` is clean, and there are no pending migrations.

## Decisions and why

- **One typeface from the existing CDN.** Bricolage Grotesque Variable comes from Fontsource on jsDelivr, alongside Bootstrap, FilePond and Leaflet. It stays a front-end asset, so there is still no new Python dependency. Its width axis lets one family serve as both body and display type.
- **Generated artwork, not stock imagery.** The contour SVGs are produced by a short script from closed curves, so they're small, look like the app, and need no licence.
- **No new dependencies.** Icons are inline SVG from a template tag, and avatars are initials with a stable per-user hue. The project's "Django + Pillow only" rule still holds, and Bootstrap, FilePond and Leaflet stay on pinned CDNs.
- **Theming through Bootstrap's CSS variables, not Sass.** There's no build step, and every stock component (`btn-primary`, focus rings, links) picks up the brand automatically.
- **Progressive enhancement only.** Every action is still a plain POST form. JavaScript only adds busy states, confirmations, thumbnail sync and drag ordering, and the per-card photo removal uses `formaction` to avoid nested forms.
- **Minimal view changes.** Only three context values were added (`top_score`, `pinned_only`, `has_friends`). Permissions, queries and URLs are unchanged.
- **Tests stay authoritative.** Template strings and `data-testid` attributes that tests rely on were kept. The single test change (12-hour time) is a deliberate consistency fix.
- **404, not 403, for private outings stays.** The new 404 page explains this in plain words instead of revealing that the outing exists.

## Files touched

- **New:** `outings/static/outings/css/app.css`, `outings/static/outings/js/app.js`, `outings/static/outings/img/contours.svg`, `outings/static/outings/img/contours-hero.svg`, `outings/templates/outings/_gallery_carousel.html`, `templates/404.html`, `templates/500.html`, `templates/registration/_auth_brand.html`, `templates/registration/_password_toggle.html`, `docs/ralph-ui-log.md`, this file, and `PLAN.md`.
- **Rewritten:** `base.html`, `outing_list.html`, `outing_detail.html`, `outing_form.html`, `outing_map.html`, `_meeting_place.html`, the friend, notification, profile, profile-form, invite, join-request and activity-form templates, and the login and register pages.
- **Small edits:** `outings_extras.py` (icon, avatar and mod tags, palette `AVATAR_HUES`), `views.py` (three context values, two toast messages), `test_engagement.py` (bell badge markup), `test_status_reminders.py` (12-hour time), `CLAUDE.md`.
