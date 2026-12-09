# Ralph Loop — UI polish log

A working log kept across Ralph Loop iterations: each round reads this first, then appends what it found, what it changed, and how it was verified.

**How quality is verified.** The `frontend-design` skill isn't installed in this environment, so each round is checked against the brief's quality bar (as a rubric) using real Playwright screenshots. They are taken at 1280 px (desktop) and 390 px (mobile) against a seeded demo database: users alice, ben, chloe, and dan; 5 outings with photos, votes, comments, friendships, and notifications. The demo uses `demo_settings.py` in the session scratchpad, which points the database and media elsewhere, so the real `db.sqlite3` and `media/` are never touched. Screenshots are saved to `myworld/.playwright-mcp/` (git-ignored by the root `/*` rule). The full test suite must pass every round.

Rubric:
- **R1** Looks like a real product
- **R2** Spacing and layout consistency
- **R3** Palette and typography
- **R4** First-use clarity
- **R5** Arrangement
- **R6** Responsive layout
- **R7** Loading, empty, and error states
- **R8** Navigation (branding, quick create, account)
- **R9** Cards and detail (privacy, status, membership, map)
- **R10** Voting feedback
- **R11** Gallery, banner, and FilePond polish

---

## Iteration 1 — foundation: design system, navigation, cards, auth

### Findings (baseline screenshots `i1-before-*`)
- **R1/R3:** stock Bootstrap blue buttons clash with the green wordmark, and there's no type scale or design tokens. It reads as a tutorial project.
- **R8:** the header has no logo mark and no active-page state. Create appears twice with different wording ("New outing" in the nav, "Suggest an outing" on the page). The notification bell is a yellow *warning* button. There's no account menu, so "Hi, Alice" and "Log out" sit loose in the header.
- **R5/R9:** the owner's list cards carry 5–6 equal-weight buttons, including **Delete** on the card face. Raw coordinates (`3.2329, 101.7495`) are shown as the place name. The "Planned" badge is white on light green. Cards don't say whether *you* are going, organizing, or pending. Clicking a card opened a preview modal that duplicated the detail page.
- **R4:** signed-out visitors land on a bare list with no explanation of what the app does.
- **R7:** the auth pages are a bare form in empty space. The login error doesn't keep the username. Register errors show as red text under fields with no summary, and the filter collapse uses a plain link-style toggle.
- **R6 (mobile):** the filter row wraps awkwardly ("More filters" breaks across two lines), and card action buttons wrap into three rows.

### Changes
- **Design system:** `outings/static/outings/css/app.css` defines brand tokens (teal `#1d6b5a` with a coral `#e9765b` accent, neutral greys, radii, shadows, easing). These are mapped onto Bootstrap's CSS variables, so every `btn-primary`, link, focus ring, and form control picks up the brand. It adds a system UI font stack, heading weights and tracking, soft "pill" badges for privacy, status, membership, and archive, cards, a segmented control, empty states, a hero, auth layout, toast messages, avatars, a skeleton shimmer, and `prefers-reduced-motion` handling.
- **Icons and avatars without a dependency:** the `{% icon %}` tag (about 40 inline line icons) and the `{% avatar %}` tag (initials with a stable per-user hue) live in `outings_extras.py`. There's also a `|mod` filter for placeholder cover tones.
- **`outings/static/outings/js/app.js`:**
  - busy state on submit buttons with an optional `data-busy-text` spinner, which also prevents double posts;
  - success and info toasts auto-dismiss after 5 s, while errors stay until closed;
  - `data-autosubmit` on filter controls;
  - optional `data-confirm`.
- **Header (`base.html`):** sticky, translucent header with a two-ring logo mark, nav links with icons and an active state plus `aria-current`, a single **New outing** primary button, a bell icon with a coral count badge (`data-unread-count`), and an avatar account dropdown (profile, friends, edit profile, log out). Signed-out users see Log in and **Sign up**. Also added: a skip link, messages as a fixed toast stack with icons, and a footer with links.
- **Outing list:**
  - Signed-out visitors get a hero ("Outings with friends, without the group-chat chaos") and four how-it-works steps.
  - A page header with a context subtitle.
  - The search box has an icon, and a segmented **All / Public / Private / Mine** control auto-submits. A Filters toggle reveals the advanced fields. The result count says whether filters are active.
  - **Cards:** the cover shows a photo thumbnail or banner, or a tinted placeholder with an icon. Privacy and status pills sit over the cover. Below that come a coral date line (day, date, and 12-hour time), a title that links to the whole card (the preview modal is gone), the place ("Pinned location" for bare coordinates), a two-line description clamp, and a collapsible **Activity ideas** list with the vote count and button. The organizer is shown with an avatar, along with *your* status: Organizer, Going, Requested, or Declined.
  - **Footer actions:** one primary action, plus an overflow ⋯ menu for Edit, Review requests (with a count), and Delete, where Delete opens a confirmation modal.
  - Proper empty states: no outings, no matches, or nothing organized yet, each with a call to action.
