# 2026-12-09: More share options and a QR code on the outing detail page

> **Update (same day):** the Text message, WhatsApp and Telegram buttons described below were removed. The native share sheet already covers them, and a single Email link is now the fallback. See `2026-12-09-share-card-cleanup-and-friend-search.md`. The QR code part is unchanged.

## Goal

The **Share this outing** card only offered a copy-link field. Members asked for easier ways to pass an outing on: show a code on a phone for someone at the table to scan, send it straight to a chat app, or use the phone's own share sheet. The existing copy link had to keep working exactly as before.

## What changed

### QR code, generated on our server (`outings/qr.py`)
- A small dependency-free encoder ported from Project Nayuki's reference QR generator (MIT). It covers UTF-8 byte mode, error-correction level **M**, versions 1–10 (up to 213 bytes; a share URL is about 60), Reed–Solomon error correction and the standard mask-penalty selection.
- `encode(text, mask=None)` returns a `QrMatrix`. `to_svg()` draws a single-path SVG with crisp edges, a white quiet zone and an escaped `<title>`. `to_png()` renders with Pillow, which is already a dependency. Text that's too long raises `QrDataTooLong`.
- **Why on the server, without a library:**
  - **Privacy:** a private outing's URL never goes to a third-party QR API or a CDN script.
  - **No JS needed:** the code is a plain `<img>`.
  - **`requirements.txt` stays three packages.**
  - **Testable:** golden hashes in the tests.
- Rejected:
  - a JS QR library from jsDelivr: a third-party request, and no QR without JS
  - the `qrcode` or `segno` packages: extra dependencies for about 300 lines of code
  - remote QR image APIs: these leak the link
- **Correctness:** during development the encoder's output was compared module by module with the `qrcode` package (versions 1–10, all 8 masks, ASCII and non-ASCII text) and decoded with zxing-cpp. That includes decoding the QR from a browser screenshot of the page. Neither package is a dependency. segno differs only in that it inserts an extra `0x00` codeword after the terminator, which readers ignore.

### QR views (`outing_qr`, routes `outing_qr_svg` and `outing_qr_png`)
- `/<uuid>/qr.svg` and `/<uuid>/qr.png` encode the same absolute `share_url` as the card, so it is https in production. With `?download=1` they add `Content-Disposition: attachment; filename="<slug>-qr.png|svg"`.
- **Access matches the share card:** the user must be a participant (`is_participant`) **and** able to view the outing (`can_view`).
  - Everyone else gets **404**, including anonymous visitors (no login redirect, like `.ics`), strangers on public outings, and approved members of an outing that has since turned private.
  - Both routes are in the `test_public_ids.py` direct-URL matrix.
- `Cache-Control: private, no-store`. The SVG also gets a strict `Content-Security-Policy` (`default-src 'none'`) in case someone opens it directly.
- A `QrDataTooLong` becomes a 404, never a 500, and the page's fallback takes over.

### Share card (`_share_link.html`)
- The URL field, the **Copy link** button, `data-copy-*` and the privacy hint are unchanged.
- **Share…** (`data-native-share`) opens the device's share sheet through the Web Share API.
  - It is rendered `hidden`, and `app.js` hook 8 shows it only when `navigator.share` exists and `canShare()` accepts the data.
  - If the user cancels (`AbortError`), nothing happens. Any other failure writes a friendly message to the card's existing `role="status"` line.
- **Quick links:** Email (`mailto:`), Text message (`sms:?&body=`, which works on iOS and Android), WhatsApp (`wa.me`) and Telegram (`t.me/share/url`).
  - They are plain links built in `outings/sharing.py` (`share_targets()`, `share_message()`), never in templates.
  - Values are percent-encoded with `%20`, because mail and SMS apps show `+` literally.
  - External links open in a new tab with `rel="noopener noreferrer"` and a screen-reader "(opens in a new tab)" label.
  - There are no brand logos, in line with the identity rules: they use the generic `message`/`mail` icons with text.
- **QR code:** a native `<details>` labelled **Show QR code**, so it opens without JS.
  - The `<img>` is `loading="lazy"`, so the QR is requested only when someone opens the panel. It is followed by a hint ("Scan with a phone camera…", plus "Only invited people can see it" on private outings) and **Download PNG** / **Download SVG** links.
  - **Fallback:** `app.js` hook 9 listens for the image's `error`. On error it hides the image, hint and downloads and shows "Couldn't show the QR code here. Copy the link above instead."
- New icons: `share`, `qr`, `mail`. New CSS: `.share-actions`, `.share-qr`, `.share-qr-frame` and `.share-qr-downloads`, using tokens only and no shadows.
- `outing_detail` adds `share_text` and `share_targets` to the context. `share_targets` is empty for non-participants.

## Tests
- New `outings/tests/test_sharing.py` (26 tests):
  - **Encoder:** golden hashes for a version-4 and a version-7 symbol, smallest-version selection, the capacity limit, finder, timing and dark-module placement, BCH-valid format bits naming level M and the chosen mask, UTF-8 input, well-formed SVG with an escaped title, and PNG size and quiet zone.
  - **`sharing.py`:** URL present in every target, encoding of `&`, quotes and non-ASCII text, `%20` not `+`, and the external flags.
  - **Views:** SVG and PNG for the owner, invited and approved members; headers; downloads; https follows the request; 404 for strangers, anonymous visitors, members of an outing that turned private, and too-long data.
  - **Card:** participants see the QR, downloads, hidden native share and four encoded quick links. Strangers and anonymous visitors see none of these. The copy link is still present.
- `test_public_ids.py`: both QR routes were added to `OUTING_ROUTES`, and anonymous visitors expect 404, as for `.ics`.
- Full suite: **373 tests pass**. `check` and `makemigrations --check` are clean, and there are no model changes.
- Manual check in Chromium (Playwright) on a scratch database, at 1280 and 390 px:
  - No horizontal overflow.
  - The QR rendered and decoded to the outing URL.
  - "Copied!" still works.
  - The downloads return attachments.
  - A forced QR 404 shows the fallback message.
  - Share… is hidden when `navigator.share` is missing.
  - There are no console errors.

## Notes
- The quick links and native share send the outing's **title** to the app the member picks. That is the member's explicit choice, and the link itself still grants nothing to people who aren't invited.
- `MAX_VERSION = 10` is deliberate. If longer data is ever needed, add the level-M table entries for versions 11–40 and extend the golden tests.
