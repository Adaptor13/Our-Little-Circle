"""Share text and the email fallback for the outing detail page's share card.

The card relies on the device's own share sheet (Web Share API), which
already lists the member's messaging apps, so there are no per-app buttons.
The one link built here is the email fallback, shown when the browser has no
share sheet (or no JS). Like map links in ``maps.py``, it is built here and
never in templates. Nothing here makes a network call.
"""

from urllib.parse import quote, urlencode


def share_message(outing):
    return f"Join me for “{outing.title}” on Our Little Circle"


def email_share_href(url, title, text):
    """``mailto:`` link with the outing in the subject and the link in the body.

    ``quote_via=quote`` gives %20 for spaces: mail apps show "+" literally.
    """
    return "mailto:?" + urlencode(
        {"subject": title, "body": f"{text}: {url}"}, quote_via=quote
    )