- **Auth pages:** a centred card with the logo, a heading, and a subheading. The username is kept after a failed login. Register shows an error summary plus per-field `invalid-feedback`, and both pages have a Show/Hide password toggle, helpful hints, full-width buttons with busy text, and a link to switch between log in and sign up.
- Restyled the `_status_badge`, `_vote_tally`, and `_list_vote_button` partials. The vote button now uses `aria-pressed` and shows a checkmark when it's your vote.

### Verification (screenshots `i1-after-*`)
- R1, R3, R8: pass. The brand palette is consistent, the header is clean, and the account menu works.
- R4: pass for signed-out visitors (hero plus steps).
- R5, R9: pass. Cards have one clear action, destructive actions are tucked away, and membership is visible.
- R7: pass for the auth pages and list empty states.
- R6 at 390 px: the list, filters, and register page stack cleanly. `scrollWidth` equals `clientWidth`, so there's no horizontal overflow.
- **Bug caught by verification:** on placeholder covers, the pill icons rendered at 40 px because `.cover-placeholder .icon` matched nested icons. Fixed by changing the selector to `.cover-placeholder > .icon`, and re-measured: all pill icons are 14 px.
- Removed the duplicate New outing button at `sm` and up (the header has one). Phones still get it in the page header.
- `manage.py test`: **302 tests pass.** One test was updated: the navbar badge assertion now checks `data-unread-count="1"` instead of the old emoji markup.

### Remaining for the next rounds
- The detail page still has the old layout: organizer tools as a stack of equal buttons, a plain participant list, voting rows without visual weight, raw coordinates as the meeting-place label, and a carousel caption bar spanning the width.
- The create and edit form is one long column. FilePond is unthemed. The gallery editor needs polish.
- The map page and the friends, notifications, profile, invite, and join-request pages haven't been restyled yet.

---

## Iteration 2: detail page and create/edit form

The scratchpad from iteration 1 was gone, so the demo was rebuilt with a fresh `demo_settings.py`, `seed.py`, and `demo.sqlite3` in the new session scratchpad. It's seeded with the same 4 users and 5 outings: gallery, banner, ranked, multiple, and past/completed. The seed now runs through `manage.py shell -c "exec(open(..., encoding='utf-8').read())"`, because piping into the interactive shell garbled the curly quotes. Screenshots go to `myworld/.playwright-mcp/` by absolute path. The browser cache is disabled through CDP, because a stale cached `app.css` made the first mid-round screenshot look unstyled.

### Findings (screenshots `i2-before-*`)
- **R9:** Several problems on the detail page:
  - The meeting place showed raw `3.2329, 101.7495` under a 📍 emoji, above a **~400 px blank iframe** with no loading state.
  - Privacy used old Bootstrap `text-bg-success` badges, inconsistent with the list's pills.
  - Date, time, and reminder were one run-on line with emoji, and "Reminder 720" appeared for an out-of-range value (a seed bug, now fixed).
- **R5:** Organizer tools were six equal-weight full-width buttons, with **Delete in red at the same level as Edit**. "Who's going" was a plain list of underlined links with red "Remove" text links and no confirmation.
- **R10:** Voting rows had no visual weight. Counts were small grey text and nothing showed the relative standing. Every row had a red `×` delete button, and comments used a native `▶ Comments (0)` disclosure.
- **R11:**
  - The carousel caption was a full-width black bar.
  - With a banner *and* photos, the banner was squeezed into a 10 rem strip in the middle of the body.
  - On the form, the FilePond idle label ran together ("browseWide images…") on an unthemed grey panel.
  - The gallery editor had captions in cards but **removal in a separate row of buttons** below, disconnected from the photos.
