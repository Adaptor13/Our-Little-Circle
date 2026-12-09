"""More ways to share an outing: the QR code encoder and views, the native
share button with its email fallback, and the (deliberately small) share card."""

import hashlib
from io import BytesIO
from unittest import mock
from urllib.parse import parse_qs, quote, urlsplit
from xml.etree import ElementTree

from django.test import SimpleTestCase
from django.urls import reverse
from PIL import Image

from outings import qr
from outings.models import JoinRequest, Outing
from outings.sharing import email_share_href, share_message

from .helpers import MediaTestCase

SVG_NS = "{http://www.w3.org/2000/svg}"


def matrix_hash(modules):
    rows = ("".join("1" if cell else "0" for cell in row) for row in modules)
    return hashlib.sha256("\n".join(rows).encode()).hexdigest()


def read_format_bits(matrix):
    """Both copies of the 15 format bits, unmasked, as (ecl bits, mask)."""
    m, size = matrix.is_dark, matrix.size
    first = [m(8, i) for i in range(6)] + [m(8, 7), m(8, 8), m(7, 8)]
    first += [m(14 - i, 8) for i in range(9, 15)]
    second = [m(size - 1 - i, 8) for i in range(8)]
    second += [m(8, size - 15 + i) for i in range(8, 15)]
    copies = []
    for bits in (first, second):
        value = sum(1 << i for i, dark in enumerate(bits) if dark) ^ 0x5412
        data = value >> 10
        rem = data
        for _ in range(10):
            rem = (rem << 1) ^ ((rem >> 9) * 0x537)
        copies.append((value == (data << 10 | rem), data >> 3, data & 7))
    return copies


class QrEncoderTests(SimpleTestCase):
    """The golden hashes were cross-checked against the `qrcode` package
    (all eight masks, versions 1–10) and decoded with zxing-cpp; neither is a
    dependency of the app."""

    URL = "https://example.com/3f2a1c9e-8b7d-4e6f-9a0b-1c2d3e4f5a6b/"

    def test_matches_reference_implementation(self):
        self.assertEqual(
            matrix_hash(qr.encode(self.URL, mask=3).modules),
            "b3be102f1bbdc9a8d2f3fa1f3ea3dd854d7ffc66356cd12f4ebf013a0416ad7a",
        )
        # Version 7+ adds version-information blocks and more alignment patterns.
        big = qr.encode("y" * 120, mask=5)
        self.assertEqual(big.version, 7)
        self.assertEqual(
            matrix_hash(big.modules),
            "4e424ade3b6c24a394e125b8ac3d478329e14035df1d31016785c95677355007",
        )

    def test_picks_the_smallest_version(self):
        self.assertEqual((qr.encode("a").version, qr.encode("a").size), (1, 21))
        self.assertEqual(qr.encode(self.URL).version, 4)
        self.assertEqual(qr.encode("q" * 213).version, qr.MAX_VERSION)

    def test_too_long_raises(self):
        with self.assertRaises(qr.QrDataTooLong):
            qr.encode("q" * 214)

    def test_rejects_bad_mask(self):
        with self.assertRaises(ValueError):
            qr.encode("a", mask=8)

    def test_function_patterns(self):
        matrix = qr.encode(self.URL)
        size = matrix.size
        for cx, cy in ((3, 3), (size - 4, 3), (3, size - 4)):
            self.assertTrue(matrix.is_dark(cx, cy))  # Finder centre
            self.assertFalse(matrix.is_dark(cx + 2, cy))  # Light ring
            self.assertTrue(matrix.is_dark(cx + 3, cy))  # Dark outer ring
        for i in range(8, size - 8):  # Timing patterns alternate
            self.assertEqual(matrix.is_dark(6, i), i % 2 == 0)
            self.assertEqual(matrix.is_dark(i, 6), i % 2 == 0)
        self.assertTrue(matrix.is_dark(8, size - 8))  # The dark module

    def test_format_bits_are_valid_and_name_level_m_and_mask(self):
        for mask in range(8):
            matrix = qr.encode(self.URL, mask=mask)
            for valid, ecl, found_mask in read_format_bits(matrix):
                self.assertTrue(valid)
                self.assertEqual(ecl, 0)  # Level M
                self.assertEqual(found_mask, mask)
        auto = qr.encode(self.URL)
        self.assertEqual(read_format_bits(auto)[0][2], auto.mask)

    def test_non_ascii_text_is_utf8(self):
        self.assertEqual(qr.encode("é漢字").version, 1)

    def test_svg_is_well_formed_and_escapes_title(self):
        svg = qr.to_svg(qr.encode(self.URL), title='Tea & "cake" <now>')
        root = ElementTree.fromstring(svg)
        self.assertEqual(root.tag, f"{SVG_NS}svg")
        self.assertEqual(root.get("viewBox"), "0 0 41 41")  # 33 + 2 × 4 border
        self.assertEqual(root.find(f"{SVG_NS}title").text, 'Tea & "cake" <now>')
        self.assertNotIn("<now>", svg)
        self.assertNotIn("<script", svg)

    def test_png_has_expected_size(self):
        image = Image.open(BytesIO(qr.to_png(qr.encode("a"), scale=4, border=2)))
        self.assertEqual(image.format, "PNG")
        self.assertEqual(image.size, ((21 + 4) * 4, (21 + 4) * 4))
        self.assertEqual(image.convert("L").getpixel((0, 0)), 255)  # Quiet zone
        self.assertEqual(image.convert("L").getpixel((2 * 4, 2 * 4)), 0)  # Finder


