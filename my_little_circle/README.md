# Our Little Circle

Our Little Circle is a Django web app for planning outings with friends. Members propose outings, invite people or accept join requests, suggest activities, and vote on what to do. Each outing can have a banner and, afterwards, a shared photo album.

## What the app does

**Outings**
- Signed-in members create outings with a title, description, proposed date, optional end date, visibility (public or private), and an optional banner image.
- Organizers can edit an outing, swap or remove the banner, and delete the outing. Deleting an outing also deletes its uploaded files.
- **Memories:** once an outing is marked completed or its last day has passed, everyone who went can add photos to a shared album on its page (up to 20). Each photo shows who added it. The uploader or the organizer can change its caption or delete it. If an outing goes back to planned, the photos stay and the album just stops taking new ones.
- The outing list shows outings that haven't ended. Filter them by place, activity and dates. Ended and archived outings are in *My outings*, which also has **Status** and **Show** filters. An outing has ended when it's marked completed or its last day has passed; after that nobody new can ask to join, be approved, or be invited.
- The list can be narrowed to all, public, private, and *mine*, which opens **My outings**: everything you organize or are going to, split into **Upcoming** and **Past / History**. Each outing has a detail page with its banner, its activities and votes, the people going, and organizer tools.

**Meeting place and maps**
- Each outing can have a meeting place. You can type a place name or address, paste a Google Maps link (a full link or a phone share link), enter coordinates such as `48.8584, 2.2945`, or paste an Apple Maps, OpenStreetMap, or venue link.
- The outing page shows an embedded Google Maps preview with **Get directions**, **Open in Google Maps**, and **Apple Maps** buttons. On a phone, "Get directions" opens the maps app and starts from your current GPS position.
- On the create and edit form, **Use my current location** fills the field with your coordinates from the browser's location feature. It needs https or `localhost`, and there's an Undo link.
- **Short share links** such as `maps.app.goo.gl/…` are looked up once when you save. That lookup only contacts Google's short-link hosts and has a strict timeout. After that they show a map preview like any full link. If the lookup fails, the outing still saves and you'll see a warning.
- Coordinates are stored with the outing whenever they can be read from what you entered: typed coordinates, your current location, or the pin in a Google, Apple Maps, or OpenStreetMap link. Place names on their own aren't converted to coordinates.
- No API key is needed. To use Google's official Maps Embed API instead, set `GOOGLE_MAPS_EMBED_API_KEY` in `.env`.

**Calendar and map**
- **Add to calendar (.ics)** on an outing's page downloads an all-day calendar event with the title, dates, description, meeting place, coordinates, and a link back to the outing. It works with Google Calendar, Apple Calendar, and Outlook.
- The **Map** page shows every upcoming outing you can see that has coordinates. It uses OpenStreetMap, with a pin, a popup, and a directions link for each outing.

**Privacy and membership**
- Anyone can see **public** outings. **Private** outings are visible only to the organizer and invited members. Everyone else gets a 404, so the outing's existence stays hidden.
- Organizers invite registered members by username. An invitation also approves any pending join request from that person.
- Signed-in members can request to join public outings. The organizer approves or rejects each request on the review page.
- **Capacity (optional):** organizers can cap how many people go, counting themselves. Cards and the outing page show the count (such as `4 / 6 going`) and a **Full** badge. A full outing takes no new requests, approvals or invitations until someone is removed or the capacity is raised.
- Organizers can remove a member. That person loses access and their votes on the outing are removed.

**Activities and voting**
- Participants (organizer, invited members, and approved members) can suggest activities. Duplicate names on the same outing are rejected.
- Each participant gets **one vote per outing**. Voting for another activity moves the vote, and clicking your current vote again withdraws it.
- Organizers can remove any activity. Members can remove activities they suggested.

**Validation**
- The proposed date is required and can't be in the past. Editing an outing whose date has already passed still works as long as the date isn't changed.
- The end date must be on or after the proposed date.
- Capacity must be a whole number of at least 2, and not below the number of people already going.
- Images must be JPG, PNG, GIF, or WebP files of 5 MB or less, and Pillow must be able to open them. A Memories album holds up to 20 photos (`MEMORIES_MAX_PER_OUTING`), added up to 10 at a time, and only people on the outing can see it.
- FilePond checks file type and size in the browser. The server checks everything again in `forms.py`.

## Tech stack

| Layer | Choice |
|---|---|
| Language / runtime | Python 3.13 (virtual environment in the parent folder `myworld/`) |
| Framework | Django 6.1.2 (function-based views, Django templates, built-in admin) |
| Database | SQLite (`db.sqlite3`) |
| Auth | `django.contrib.auth`: login, logout, and a custom registration view |
| Images | Pillow 13 (`ImageField` verification), files stored under `media/` |
| Front end | Bootstrap 5.3.3, FilePond 4.32.7 (image-preview, file-validate-type, and file-validate-size plugins), and Leaflet 1.9.4 for the outings map (CDN, pinned versions) |
| Maps | Google Maps embed and directions links (no key needed) and OpenStreetMap tiles for the overview map |
| Config | Environment variables or a `.env` file, read by a tiny built-in loader (`my_little_circle/env.py`) |