- **R2/R4:** The form was one long column of 12 fields with an `<h2>` title and "Suggest an outing" wording, while the header said "New outing". Visibility was a bare select, so the privacy consequence was only in small print. Inputs were grey on white because Bootstrap uses `--bs-body-bg` for controls.
- **R6:** On mobile, organizer tools and the join/login call to action came **after** the whole activity list.

### Changes
- **Detail layout** (`outing_detail.html`, rewritten):
  - **Hero:** the banner if set, otherwise the photo carousel, otherwise a tinted placeholder cover.
  - **Header:** pills for Public/Private plus status, the title, and the organizer with an avatar.
  - A **facts grid** (When, Time, Reminder) with a calendar download. On phones it becomes a compact list of label/value rows, and a date range shows as "Jan 4 – Jan 6, 2027".
  - Photos get their own "Photos (n)" card when a banner is also present.
  - A mobile-only action row: Edit, Invite, and More tools (with a pending count) for owners, Request to join for logged-in visitors, and Log in to join for signed-out ones.
- **Gallery** (`_gallery_carousel.html`, new partial): a caption over a bottom gradient, an "n / N" counter, round arrow buttons, and a **thumbnail strip**. `app.js` keeps the strip's active state in sync with the slide (`slid.bs.carousel`), because Bootstrap only syncs indicators inside the carousel.
- **Meeting place** (`_meeting_place.html`):
  - A place card with a pin tile and the label, showing "Pinned location" with monospace coordinates for bare coordinates and "Map position is approximate" for geocoded places.
  - The map sits on a striped **"Loading map…" fallback layer**, so a slow or blocked embed never looks broken. It's 16:8 on desktop and 4:3 on phones.
  - Buttons have icons, with external-link markers on the secondary ones.
- **Voting:**
  - Each idea is a row with its name, a coral **Leading** pill, and the suggester's avatar.
  - A **proportional vote meter**: the view now passes `top_score`, and the leader is drawn in brand green.
  - Your own vote gets a tinted row with a green left rule and a filled "✓ Voted" button with `aria-pressed`.
  - Ranked mode uses "Rank…" selects that highlight once ranked, plus a footer with the save bar.
  - Comments live in a pill-style toggle ("2 comments" / "Comment") that expands into a tinted thread with avatars.
  - Delete is a ghost trash icon with `data-confirm`.
  - Empty state: "No activity ideas yet" with a call to action for planners, or a passive line for everyone else.
- **Sidebar** (sticky on desktop):
  - **Organizer tools:** a primary Edit button, light Invite and Join requests buttons (with a count badge), status as a select with Update and a hint that participants are notified, and a footer holding a ghost Archive and a quiet red **Delete** that opens the modal.
  - **Role-aware RSVP card:** "You're going", "Request sent" with what happens next, "Request declined", "Want to come along?" with a full-width Request to join button, or a log in/sign up pair.
  - **People list:** avatars with Organizer, You, or Going, and remove as a ghost × with a confirmation that mentions votes.
- **Form** (`outing_form.html`, rewritten):
  - The title is "New outing" / "Edit outing" with a subtitle.
  - **Five numbered sections:** The basics, When, Where, Who & how, and Photos.
  - Visibility is a pair of **radio choice cards** (Private/Public) that explain the consequence of each.
  - Errors: a single summary alert, and invalid fields are outlined with red labels via `.field:has(.errorlist)`.
  - **Sticky action bar** (Cancel / Create outing, or Save changes) with busy text. It's full-bleed through box-shadow plus clip-path, since a pseudo-element caused horizontal overflow.
- **Gallery editor:** cards with a Cover badge on the first photo (it moves as you drag), a grip handle, caption, and position, plus a **Remove button on each card**. Remove is a `formaction` submit button inside the gallery form, so it needs no JS and no nested forms, and `safe_next` returns to `#gallery`.
- **FilePond theme:** a dashed tinted drop zone that highlights on hover, a two-line idle label, a dark item panel, red invalid items, and copy for the processing, remove, and too-many states.
- **Global:**
  - Form controls are white.
  - `html { scroll-padding-top }` keeps anchors such as `#activity-N` (after voting) and `#organizer-tools` clear of the sticky header.
  - New icons: chevron-left and chevron-right, download, lightbulb, and settings.