class EmailShareTests(SimpleTestCase):
    URL = "https://circle.example/3f2a1c9e-8b7d-4e6f-9a0b-1c2d3e4f5a6b/"

    def test_email_link_carries_title_text_and_url(self):
        title = 'Tea & "cake" in Zürich'
        href = email_share_href(self.URL, title, f"Join me for {title}")
        self.assertTrue(href.startswith("mailto:?subject="))
        params = parse_qs(urlsplit(href).query)
        self.assertEqual(params["subject"], [title])
        self.assertEqual(params["body"], [f"Join me for {title}: {self.URL}"])

    def test_special_characters_are_percent_encoded(self):
        href = email_share_href(self.URL, 'Tea & "cake" in Zürich', "Join me")
        self.assertIn("%20", href)
        self.assertNotIn("+", href)
        self.assertNotIn("&cake", href)
        self.assertIn(quote('Tea & "cake" in Zürich'), href)

    def test_share_message(self):
        self.assertEqual(
            share_message(Outing(title="Picnic")), "Join me for “Picnic” on Our Little Circle"
        )


class QrViewTests(MediaTestCase):
    def setUp(self):
        self.public = self.make_outing(title="Open hike", visibility=Outing.PUBLIC)
        self.private = self.make_outing(title="Secret dinner")
        self.private.invited_members.add(self.friend)

    def qr_url(self, outing, fmt="svg"):
        return reverse(f"outing_qr_{fmt}", args=[outing.public_id])

    def test_urls_use_uuid(self):
        self.assertEqual(self.qr_url(self.public), f"/{self.public.public_id}/qr.svg")
        self.assertEqual(self.qr_url(self.public, "png"), f"/{self.public.public_id}/qr.png")

    def test_owner_gets_svg(self):
        self.login(self.owner)
        response = self.client.get(self.qr_url(self.private))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "image/svg+xml")
        self.assertEqual(response["Cache-Control"], "private, no-store")
        self.assertIn("default-src 'none'", response["Content-Security-Policy"])
        self.assertNotIn("Content-Disposition", response)
        root = ElementTree.fromstring(response.content)
        self.assertEqual(root.find(f"{SVG_NS}title").text, "QR code for Secret dinner")

    def test_invited_member_gets_png(self):
        self.login(self.friend)
        response = self.client.get(self.qr_url(self.private, "png"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "image/png")
        self.assertEqual(response["Cache-Control"], "private, no-store")
        self.assertTrue(response.content.startswith(b"\x89PNG\r\n\x1a\n"))
        Image.open(BytesIO(response.content)).verify()

    def test_approved_member_of_public_outing(self):
        JoinRequest.objects.create(outing=self.public, user=self.stranger, status=JoinRequest.APPROVED)
        self.login(self.stranger)
        self.assertEqual(self.client.get(self.qr_url(self.public)).status_code, 200)

    def test_download_sends_attachment(self):
        self.login(self.owner)
        for fmt in ("svg", "png"):
            response = self.client.get(self.qr_url(self.private, fmt) + "?download=1")
            self.assertEqual(
                response["Content-Disposition"], f'attachment; filename="secret-dinner-qr.{fmt}"'
            )

    def test_encodes_the_absolute_share_url_and_follows_https(self):
        self.login(self.owner)
        with mock.patch("outings.views.qr.encode", wraps=qr.encode) as encode:
            self.client.get(self.qr_url(self.public))
            self.client.get(self.qr_url(self.public), secure=True)
        self.assertEqual(
            [c.args[0] for c in encode.call_args_list],
            [
                f"http://testserver/{self.public.public_id}/",
                f"https://testserver/{self.public.public_id}/",
            ],
        )

    def test_non_participants_get_404(self):
        self.login(self.stranger)
        for outing in (self.public, self.private):
            for fmt in ("svg", "png"):
                self.assertEqual(self.client.get(self.qr_url(outing, fmt)).status_code, 404)

    def test_anonymous_gets_404_not_login_redirect(self):
        for outing in (self.public, self.private):
            self.assertEqual(self.client.get(self.qr_url(outing)).status_code, 404)

    def test_approved_member_loses_access_when_outing_turns_private(self):
        JoinRequest.objects.create(outing=self.public, user=self.stranger, status=JoinRequest.APPROVED)
        self.public.visibility = Outing.PRIVATE
        self.public.save()
        self.login(self.stranger)
        self.assertEqual(self.client.get(self.qr_url(self.public)).status_code, 404)

    def test_data_too_long_is_404_not_500(self):
        self.login(self.owner)
        with mock.patch("outings.views.qr.encode", side_effect=qr.QrDataTooLong("too long")):
            self.assertEqual(self.client.get(self.qr_url(self.public)).status_code, 404)


class ShareCardOptionsTests(MediaTestCase):
    def setUp(self):
        self.public = self.make_outing(title="Open hike", visibility=Outing.PUBLIC)
        self.private = self.make_outing(title="Secret dinner")
        self.private.invited_members.add(self.friend)

    def test_participant_sees_copy_native_share_email_fallback_and_qr(self):
        self.login(self.owner)
        response = self.client.get(self.public.get_absolute_url())
        share_url = f"http://testserver/{self.public.public_id}/"
        # Copy link is untouched.
        self.assertContains(response, 'data-copy-target="shareUrl"')
        self.assertContains(response, 'data-copied-text="Copied!"')
        # Native share starts hidden; app.js shows it only where it works and
        # copies the link instead if the sheet fails.
        self.assertContains(response, f'data-share-url="{share_url}" hidden')
        self.assertContains(response, 'data-copy-source="shareUrl"')
        self.assertContains(response, "Join me for “Open hike” on Our Little Circle")
        # One fallback link (visible without JS / share sheet).
        self.assertContains(response, "data-share-fallback", count=1)
        self.assertContains(response, "Email link")
        self.assertContains(
            response,
            "mailto:?subject=Open%20hike&amp;body=Join%20me%20for%20%E2%80%9COpen%20hike"
            f"%E2%80%9D%20on%20Our%20Little%20Circle%3A%20{quote(share_url, safe='')}",
        )
        # QR code with both downloads.
        self.assertContains(response, 'data-testid="share-qr"')
        self.assertContains(response, "Show QR code")
        self.assertContains(response, f'src="/{self.public.public_id}/qr.svg"')
        self.assertContains(response, f'href="/{self.public.public_id}/qr.png?download=1"')
        self.assertContains(response, f'href="/{self.public.public_id}/qr.svg?download=1"')
        self.assertContains(response, "data-qr-fallback hidden")

    def test_redundant_per_app_buttons_are_gone(self):
        self.login(self.owner)
        response = self.client.get(self.public.get_absolute_url())
        for gone in ("wa.me", "t.me/share", "sms:", "WhatsApp", "Telegram", "Text message", "data-share-target"):
            self.assertNotContains(response, gone)
        self.assertNotContains(response, 'target="_blank" rel="noopener noreferrer"')
        self.assertNotIn("share_targets", response.context)
        # Exactly three kinds of control: copy, share (or email) and the QR panel.
        card = response.content.decode().split('data-testid="share-actions"')[1].split("</div>")[0]
        self.assertEqual(card.count("<button"), 1)
        self.assertEqual(card.count("<a "), 1)

    def test_private_outing_qr_hint(self):
        self.login(self.friend)
        response = self.client.get(self.private.get_absolute_url())
        self.assertContains(response, 'data-testid="share-qr"')
        self.assertContains(response, "Only invited people can see it.")

    def test_non_participants_and_anonymous_see_no_share_options(self):
        self.login(self.stranger)
        response = self.client.get(self.public.get_absolute_url())
        self.assertNotContains(response, 'data-testid="share-qr"')
        self.assertNotContains(response, "data-native-share")
        self.assertNotContains(response, "data-share-fallback")
        self.assertNotContains(response, "qr.svg")
        self.assertEqual(response.context["share_email_href"], "")
        self.client.logout()
        response = self.client.get(self.public.get_absolute_url())
        self.assertNotContains(response, 'data-testid="share-qr"')
        self.assertNotContains(response, "qr.svg")
