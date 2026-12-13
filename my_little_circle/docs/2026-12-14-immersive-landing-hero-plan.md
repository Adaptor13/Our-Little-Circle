# Plan: immersive landing hero

Decision log: `2026-12-14-immersive-landing-hero.md`. Two Ralph Loop passes: build and look, then critique and refine.

## Design

**Subject:** a day outdoors with friends. The photo in `img/hero-bg.jpg` shows one person, arms open to the trees. That gesture is the one memorable thing; everything else stays quiet.

| Role | Value |
|---|---|
| Overlay and fallback | pine `#173b2f`, fern `#2f6b4f` |
| Headline | white |
| Lead and step text | pale lichen `#e6efe6` |
| Step badges, main button | marigold `#f2b33d` with pine text |

**Type:** the app's Bricolage Grotesque, condensed and at weight 800 for the headline.

**Layout, wide:** text on the left over shaded foliage, the person on the right, the four steps as one glass strip along the bottom, so the order reads as a route and nothing covers the person.

```
| nav                                             |
| Pick a day,                       \  o  /       |
| pick a place, ...                   [ ]         |
| lead                                            |
| [Create an account] [Log in]                    |
| +-1--------+-2--------+-3--------+-4--------+   |
| +----------+----------+----------+----------+   |
| Public outings, filters                         |
```

**Layout, phone:** text, a gap where the hat and arms show, then the steps stacked in the same glass panel.

**Rejected first idea:** text left and a tall glass card right, the usual travel-site layout. The card would sit on top of the person.

## Structure

- `base.html`: `<main>` spans the page and wraps a new empty `{% block hero %}` plus the usual `.container`. Full width comes from the structure, not from `100vw` tricks that cause sideways scrolling, and "Skip to content" still lands before the `<h1>`.
- `outing_list.html`: the hero moves into that block, still only when `show_landing_hero`. All `{% url %}` and `{% translate %}` tags stay.

## Photo

- Web versions are generated once with Pillow and committed. Wide (2400 and 1600 px) and tall (900 px) WebP crops, without metadata.
- Mirrored, so the person stands on the right and the text gets the calm side.
- `<picture>` with `srcset`, `fetchpriority="high"`, empty `alt` (decorative). Members never download it.
- The app keeps static files in `outings/static/outings/`, so the photo stays there rather than in a new `static/images/`.
- Fallback: a pine-to-fern gradient behind the picture.

## Contrast and access

- White text at least 4.5:1 against the brightest pixels behind it, measured on the rendered page.
- Without `backdrop-filter`, or with reduced transparency, the panel becomes nearly solid pine. Forced colours drop the photo.

## Tests

Update `test_landing.py`: hero markup, photo sources exist and stay small, fallback and glass guards in the CSS, members get no photo.