- **Test change:** the detail page now shows 12-hour time like the list cards. `test_status_reminders` asserts "Starts 7:15 PM" instead of "starts 19:15".

### Verification (screenshots `i2-after-*`, `i2-mid-*`)
- Desktop and 390 px: detail as owner (alice), participant with ranked voting (ben), visitor with no request (dan on outing 4, which shows the empty ideas state), and signed-out (outing 3). Also the edit form, the create form with errors, and FilePond holding one valid and one invalid file. `scrollWidth − clientWidth = 0` on every page after fixing the action bar, which had measured 4 px and then 832 px of overflow.
- Interactions in a real browser:
  - Voting for "Waterfall detour" moved alice's single vote, and Leading switched to that row.
  - Clicking thumbnail 2 made it active.
  - The per-card Remove deleted photo 3 after the confirmation and returned to `/1/edit/#gallery`.
  - The Google Maps embed rendered over its fallback layer.
- R9, R10, R11, R2, R4, R6: pass for the detail page and form.
- `manage.py test`: **302 tests pass.** `manage.py check`: no issues.

### Remaining for iteration 3
- Restyle the map page and the friends, notifications, profile and profile edit, invite, join-request, and activity-form pages.
- Add a branded 404 page.
- Do a consistency sweep: back links, page headers, and old `text-bg-*` badges across those pages.

---

## Iteration 3: remaining pages, 404/500, and a cross-page sweep

### Findings (screenshots `i3-before-*`)
- **Map (R9/R11):**
  - Leaflet's default blue pins clashed with the teal and coral palette.
  - The list under the map repeated raw `3.2329, 101.7495` with 📍 emoji, and it sat *below* a 560 px map, so on desktop it was off-screen.
  - The empty state was a plain light alert.
- **Friends, profile, and notifications (R1/R5):**
  - None of these pages had avatars.
  - **"Unfriend" was a red underlined link with no confirmation.**
  - Friends had no subtitle and "None." as an empty state.
  - Profile showed a green Bootstrap `Friends` badge next to the red link.
  - Notifications showed unread items as yellow `list-group-item-warning` rows with no icons.
- **Invite, join requests, activity form, and profile edit (R2/R4):**
  - All of them used `<h2>` titles with `&larr;` outline back buttons and full-width forms with no card.
  - Join requests showed a bare username, a green Approve and a red Reject at equal weight, and "There are no pending join requests." as plain text.
  - **The invite page told alice to "add friends" when all her friends were already members.**
- **R7:** there was no custom 404 or 500 page. With DEBUG off, Django's plain-text 404 broke the product feel, and a private outing's 404 (by design) gave no hint why.
- **Cross-page (R2):** list cards with zero ideas still showed an expandable "Activity ideas (0)" box.

### Changes
- **Map:**
  - A two-column layout with the map in a card on the left and an "On the map · N" list on the right.
  - Coral numbered **teardrop pins** (`L.divIcon`) that match the numbers in the list.
  - The map has a striped "Loading map…" layer under the tiles.
  - The list shows "Pinned location" for bare coordinates through a new `pinned_only` flag in the view. The `place` JSON key stays unchanged because `test_outing_map` asserts it.
  - "Show on map" highlights the row, and popups are themed.
  - The empty state is a proper `empty-state` with a New outing call to action, and it keeps the tested wording.
- **Shared list pattern:** `.row-list` (avatar, text, and right-aligned `.row-actions`) and `.surface-head` card headers. These are used by friends, profile, join requests, and notifications.
- **Friends:**
  - Three cards: Your friends · N, Add a friend (with a search-icon input and a hint), and Requests for you with a coral count.
  - "Requests you sent" says "Waiting for them to accept".
  - Unfriend is a ghost button with a confirmation.
  - Proper empty states.
- **Notifications:**
  - Each row is one full-width button (the POST to `notification_open` is unchanged) with a **per-kind icon tile**: invite, request, approved, declined, idea, comment, status, reminder, or friend.
  - Unread rows are tinted with a bold message and a coral dot.
  - Each row gives the time ago and the outing name.
  - An empty state says "You're all caught up".
- **Profile:**
  - An `avatar-xl` hero with @username, area, and friend count as icon stats.
  - Pill states: Friends, or Request sent.
  - Organizing list rows have date tiles and a privacy pill.
  - Your own profile gets nudges: "Add a short bio…" and "Plan an outing".
