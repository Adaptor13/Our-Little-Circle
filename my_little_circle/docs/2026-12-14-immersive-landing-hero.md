# Immersive landing hero (2026-12-14)

Plan: `2026-12-14-immersive-landing-hero-plan.md`. Built in two passes with the `frontend-design` skill and a Ralph Loop (`--max-iterations 2`). Replaces the lichen-band hero in `2026-12-09-landing-hero-and-signed-in-list.md`; who sees the hero is unchanged.

## What was built

- Signed-out visitors get an edge-to-edge photo under a pine overlay, with a white headline, an amber **Create an account** and an outlined **Log in**.
- The four steps sit on a glass panel: a strip of four on wide screens, two by two on tablets, stacked on phones.
- Members never see the hero or download the photo.

## Decisions

**A strip, not a card beside the text.** The photo's point is the person with open arms. A tall card on the right would cover them. Along the bottom, the steps also read in order.

**The photo.** `img/hero-bg.jpg` was already in the project: 7360 × 4912, 6.6 MB, with camera metadata. Visitors get WebP versions instead, without metadata and mirrored so the text has the calm side:

| File | For | Size |
|---|---|---|
| `hero-wide-1600.webp`, `hero-wide-2400.webp` | 768 px and up | 58 KB, 92 KB |
| `hero-tall-900.webp` | phones | 46 KB |

The original is git-ignored, so it stays on the PC and never reaches the server. Static files stay in `outings/static/outings/`, where the rest are, instead of a new `static/images/`.

**`{% block hero %}` in `base.html`.** `<main>` now spans the page and holds the hero block plus the usual container, so the hero is full width without `100vw`, which causes sideways scrolling. The skip link still lands before the heading.

**Gradients.** The design rules ban them as decoration. Here one is the overlay that makes the text readable and the other shows when the photo can't.

**Amber button.** On the dark photo the usual fern button nearly disappears. Signing up is what matters most on this page, which is what marigold is for.

**Fallbacks.** No photo: a pine-to-fern gradient. No `backdrop-filter`: an almost solid panel. Reduced transparency: a solid panel. Forced colours: no photo.

## What pass 2 changed

| Seen in pass 1 | Change |
|---|---|
| Hat cut off on phones | Tighter crop and a gap where the hat and arms show; buttons share a row |
| Steps below the fold at 1280 × 800 | Smaller headline and tighter spacing; now fits in all three languages |
| Raised hand behind the headline at 1920 px | Photo moved down on wide screens |
| Contour lines crossing the step text | Faded to less than half |
| Intro text at 2.4:1 on tablets | Narrower text and a wider overlay |
| Steps at 3.5:1 and Log in at 3.3:1 on phones | Darker panel and button |

Contrast was measured on the rendered English page at seven widths from 320 to 1920 px, using the brightest pixel behind each text:

| Text | Lowest contrast |
|---|---|
| Headline | 5.0:1 |
| Intro | 5.3:1 |
| Log in | 5.3:1 |
| Steps | 4.9:1 (about 5:1 at 320 px, calculated from a slightly darker panel) |

**If you change the photo or lighten the overlay, measure again.**

## To know

- The photo looks like stock. Check that its licence covers this site and whether it needs a credit.
- The headline breaks after "pick", not between phrases. Forcing the break would need markup inside the translated sentence.

## Verification

- Full suite: 979 tests pass. `test_landing.py`: structure, photo files present, WebP, under 500 KB and without metadata, CSS fallbacks, members get no photo.
- Browser: 320 to 1920 px in three languages, no sideways scrolling or script errors. Other pages keep their layout after the `base.html` change.
