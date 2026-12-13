"""Every sentence the browser scripts can show, in one translatable place.

``base.html`` prints ``js_strings()`` as JSON (``{% js_strings %}``) in the
page's language, and scripts read it with ``olcText("key", {param: value})``.
There is no second gettext domain and no extra request. ``%(name)s``
placeholders are filled in by ``olcText``.

Keys ending in ``_html`` contain markup and may go into innerHTML; they never
take parameters. Everything else must go through textContent.
"""

from django.utils.translation import gettext_lazy as _

JS_STRINGS = {
    # Copy and share (app.js hooks 7 and 8)
    "copied": _("Copied!"),
    "link_copied": _("Link copied to your clipboard."),
    "copy_failed": _("Couldn't copy automatically. The link is selected: press Ctrl+C (or ⌘C)."),
    "share_unavailable_copied": _(
        "Sharing isn't available in this browser. The link was copied instead, so you can paste it anywhere."
    ),
    "share_unavailable": _("Sharing isn't available in this browser. Copy the link above to share it."),
    "share_failed_copied": _(
        "Couldn't open your device's share sheet. The link was copied instead, so you can paste it anywhere."
    ),
    "share_failed": _("Couldn't open your device's share sheet. Copy the link above to share it."),
    # Outing chat (hook 10)
    "chat_gone": _("This chat isn't available any more. Reload the page."),
    "chat_empty_message": _("Write something first."),
    "chat_send_failed": _("That message couldn't be sent. Try again."),
    "chat_send_offline": _("You seem to be offline, so the message wasn't sent."),
    "chat_deleted": _("Message deleted."),
    "chat_delete_failed": _("That message couldn't be deleted."),
    "chat_delete_offline": _("You seem to be offline, so the message wasn't deleted."),
    "chat_start": _("This is the start of the chat."),
    "chat_older_failed": _("Older messages couldn't be loaded. Try again."),
    # Photo pickers (FilePond, base.html)
    "photos_idle_html": _(
        '<strong>Drop photos here</strong> or <span class="filepond--label-action">browse</span>'
    ),
    "photos_hint_html": _("JPG, PNG, GIF or WebP, up to 5 MB each"),
    "banner_idle_html": _(
        '<strong>Drop a banner image</strong> or <span class="filepond--label-action">browse</span>'
    ),
    "banner_hint_html": _("A wide photo works best, up to 5 MB"),
    "photo_type_not_allowed": _("Only JPG, PNG, GIF or WebP images"),
    "photo_expected_types": _("Use a JPG, PNG, GIF or WebP image"),
    "photo_too_big": _("This image is over 5 MB"),
    "photo_max_size": _("Images must be 5 MB or smaller"),
    "photo_invalid": _("Some of these files can't be used"),
    "photo_loading": _("Loading"),
    "photo_load_error": _("Couldn't load this file"),
    "photo_preparing": _("Preparing…"),
    "photo_tap_cancel": _("tap to cancel"),
    "photo_tap_retry": _("tap to retry"),
    "photo_remove": _("Remove"),
    "photo_too_many": _("Too many photos"),
    "photo_total_too_big": _("Total size too large"),
    "photo_size_waiting": _("Checking the size"),
    "photo_size_unknown": _("Size not available"),
    # "Use my location" (outing_form.html)
    "geo_insecure": _("Tip: “Use my current location” works over https or on localhost."),
    "geo_denied": _(
        "Location permission was denied. Allow it in your browser settings, or type the place instead."
    ),
    "geo_unavailable": _("Your position isn't available right now. Try again, or type the place instead."),
    "geo_timeout": _("Finding your position took too long. Try again."),
    "geo_failed": _("Couldn't get your location."),
    "geo_finding": _("Finding your location…"),
    "geo_set": _("Location set to your current position."),
    "geo_set_accuracy": _("Location set to your current position (accurate to about %(meters)s m)."),
    "geo_undo": _("Undo"),
    "geo_restored": _("Restored the previous location."),
    # Map page (outing_map.html)
    "map_pinned": _("Pinned location"),
    "map_approximate": _("approximate: found from the place name"),
    "map_directions": _("Directions"),
    "map_zoom_in": _("Zoom in"),
    "map_zoom_out": _("Zoom out"),
    "map_attribution_html": _(
        '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
    ),
}


def js_strings():
    """``JS_STRINGS`` in the active language, ready for ``json_script``."""
    return {key: str(text) for key, text in JS_STRINGS.items()}
