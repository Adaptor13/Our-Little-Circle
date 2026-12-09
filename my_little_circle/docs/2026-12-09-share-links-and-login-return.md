# 2026-12-09: Share links and returning to an outing after login or sign-up

## Goal

Organizers want to post an outing link on social media. People who click it should be able to log in or create an account and land back on that outing, without the link granting any access the visibility rules don't already allow.

## What changed

### "Share this outing" card (`outings/templates/outings/_share_link.html`)
- Shown on the detail page to **participants**: the owner, invited members and approved members. Strangers and anonymous visitors don't see it. Members can share too, because the link grants nothing by itself.
- It contains a read-only field with the absolute URL (`share_url = request.build_absolute_uri(outing.get_absolute_url())`, which is https in production and uses the UUID from the earlier change) and a **Copy link** button.
- `app.js` hook 7 handles the copy:
  - It uses `navigator.clipboard.writeText` in secure contexts and falls back to `document.execCommand("copy")`. If both fail, it selects the text and asks the user to press Ctrl+C.
  - On success the button reads **"Copied!"** (solid fern) for 2.5 s, and a `role="status"` line announces "Link copied to your clipboard." for screen readers.
  - The button is rendered `hidden` and shown by JS. Without JS, the read-only field (which selects itself on focus) is the fallback.
- A hint under the field states who can open the link. Public: anyone, and they'll be asked to log in to join. Private: only invited people; others see "not found", and the owner gets a link to invite them first.

### Shared links for visitors who aren't logged in
- `outing_detail`: when an **anonymous** visitor can't view the outing, either because it's private or because no outing has that id, they are sent to `login?next=<path>` instead of a 404.
  - This happens for every well-formed UUID, existing or not, so the redirect doesn't reveal whether a private outing exists.
  - Signed-in users still get 404, never 403.
- **Logging in grants nothing.** After login the same `can_view` check runs:
  - an invited member sees the private outing
  - a stranger gets 404
  - on a public outing, a new user sees the page and **Request to join**. They become a participant only after the organizer approves.
- `outing_ics` and all other endpoints keep their existing 404 or login rules.

### Returning after login or registration
- **`next` first.** The detail page's **Log in** and **Create account** buttons carry `?next=<outing path>`. The login and register pages pass `next` to each other's links. The register form now posts `next` in a hidden field and redirects there after signing the user in.
- **Session fallback.** When an anonymous visitor opens an outing, `remember_auth_return()` stores the path under `AUTH_RETURN_SESSION_KEY`. If they then use the navbar's plain **Log in** or **Sign up** links, which carry no `next`, they still come back to the outing.
  - The value is popped once it's used.
  - An explicit `next` always wins and still clears the stored value.
  - Logging out flushes it with the session.
- `accounts/login/` now routes to `views.CircleLoginView`, a small subclass of Django's `LoginView`. It adds the session fallback and gives the "Create an account" link the right `next`. It is routed before `django.contrib.auth.urls`, so the URL name `login` is unchanged.

### Open-redirect protection
- Every post-auth target goes through `is_safe_local_url()`, a wrapper around `url_has_allowed_host_and_scheme`. It requires the current host only, and https when the request is secure. `next` values and session values are checked again when they are read, and `safe_next()` now uses the same helper.
- Tests show that external, scheme-relative (`//evil`), backslash, `http:evil` and `javascript:` targets are ignored on both login and register. Register never echoes an unsafe `next` into the page, and a tampered session value is ignored.

## Tests
- `outings/tests/test_share_links.py` (24 tests):
  - share card rendering, and its visibility to the owner, members, strangers and anonymous users
  - absolute and https URLs
  - anonymous redirect with `next` for private and unknown outings
  - login and register returning to the outing
  - access after authentication (private → 404, public → Request to join only)
  - the session fallback, including that it is single-use and that explicit `next` wins
  - open-redirect attempts
- Updated tests: `test_views_access` and `test_public_ids` now expect anonymous visitors to private outings to be sent to login instead of getting a 404.
- Manual check in Chromium (Playwright) on a scratch database:
  - Opening a shared link anonymously, then using the navbar **Log in**, returned the user to the outing.
  - **Copy link** put the absolute URL on the clipboard and showed "Copied!" plus the status text.
  - There was no horizontal overflow.

## Notes
- Anonymous visitors who open a public outing now get a session cookie, which holds the return path. With database sessions on PythonAnywhere this adds a row per new visitor. Run `python manage.py clearsessions` daily as a scheduled task to keep the table small.
- Social previews (Open Graph tags) are not part of this change. If we add them later, they must use only public-outing data, because private outings must not leak their title through link unfurling.