- **Forms:**
  - Profile edit, invite, and activity forms use the same pattern: a ghost back link, a `page-title` plus subtitle, a `.surface` card, and a footer action bar (Cancel / primary with busy text).
  - The email opt-in is a form switch.
  - Invite shows friends as **checkbox cards**.
  - Invite takes a new `has_friends` context value, so it can say "All your friends are already part of this outing" instead of the misleading tip.
- **Join requests:** avatar, display name, @username and "asked … ago". Approve is primary. Decline is a light button with a confirmation that explains they can't ask again. The empty state uses the inbox icon.
- **Error pages:**
  - `templates/404.html` extends base and uses a large brand-teal "404". The copy explains that private outings also 404, and it offers Browse outings, plus Log in when signed out.
  - `templates/500.html` is standalone (it's rendered without context processors), with Bootstrap and `app.css` only.
- **Cross-page:**
  - List cards with no ideas show a quiet "No activity ideas yet" line instead of an empty toggle.
  - `.empty-icon` is now reusable outside `.empty-state`.
  - A grep sweep confirms there are no `text-bg-*` badges, `&larr;` back buttons, emoji icons, `list-group`s, or `<h2 class="mb-3">` page titles left in any template.

### Verification (screenshots `i3-after-*`)
- **Rendering:** the 9 pages (map, friends, notifications, another member's profile, own profile, profile edit, invite, join requests, activity form) at 1280 px and 390 px all return HTTP 200 with **zero horizontal overflow** (18 of 18).
- **404:** checked on a second demo server with `DEBUG=False` and `--insecure`. The real `404.html` renders with a 404 status and no overflow at 390 px.
- **Bug caught by verification:** the friend row actions sat next to the name. Bootstrap's `m-0 !important` beat `margin-left: auto`, so `.row-actions` now sets `margin: 0 0 0 auto !important`. Re-measured: the buttons sit 20 px from the row edge, which is the row's padding.
- **End-to-end in a real browser:**
  - Accepting dan's friend request showed the "You and dan are now friends." toast, and the friend count went to 3.
  - The invite page then offered dan as a check-card. Inviting him showed "Invited dan." and redirected to the detail page, where 4 people are going.
  - Opening an unread notification marked it read and redirected to `/outings/1/requests/`.
- `manage.py test`: **302 tests pass.** `manage.py check`: clean. `makemigrations --check`: no changes.

### Status
All iteration goals for the detail page, form, remaining pages, and consistency are met. Next: the documentation pass (dated doc, CLAUDE.md, PLAN.md).

---

## Iteration 4: frontend-design audit (removing AI slop)

This round used the newly installed **frontend-design** skill as the yardstick. The skill lists traits that generated UIs share: a terracotta accent, gradient washes, the "SaaS card kit" (identical rounded cards with soft shadows and a hover lift on every card), tracked all-caps labels above headings, `A · B · C` meta strings, monospace data labels, spaced em-dash fragments, and decorative numbering. It also asks for a written design plan, reviewed against the brief, before any code. The demo database was reseeded fresh, and screenshots are named `i4-*`.

### Audit findings (screenshots `i4-before-*`)
1. **Accent.** Coral `#e9765b` sat next to the clay or terracotta tell.
2. **Gradient washes.** The hero used a radial gradient. Placeholder covers were five 135° gradients, including the classic AI purple, each with a centred compass icon.
3. **Card kit.** Every block was the same white card with the same soft shadow. Feed cards lifted on hover. The hero "how it works" was four identical mini-cards.
4. **Template chrome.** All-caps labels appeared in many places: "PLAN THINGS WITH YOUR PEOPLE", ORGANIZER TOOLS, the WHEN/TIME/REMINDER fact labels, the card date line, and the COVER badge. Also:
   - meta strings joined with `·`: "Who's going · 3", "On the map · 2", "@dan · asked…", the notification time and outing name, and the card date and time;
   - monospace coordinates;
   - em-dash fragments: "— all in one spot", "— the favourite wins", "Start one — it takes…".
5. **Typography.** The default Segoe/Inter system stack gave no personality.
6. **Fake sequence.** The create form numbered its sections 1–5, but they aren't steps.
7. **Iconography.** The ✨ "sparkles" icon on the Activity ideas toggle is the stock AI glyph.
8. **Boilerplate copy.** "Made for good times together", "Outings with friends, without the group-chat chaos", and "Create a free account".
9. **Toast copy.** "Outing updated." didn't echo its **Save changes** button, and "Unknown action." didn't say what to do.
10. **Bootstrap override fights.**
    - `.row-actions` needed `!important` to beat a utility class.
    - Bootstrap's `.form-control:focus` reset the background to `--bs-body-bg`, so focused inputs turned grey once the page colour changed. Verification caught this on the login page.
11. **Purple.** The "Completed" pill used the same AI purple.

### Design plan (written and reviewed before coding)
- **Subject:** friends getting from "we should do something" to a date, a place and a plan. The vernacular is trail maps and park days.
- **Colour:**
  - Pine `#173b2f` for ink.
  - Fern `#2f6b4f` for actions.
  - Lichen `#e6efe6` for soft fills.
  - **Marigold `#f2b33d`** as the one accent, used only for "what matters now".
  - Fog `#f2f4f1` for the page, a cool sage rather than cream.
  - Berry `#b4384f` for destructive actions and counts.
- **Type:** one family, **Bricolage Grotesque Variable** from Fontsource on jsDelivr, the same CDN as Bootstrap. Body text at normal width. Headings at `font-stretch: 84%` and display text at `76%` with weight 800, so the condensed headline carries the identity.
- **The one bold element:** generated **topographic contour covers**. `img/contours.svg` and `contours-hero.svg` are produced by a script from irregular closed curves, laid over flat palette tones. They replace every gradient. Everything else stays quiet.
- **Review against the brief:** the first draft kept the four hero step cards, which is the card kit again, so they became a plain ordered list on the pine contour panel. That content really is a sequence, so the numbers stay. The form section numbers were removed for the same reason in reverse.

### Changes
- **Tokens:** a new `:root` holds the palette, the font and stretch variables, and a radius hierarchy: 14 px cards, 10 px inner blocks, 8 px controls, full-round pills. `--olc-shadow-sm` and `--olc-shadow` are `none`, so depth comes from borders. Only menus, toasts and sticky bars cast a shadow. Bootstrap's danger colour is mapped to berry.
- **Type:**
  - `.page-title` and `.hero h1` are condensed with weight 800.
  - `.brand` uses the condensed display face.
  - `.eyebrow` is now sentence case.
  - New `.side-title` for sidebar headings, with a `.count-soft` count chip that replaces "· N".
- **Nav:** the active page has a marigold underline instead of a tinted pill. Unread counts use berry.
- **Logo, favicon and auth marks:** a fern and marigold double ring.
- **Hero:**
  - Headline: "Pick a day, pick a place, bring your people."
  - Plain-spoken lead copy.
  - Buttons: "Create an account" and "Log in".
  - A pine contour panel with a numbered `<ol>` that uses CSS counters and marigold discs.
- **Feed cards:**
  - Hairline borders, no shadow, no lift. Hover underlines the title in marigold.
  - Contour placeholder covers in five flat tones (fern, pine, lake, moss, trail), each with its own drawing offset and no icon.
  - A sentence-case date line in fern.
  - Larger condensed titles.
  - The ideas toggle uses the lightbulb icon.
- **Pills:**
  - Public and Private are white outlined.
  - Planned is a marigold tint and **Confirmed is solid fern**, so a confirmed outing stands out.
  - Completed is neutral, and Archived is dashed.
  - The Leading pill and the leading vote bar are solid marigold.
  - No purple anywhere.
- **Detail:**
  - Fact labels are in sentence case with larger values.
  - Coordinates use tabular numerals instead of monospace.
  - The own-vote tint is flat instead of a gradient.
  - The gallery Cover badge is marigold, in sentence case.
- **Avatars:** five palette hues (`AVATAR_HUES` in `outings_extras.py`) instead of 360° hashing.
- **Map:** pine pins and list numbers. The active row turns marigold.
- **Copy:**
  - The footer is "© {year} Our Little Circle".
  - FilePond hints read "JPG, PNG, GIF or WebP, up to 5 MB each" and "A wide photo works best, up to 5 MB".
  - Form section hints are specific. For example: "Give it a name people will recognise in a notification." and "We shrink big photos and strip their location data before saving."
  - Toasts: "Changes saved." matches the button. "That button didn't send a valid choice. Reload the page and try again." replaces "Unknown action."
- **Fixes:** focused inputs stay white. `.row-actions` no longer needs `!important`, because the conflicting `m-0` came out of the markup.

### Verification (screenshots `i4-mid-*`, `i4-after-*`)
- The font loads: `document.fonts.check('800 16px "Bricolage Grotesque Variable"')` returned true.
- **32 views** return 200 with **zero horizontal overflow**:
  - signed in, at 1280 and 390 px each: list, detail, ranked detail, edit form, create form, map, friends, notifications, profile, invite, join requests, activity form, and profile edit;
  - signed out, at both widths: home, login, and register.
- A CSS grep finds no `text-transform: uppercase`, decorative `linear-gradient(135deg` or `radial-gradient`, old `#e9765b` or `#1d6b5a`, or `translateY(-2px)` hover lift. A template grep finds no `· ` meta strings, all-caps eyebrows, `font-monospace`, `form-section-num`, or "sparkles". The one exception is the tested "5 pts · 2 ballots" data unit.
- In the browser:
  - A focused login field computes to `rgb(255, 255, 255)`.
  - Voting moved the Leading state and the own-vote state together.
  - Saving the edit form showed "Changes saved."
- `manage.py test`: **302 tests pass.** `check`: clean. `makemigrations --check`: no changes.

## Iteration 5: landing hero depth and signed-in list (Ralph Loop 1: build and structure)

Brief (2026-12-09): make the signed-out hero slightly richer with a texture that stays **inside the hero**, keep the page background solid, and send signed-in members straight to their outings. Yardsticks: the `frontend-design` skill and the `impeccable` skill (its craft floor). `impeccable context` found no PRODUCT.md or DESIGN.md, so the incumbent tokens in `app.css` and CLAUDE.md's UI layer are the design authority.

### Findings (screenshots `l1-before-*`)
- Signed out, the page had **two `<h1>`s**: the hero headline and the "Outings" page title.
- The hero sat loose on the fog page. Its only depth was inside the pine panel, so the copy column looked unfinished next to it.
- The hero showed even while a visitor was searching or filtering, which pushed the results below the fold.
- The signed-out empty state repeated the hero's primary "Create an account" button.
- Nothing in the view or tests pinned down who sees the hero. It hung on `{% if not user.is_authenticated %}` alone.

### Design plan (reviewed against the identity rules before coding)
- **No new colours, no visible gradient.** The hero becomes a lichen band (`--olc-brand-soft`, a 1px lichen border, a 14 px radius) on the solid fog page. The pine panel inside steps down to a 10 px radius.
- **The one rich element** is the product's own topographic line art continuing out of the pine panel across the band.
  - It is a fern fill masked by `contours-hero.svg`, so the existing artwork is reused with no new asset.
  - It is feathered by a radial-gradient **mask**, so it gathers behind the panel and fades out under the headline. The mask is never painted as a fill, so the Iteration 4 rule against decorative gradients still holds.
- The rule sits inside an `@supports (mask-image)` guard, so a browser without masks shows no texture rather than a solid fern block. `forced-colors` drops it.
- First draft checked against the defaults: it had no eyebrow, no badge, no stat strip, no shadow and nothing extra in the copy. The texture is the one addition.

### Changes
- `outing_list` view: new `is_filtered` (search, Public/Private, or any advanced filter; "Mine" is a view, not a filter) and `show_landing_hero` (signed out, not filtering, "All" view).
- `outing_list.html`:
  - The hero shows only when `show_landing_hero`, with `data-testid="landing-hero"` and a decorative `.hero-texture` (`aria-hidden`).
  - Next to the hero, the directory heading is an `<h2>` "Public outings", so the page has exactly one `<h1>`.
  - Members (and filtered visitors) get the `<h1>` "Outings" / "My outings" header, then the filter bar directly below. The header has `data-testid="list-header"`.
  - The "match your filters" text and the filtered empty state follow `is_filtered`, so the Public/Private segment counts too.
  - The signed-out empty state under the hero is text only.
- `app.css`: `.hero-band`, `.hero-texture` (masked, guarded) and the panel's radius step-down.
- Tests: new `test_landing.py` covering the signed-out hero, one `h1`, hero order, no duplicate CTA, the hero hidden while searching or filtering, invalid filter values, a typed "Mine" URL signed out, and members (no hero, header straight into filters, "Mine" not counted as filtered, first-outing empty state, hero back after logout).
- Found along the way: the Friends search hint had been removed from `friend_list.html`, leaving `aria-describedby="friendSearchHelp"` pointing at nothing and one stale test assertion. I dropped the dangling reference and the assertion and kept the removal.

### Verification (screenshots `l1-after-*`)
Measured in Chromium at 1280 and 390 px for: signed out, signed out searching, signed in "All", and signed in "Mine".
- Exactly **one `h1`** in every case, with **0 px horizontal overflow**. `body` computes to `rgb(242, 244, 241)` (solid fog). The hero computes to lichen `rgb(230, 239, 230)`.
- `.hero-texture` renders (`display: block`) and its box sits **inside** the hero's box.
- Members and filtered visitors have no hero. Their header sits at 107 px (82 px at 390), with a 24 px gap down to the filter bar.
- No console or page errors.
- `manage.py test`: all pass.

### Open for Loop 2
- **Desktop:** the band's padding narrowed the pine panel, so the step descriptions now wrap and leave single words on the last line ("see it.", "join.", "leads.").
- **Mobile:** "Create an account" and "Log in" wrap onto two rows of different widths.
- Contrast of the lead and muted text has not yet been measured over the strongest texture under the copy.

## Iteration 6: landing hero polish and edge cases (Ralph Loop 2: impeccable pass)

Yardstick: the `impeccable` craft floor and polish playbook (contrast, spacing rhythm, type, states), plus `frontend-design`'s "remove one accessory" check.

### Findings
- **Contrast (measured, WCAG 2.x).** The texture can put at most `0.6 opacity × 0.13 stroke alpha ≈ 7.8%` fern over the lichen. Under the copy the mask keeps it near zero, but the worst case still counts. Worst-case background is `rgb(216, 229, 218)`.
  - Headline in pine: 10.48:1 on plain lichen, **9.48:1** worst case. Passes.
  - Lead in muted `#5b6a62`: 4.85:1 plain, but **4.38:1** worst case. **Fails** 4.5:1.
- **Type.** The headline broke as "Pick a day, pick a / place, bring your / people." In the narrowed panel, three step descriptions ended in a single word.
- **Mobile.** "Create an account" and "Log in" wrapped onto two rows of different widths.
- **Spacing rhythm** was already right and left alone: hero → header 48 px (24 px below `lg`), header → filter bar 24 px, for every role and width.
- **States.** These were checked and needed no changes:
  - signed out, filtered with no matches: no hero, "0 outings match your filters" and Clear filters;
  - signed in, "Mine": not counted as a filter, first-outing empty state;
  - signed out with an empty directory: text-only empty state under the hero, covered by a test.
- **Remove one accessory.** Nothing to remove. The texture is the only addition, and an inner border on the panel (an option in the plan) was not needed.
- **Pre-existing, out of scope.** At 390 px Chromium on Windows draws a 15 px scrollbar on long pages, which leaves 375 px. The signed-out navbar then wraps "Log in / Sign up" onto a second row. Phones use overlay scrollbars, and the baseline had the same wrap.

### Changes
- `.hero-band .lead` uses `--olc-text`: **9.19:1** worst case. No new colour was added. The plan named this fallback in advance.
- Inside the band the grid is `1fr 1fr` with a 2rem gap at `lg`, so the panel is about 40 px wider.
- `text-wrap: balance` on the hero headline, and `text-wrap: pretty` on the lead and step descriptions.
- `.hero-actions` buttons go full width below 576 px.
- Tests:
  - The texture stays hidden outside the `@supports` mask guard and under `forced-colors`.
  - The body background stays solid.
  - The no-match state, and the `hero-actions` hook.

### Verification (screenshots `l2-after-*`)
- 1280 px: the headline is three balanced lines ("Pick a day, pick / a place, bring / your people."). Three of the four step descriptions fit on one line.
- 390 px: both buttons span the band at equal width.
- The contours are visible on inspection in the band's corners and around the panel, and fade out under the copy.
- For every state measured (signed out, signed out searching, signed out with no match, signed in "All" and "Mine", at 1280 and 390 px):
  - one `h1`;
  - 0 px overflow;
  - solid fog `body`;
  - the texture inside the hero;
  - no console errors.
- `manage.py test`: **409 tests pass.** `makemigrations --check`: no changes.