## Set up after cloning from GitHub (Windows PowerShell)

```powershell
git clone <repo-url> myworld
cd myworld\my_little_circle
python -m venv .venv                         # any venv location works; .venv/ is git-ignored
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt    # Django, Pillow, WhiteNoise
Copy-Item .env.example .env                  # then review .env (see below)
python manage.py migrate
python manage.py createsuperuser             # optional, for /admin/
python manage.py runserver
```

Open <http://127.0.0.1:8000/>. On macOS or Linux, use `source .venv/bin/activate` and `cp .env.example .env`.

### The `.env` file

`settings.py` reads all secrets and machine-specific values from environment variables. For convenience it also reads a **git-ignored** `.env` file next to `manage.py`. Real environment variables take precedence over `.env`.

| Variable | Local (.env.example) | Production |
|---|---|---|
| `DJANGO_DEBUG` | `True` | `False` (also the default when unset) |
| `DJANGO_SECRET_KEY` | empty, so a dev-only key is used | **required**: 50+ random characters, not `django-insecure-…` |
| `DJANGO_ALLOWED_HOSTS` | `localhost,127.0.0.1,[::1]` | your domain(s), comma-separated |
| `DJANGO_CSRF_TRUSTED_ORIGINS` | empty | e.g. `https://circle.example.com` |
| `GOOGLE_MAPS_EMBED_API_KEY` | empty (key-less embed) | optional |
| `SHORT_LINK_RESOLUTION_ENABLED` / `SHORT_LINK_TIMEOUT_SECONDS` | `True` / `3` | as needed |
| `MEMORIES_MAX_PER_OUTING` | `20` | as needed |
| `DJANGO_EMAIL_BACKEND` | empty: emails, including password reset links, print in the runserver terminal | `brevo` (HTTPS API, works on PythonAnywhere's free tier) or `smtp` (paid plans) |
| `BREVO_API_KEY` / `DJANGO_EMAIL_HOST*` | empty | the credentials for the mailer you picked |
| `DEFAULT_FROM_EMAIL` / `SITE_URL` | empty / `http://127.0.0.1:8000` | a verified sender / `https://<your host>` |

Generate a real secret key with:

```powershell
python -c "from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())"
```

If `DJANGO_DEBUG` is off and no strong key is set, Django refuses to start with a clear error. **Never commit `.env`.** Only `.env.example`, which contains placeholders, is tracked.

### Working in the original local checkout

In the original checkout, the virtual environment is the **parent** folder (`myworld/`), so activate it with `..\Scripts\Activate.ps1` from this folder. `.env` already exists there with a generated key.

While `DJANGO_DEBUG=True`, uploaded media is served from `/media/`. To fill in coordinates for outings created before the map feature, run `python manage.py sync_outing_locations` (add `--resolve-short-links` to also look up short links).

## Translations

The app is in English, Bahasa Melayu and 简体中文. Switch with the globe menu in the header. After adding or changing text:

```powershell
python manage.py update_translations    # adds new strings to locale/*/LC_MESSAGES/django.po
# fill in the empty msgstr lines in both files, then:
python manage.py compile_translations
```

Neither command needs GNU gettext. Details: `docs/2026-12-13-full-system-translation.md`.

## Run the tests

```powershell
python manage.py test                  # 979 tests, no internet access needed
python manage.py test outings -v 2     # list each test
```

Tests write uploads to a temporary `MEDIA_ROOT` that is created for each test and deleted afterwards, so they never touch `media/`. Short-link lookups are faked, and the real fetcher is tested only against a local throwaway server. One test asks git which files `git add -A` would stage and fails if `.env`, the database, media, or venv files would be included.

## Publishing to GitHub

The git repository root is `myworld/`, which is also the virtual environment. The root `.gitignore` ignores everything there except `my_little_circle/`, `README.md`, and `.gitignore`, so the venv can't be committed. `my_little_circle/.gitignore` also ignores `.env`, `db.sqlite3`, `media/`, `__pycache__/`, `venv/`, `.venv/`, and IDE folders. Before you push, check what would be committed:

```powershell
git -C .. add --dry-run --all     # should list only project source files and .env.example
git -C .. status
```

Push branches normally (`git push -u origin main`). Don't use `git push --mirror`: the repository also holds empty checkpoint refs under `refs/agents/`, created by the agent host tool, and they shouldn't be published.

## Deploy to PythonAnywhere

WhiteNoise serves static files once `collectstatic` has run into `staticfiles/`. Uploaded media is served by a `/media/` static mapping in PythonAnywhere's Web tab. In production, set `DJANGO_DEBUG=False`, a strong `DJANGO_SECRET_KEY`, `DJANGO_ALLOWED_HOSTS=<username>.pythonanywhere.com` and `DJANGO_CSRF_TRUSTED_ORIGINS=https://<username>.pythonanywhere.com` in `.env`. Password reset emails need a real mailer. **PythonAnywhere's free tier blocks outbound SMTP**, so use `DJANGO_EMAIL_BACKEND=brevo` there, or upgrade and use SMTP. After setting it up, run `python manage.py send_test_email you@example.com` on the server. First-time setup and email are covered in [`docs/2026-12-09-pythonanywhere-deployment-update.md`](docs/2026-12-09-pythonanywhere-deployment-update.md).

### Update the live site

After pushing to `main`, in a PythonAnywhere Bash console:

```bash
cd ~/myworld
source ~/.virtualenvs/circle/bin/activate
git pull origin main
cd my_little_circle
pip install -r requirements.txt
cp db.sqlite3 db-backup-$(date +%F-%H%M).sqlite3
python manage.py migrate
python manage.py collectstatic --noinput
python manage.py check --deploy
```

Then click **Reload** in the Web tab. Compiled translations are in git, so `compilemessages` isn't needed. The checks before pushing, the `/static/` and `/media/` mappings, and how to go back are in [`docs/pythonanywhere-deploy.md`](docs/pythonanywhere-deploy.md).

## Folder structure

```
my_little_circle/
├── manage.py
├── requirements.txt
├── .env.example               # config template (tracked)
├── .env                       # your local config + secret key (git-ignored)
├── .gitignore
├── db.sqlite3                 # local SQLite database (git-ignored)
├── media/                     # uploads (git-ignored): outing_banners/, outing_images/<outing_id>/
├── docs/                      # dated decision logs
├── templates/registration/    # login.html, register.html
├── my_little_circle/          # settings (env-driven), env.py loader, root urls, wsgi/asgi
└── outings/                   # the app
    ├── models.py              # Outing (+ permission/upcoming querysets), OutingImage, Activity, ActivityVote, JoinRequest
    ├── forms.py               # OutingForm (dates, images, location sync), ActivityForm, InviteMemberForm, RegistrationForm
    ├── views.py               # all views (function-based)
    ├── urls.py
    ├── admin.py
    ├── maps.py                # location parsing, Google Maps URLs, safe short-link resolver
    ├── calendar.py            # .ics (RFC 5545) generator
    ├── management/commands/   # sync_outing_locations
    ├── migrations/            # 0001–0015
    ├── templates/outings/     # base, list, detail, form, map, activity, invite, join requests
    └── tests/                 # models, forms, access, flows, location, short links, calendar, map, settings/env
```

## Routes

| URL | Purpose |
|---|---|
| `/` | Outing list (`?visibility=all\|public\|private\|mine`) |
| `/add/` | Create an outing |
| `/map/` | Map of upcoming outings that have coordinates |
| `/<id>/` | Outing detail |
| `/<id>/calendar.ics` | Download the outing as a calendar event (same access rules as the detail page) |
| `/<id>/edit/` · `/<id>/delete/` | Edit or delete (organizer only) |
| `/<id>/memories/add/` | Add photos to the Memories album (people on the outing, once it's over) |
| `/<id>/memories/<image_id>/caption/` | Change a photo's caption (uploader or organizer) |
| `/<id>/memories/<image_id>/delete/` | Delete a photo (uploader or organizer) |
| `/outings/<id>/activities/add/` | Suggest an activity (participants) |
| `/activities/<id>/vote/` · `/activities/<id>/delete/` | Vote or withdraw a vote · remove an activity |
| `/outings/<id>/join/` | Request to join a public outing |
| `/outings/<id>/requests/` | Review join requests (organizer only) |
| `/outings/<id>/invite/` | Invite a member (organizer only) |
| `/outings/<id>/members/<user_id>/remove/` | Remove a member (organizer only) |
| `/?visibility=mine`, `/?visibility=mine&when=past` | My outings: upcoming, and past ones with their Memories |
| `/?q=…&place=…&activity=…&date_from=…&date_to=…` | Search and filter the list |
| `/?visibility=mine&when=past&status=…&show=archived` | My outings, with its extra Status and Show filters |
| `/<id>/status/` · `/<id>/archive/` | Change status · archive or unarchive (organizer only) |
| `/outings/<id>/rank/` | Save a ranked ballot (ranked-voting outings) |
| `/activities/<id>/comments/add/` · `/comments/<id>/delete/` | Comment on an activity (participants) |
| `/members/<username>/` · `/profile/edit/` | Member profile · edit your own |
| `/friends/` | Friends and friend requests |
| `/notifications/` | Your notifications |
| `/accounts/login/` · `/accounts/register/` · `/admin/` | Auth and admin |

## What's next

These are ideas, not current features. The items shipped on 2026-12-05 are listed in `docs/2026-12-05-planning-social-media-notifications.md`.

- Per-user time zones, and a built-in scheduler for `send_outing_reminders`.
- Notification pagination and pruning, plus blocking for friend requests.
- Full-text search once the app moves to PostgreSQL.
- Production setup: PostgreSQL, object storage for media, hashed (manifest) static files, and self-hosted front-end assets and map tiles in place of CDNs.
