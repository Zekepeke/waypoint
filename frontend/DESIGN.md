# Waypoint Design System

Waypoint uses a warm editorial travel look: cream paper, near-black ink, one gold accent, a serif display face, and a clean sans for UI.
This document describes what exists in `src/styles/theme.css` today.
If this file and `theme.css` disagree, `theme.css` wins and this file is the bug.

## How it is wired

- `src/styles/theme.css` holds all tokens (`:root` custom properties), a Tailwind `@theme inline` block, keyframes, and the `.wp-*` component classes.
- `src/app/globals.css` imports Tailwind, then `theme.css`, then maps the font tokens to the `next/font` variables and styles `body`.
- `src/app/layout.tsx` loads Fraunces (normal and italic) and Outfit through `next/font/google` and exposes them as `--font-fraunces` and `--font-outfit`.
- `globals.css` overrides `--font-family-display` and `--font-family-body` after the `theme.css` import, so the literal `'Fraunces'` and `'Outfit'` names in `theme.css` are only a fallback.
  Do not remove that override or the fonts will silently fall back to Georgia and system-ui.
- The theme is light only.
  There is no dark mode block, and `prefers-color-scheme` is not handled.
  Dark bands on the landing page use the `--color-*-inverse` tokens; they are fixed sections, not a dark mode.

## Using tokens

There are three ways to consume the system, in order of preference:

1. A `.wp-*` class when one exists for the thing you are building.
2. A Tailwind utility generated from the `@theme inline` block (listed below).
3. `var(--token)` in CSS, or Tailwind's arbitrary syntax such as `bg-(--color-accent)` for tokens that have no utility.

Only the names in the `@theme inline` block become Tailwind utilities.
Tokens like `--color-accent` and `--color-text-secondary` are plain CSS variables, so `bg-accent` and `text-text-secondary` do not exist.

### Tailwind utilities available

| Utility | Resolves to |
| --- | --- |
| `bg-background`, `bg-ground` | cream `#faf8f4` |
| `bg-surface`, `bg-panel` | white `#ffffff` |
| `bg-surface-muted` | warm-100 `#f3efe8` |
| `border-border` | warm-200 `#e2ddd4` |
| `text-muted` | warm-700 `#756b5c` |
| `text-ink` | ink `#1a1712` |
| `text-amber`, `bg-amber`, `border-amber` | gold-700 `#a66f18` |
| `font-display` | Fraunces |
| `font-body`, `font-sans` | Outfit (`font-sans` is remapped in `globals.css`) |

`font-mono` is not themed and uses Tailwind's default monospace stack.

## Color

### Palette (raw values, do not use directly in components)

| Token | Value |
| --- | --- |
| `--palette-cream` | `#faf8f4` |
| `--palette-white` | `#ffffff` |
| `--palette-warm-100` | `#f3efe8` |
| `--palette-warm-200` | `#e2ddd4` |
| `--palette-warm-600` | `#8a8173` |
| `--palette-warm-700` | `#756b5c` |
| `--palette-ink` | `#1a1712` |
| `--palette-gold-100` | `#f4ead8` |
| `--palette-gold-400` | `#d4a24c` |
| `--palette-gold-700` | `#a66f18` |
| `--palette-gold-800` | `#8b5b12` |
| `--palette-gold-900` | `#70480d` |

### Semantic tokens (use these)

| Token | Value | Use |
| --- | --- | --- |
| `--color-background` | cream | page background |
| `--color-surface` | white | cards, panels, modals |
| `--color-surface-muted` | warm-100 | segmented control track, hover fills, skeletons, assistant chat bubbles |
| `--color-border` | warm-200 | all hairlines and outlines |
| `--color-text-primary` | ink | headings and body text |
| `--color-text-secondary` | warm-700 | supporting text, helper text, inactive tabs |
| `--color-text-placeholder` | warm-600 | input placeholders, utility buttons |
| `--color-accent` | gold-700 | primary actions, eyebrows, links, route line |
| `--color-accent-hover` | gold-800 | hover on accent |
| `--color-accent-pressed` | gold-900 | active on accent |
| `--color-accent-subtle` | gold-100 | selected chip, user chat bubble, focus ring fill |
| `--color-on-accent` | white | text on accent backgrounds |
| `--color-on-accent-muted` | white at 70% | secondary text on accent backgrounds |
| `--color-success` / `--color-success-subtle` | `#52705b` / `#e9f0ea` | success text / background |
| `--color-warning` / `--color-warning-subtle` | `#936719` / `#f7edd9` | warning text / background |
| `--color-error` / `--color-error-subtle` | `#a04437` / `#f7e9e6` | error text / background |
| `--color-info` / `--color-info-subtle` | `#4f6e78` / `#e7eff1` | info text / background |
| `--color-overlay` | ink at 45% | modal scrim |
| `--color-nav-background` | cream at 92% | translucent navbar |
| `--color-nav-background-inverse` | ink at 82% | translucent navbar over a dark section |
| `--color-surface-inverse` | ink | dark bands (landing statement, gallery, closing CTA) |
| `--color-text-inverse` | cream | text on `--color-surface-inverse` |
| `--color-text-inverse-secondary` | cream at 64% | supporting text on dark bands |
| `--color-border-inverse` | cream at 18% | hairlines on dark bands |
| `--color-accent-on-inverse` | gold-400 | gold emphasis, eyebrows, and focus on dark bands (gold-700 is too dim on ink) |
| `--color-photo-wash-start`, `--color-photo-wash-mid` | cream at 50% / 75% | gradient over hero photos (`.wp-hero-wash`) |
| `--color-google-blue`, `-green`, `-yellow`, `-red` | brand colors | the Google sign-in logo only |

Legacy aliases kept for the existing pages: `--color-ground` (cream), `--color-panel` (white), `--color-muted` (warm-700), `--color-ink` (ink), `--color-amber` (gold-700).
Prefer the semantic names in new code.

## Typography

Two families:

- Display: Fraunces, serif.
  Headlines, the logo, and italic emphasis.
- Body: Outfit, sans-serif.
  Everything else.

### Scale

| Token | Value | `.wp-*` class |
| --- | --- | --- |
| `--font-size-display` | `clamp(2.5rem, 6vw, 4.75rem)` | `.wp-display` (light, line-height 1.05) |
| `--font-size-h1` | `clamp(2rem, 4vw, 3.5rem)` | `.wp-h1` |
| `--font-size-h2` | `clamp(1.75rem, 3.5vw, 2.75rem)` | `.wp-h2` |
| `--font-size-h3` | `1.5rem` | `.wp-h3` |
| `--font-size-h4` | `1.125rem` | `.wp-h4` (regular weight) |
| `--font-size-body-lg` | `1.0625rem` | `.wp-body-lg` |
| `--font-size-body` | `0.9375rem` | `.wp-body` (also the `body` default) |
| `--font-size-body-sm` | `0.875rem` | `.wp-body-sm` |
| `--font-size-caption` | `0.75rem` | `.wp-caption` |
| `--font-size-label` | `0.7rem` | `.wp-label`, `.wp-eyebrow`, `.wp-badge` |

Headings `.wp-h1` to `.wp-h4` and `.wp-display` use weight 300 (light), except `.wp-h4` at 400.
Other classes: `.wp-eyebrow` (gold uppercase label, no leading rule), `.wp-label` (ink uppercase label), `.wp-emphasis` (gold italic Fraunces for a highlighted word inside a heading).

### Other typography tokens

- Weights: `--font-weight-light` 300, `-regular` 400, `-medium` 500, `-semibold` 600.
- Line heights: `--line-height-tight` 1.1, `-heading` 1.2, `-body` 1.6.
- Letter spacing: `--letter-spacing-tight` -0.02em, `-body` 0.01em, `-label` 0.1em, `-eyebrow` 0.12em.

## Spacing and layout

Spacing is a 4px base: `--space-0`, `1` (0.25rem), `2` (0.5rem), `3` (0.75rem), `4` (1rem), `5` (1.25rem), `6` (1.5rem), `8` (2rem), `10` (2.5rem), `12` (3rem), `16` (4rem), `20` (5rem).
There is no `--space-7` or `--space-9`.

| Token | Value | Notes |
| --- | --- | --- |
| `--container-max` | `80rem` | used by `.wp-container` |
| `--content-max` | `53.75rem` | reading-width column; no class uses it yet |
| `--container-padding` | `1.5rem` (`1rem` below 48rem) | horizontal gutter |
| `--section-padding` | `4rem` (`3rem` below 48rem) | vertical rhythm for `.wp-section` |
| `--grid-gutter` | `1.5rem` (`1rem` below 48rem) | gap for card grids |
| `--card-min-width` | `18.75rem` | for `repeat(auto-fill, minmax(var(--card-min-width), 1fr))` |
| `--control-height-sm` / `-md` / `-lg` | `2rem` / `2.5rem` / `3rem` | button and input heights |
| `--breakpoint-sm` / `-md` / `-lg` / `-xl` | `40rem` / `48rem` / `64rem` / `80rem` | same values as Tailwind's defaults; the only custom media query is `max-width: 47.99rem` |

Layout helpers: `.wp-container` (centered, max width, gutters), `.wp-section` (vertical padding), `.wp-section-header` (title row, stacks on mobile).

## Shape, elevation, motion

- Radius: `--radius-xs` 0.125rem (chips, segments, badges), `--radius-sm` 0.25rem (buttons, inputs), `--radius-md` 0.5rem (cards, modals, panels), `--radius-full` (avatars, spinner, markers).
- Border: `--border-hairline` is 1px.
  All borders use `--color-border` unless showing state.
- Shadows: `--shadow-soft` (card hover, toasts, dropdowns, markers), `--shadow-floating` (modals), `--shadow-active` (selected segment).
- Focus: `--focus-ring` is a 3px `--color-accent-subtle` ring, paired with an accent border.
- Durations: `--duration-fast` 100ms (button press), `-hover` 150ms, `-tab` 200ms (card hover), `-modal` 250ms, `-image` 400ms.
- Easing: `--ease-standard` and `--ease-enter` (modal entrance).
- Landing choreography: `--duration-reveal` 700ms and `--ease-reveal` (hero text entrance), `--duration-lift` 1500ms and `--ease-lift` (preloader lift and horizon rise), `--ease-accordion` (gallery tile expand).
  These are for the landing page's one-time intro and scroll moments; keep UI feedback on the shorter durations above.
- Keyframes: `waypoint-spin`, `waypoint-pulse`, `waypoint-modal-in`.
- `--route-line` is the color of map route lines and defaults to the accent.

## `.wp-*` classes

All classes live in `src/styles/theme.css`.
Modifiers use BEM style double dashes.
State is driven by ARIA attributes, not extra classes.

### Buttons

- `.wp-button` is the base and must be combined with a variant.
- Variants: `--primary` (gold fill), `--secondary` (white, bordered), `--google` (same look as secondary), `--ghost` (gold text, no chrome), `--utility` (dashed, placeholder-colored).
- Sizes: default 2.5rem, `--sm` 2rem, `--lg` 3rem.
- Behavior: lifts 1px on hover, `:disabled` is 48% opacity with no lift, `:focus-visible` shows the focus ring.
- `.wp-spinner` is a small inline loading ring that inherits `currentColor`.
- `.wp-icon-button` is a 2rem square, borderless icon button.

### Forms

- `.wp-field` stacks a label, control, and helper with a 0.5rem gap.
- `.wp-control` is the input, select, and textarea style.
  Mark invalid with `aria-invalid="true"`.
- `.wp-textarea` adds a 6rem minimum height and vertical resize.
- `.wp-helper` is helper text, `.wp-helper--error` turns it red.
- `.wp-input-wrap` with `.wp-input-action` places an action (such as show password) inside the right edge of a control.

### Selection

- `.wp-segmented` with `.wp-segment` is a pill toggle.
  Selected state is `aria-pressed="true"`.
- `.wp-tabs` with `.wp-tab` is an underlined tab bar.
  Selected state is `aria-selected="true"`.
- `.wp-chip` is a filter or choice chip.
  Selected state is `aria-pressed="true"`.

### Dropdown and search

- `.wp-select` wraps a `.wp-control.wp-select-trigger` button and a `.wp-dropdown.wp-select-menu` listbox of `.wp-dropdown-item.wp-select-option` rows.
  Selected row uses `aria-selected="true"`, and an optional `.wp-meta` shows a hint on the right.
  Use the shared `Dropdown` component in `src/components/Dropdown.tsx` rather than a native `select`.
- `.wp-search` is the pill search bar.
  Each `.wp-search-segment` holds a `.wp-search-trigger` with a `.wp-search-label` over its value.
  End the bar with a `.wp-search-submit` button.
  It stacks vertically below 48rem.

### Cards and content

- `.wp-card` is a bordered card that lifts and gains `--shadow-soft` on hover.
  Use `.wp-card-image` (12.5rem tall, image zooms on hover) and `.wp-card-body` (1.25rem padding) inside.
- `.wp-card-chip` with `--start` or `--end` is a dark translucent pill pinned to the bottom of `.wp-card-image` (rating, duration).
- `.wp-badge` is an uppercase tag.
  Inside `.wp-card` it is pinned to the image's top left.
- `.wp-avatar` is a 1.75rem circle that works as an image or an initials fallback.
- `.wp-meta` is small secondary text for dates and counts.
- `.wp-skeleton` is a pulsing loading placeholder.
  Give it explicit dimensions.
- `.wp-image-fallback` fills its parent when an image fails.
- `.wp-state` is the bordered empty, error, or loading block.
- `.wp-panel` is a plain bordered white container.

### Overlays

- `.wp-modal-overlay` is the fixed scrim (z-index 100) and `.wp-modal` is the dialog (max width 26.25rem) with `.wp-modal-body` (2rem padding).
- `.wp-modal-close` positions a `.wp-icon-button` in the modal's top right corner.
- `.wp-alert` is an inline error banner, and `.wp-alert--info` is the neutral variant.
- `.wp-toast`, `.wp-tooltip`, and `.wp-dropdown` share a bordered, soft-shadow base.
  `.wp-dropdown-item` is a row inside a dropdown.
  `.wp-tooltip` is ink on white.

### Navigation and chrome

- `.wp-navbar` is a sticky 4rem translucent bar with `.wp-navbar-inner` for the flex row.
- `.wp-logo` (Fraunces, semibold) and `.wp-logo-mark` (2rem gold square).
- `.wp-footer` has a top hairline.

### Trip-specific

- `.wp-stop` is an itinerary row with a three column grid: marker, content, actions.
- `.wp-marker` is a numbered gold map pin.
  `.wp-marker--suggested` is the outlined variant for suggestions not yet on the itinerary.
- `.wp-route-line` is a 4rem by 3px connector in `--route-line`.
- `.wp-chat` lays out `.wp-bubble` messages.
  `.wp-bubble--user` is right aligned with the subtle gold fill.
- `.wp-hero-wash` is the cream gradient laid over hero photos.

## Current adoption status

The landing page (`LandingPage`, rendered by `src/app/page.tsx`, with `src/app/landing.css` for layout only) and the shared `SiteHeader` and `SiteFooter` components use `.wp-*` classes and tokens.
The landing page has its own fixed `LandingNav` (`SiteHeader` is still used by `complete-profile`) and a cinematic sequence: a once-per-session typewriter intro, an oversized hero, a scroll-driven route horizon SVG, a sticky dark statement band with count-up stats, and a hover-expand gallery.
The intro is skipped for `prefers-reduced-motion`, repeat visits in the same tab session, and the `/login` and `/register` routes.
Premade trips use real Wikimedia Commons photos from `public/landing/`, listed with their credits in `src/lib/tripPhotos.ts`; keep the credits line on the page when you add or swap a photo.
Login and create account are one tabbed modal (`AuthModal`) over the landing page, served at `/login` and `/register`.
Page-specific layout classes are prefixed `lp-` and `auth-`.
No other page uses `.wp-*` classes yet.
`trips/page.tsx` and `trips/create/page.tsx` use Tailwind stone and red utilities plus hard-coded gold hex values (`#C6923B`, `#B3802F`, `#A27228`, `#FAF8F5`, `#FDF9F2`, `#EAE6DF`).
`trip-planning/page.tsx` and `components/TripMap.tsx` use the legacy utilities (`bg-surface`, `text-muted`, `text-ink`, `text-amber`, `font-display`), which now resolve to the warm palette and Fraunces/Outfit.
Those hard-coded colors do not match the tokens (for example `#C6923B` is lighter than `--color-accent` `#a66f18`), so migrating a page means replacing them, not keeping both.

## Do

- Reach for a `.wp-*` class first, then a themed Tailwind utility, then `var(--token)`.
- Use semantic tokens (`--color-accent`, `--color-text-secondary`) in components, never `--palette-*`.
- Use Fraunces only for headlines, the logo, and `.wp-emphasis`.
  Use Outfit for all UI text, including buttons and inputs.
- Keep headings light (300).
  Weight 600 is for buttons, labels, badges, and the logo.
- Use gold sparingly: primary action, selected state, eyebrow, and the route.
  One primary button per view.
- Pick spacing from the `--space-*` scale and keep to the 4px grid.
- Express state with ARIA attributes (`aria-pressed`, `aria-selected`, `aria-invalid`) so styling and accessibility stay in sync.
- Keep a visible focus state on every interactive element.
  Use `--focus-ring`.
- Use `--color-text-primary` or `--color-text-secondary` for text.
  Contrast has not been formally audited, so check new combinations.
- Use `--color-on-accent` for text on gold.
- Use `next/image` or `.wp-image-fallback` behavior for photos, and keep a skeleton while they load.

## Don't

- Don't hard-code hex values, or use Tailwind `stone-*`, `red-*`, `blue-*`, or `slate-*` utilities for UI color.
  Add or reuse a token instead.
- Don't use `--color-text-placeholder` for text that must be read.
  It is for placeholders and de-emphasized controls only.
- Don't use `--color-accent` as small body text on cream without checking contrast.
  Use it for large text, uppercase labels, and fills.
- Don't introduce a new font, a second accent color, or gradients other than `.wp-hero-wash`.
- Don't use pure black or `#fff` page backgrounds.
  The page is cream and cards are white.
- Don't use `rounded-xl`, `rounded-2xl`, or large radii.
  Max is `--radius-md`, except full circles.
- Don't invent spacing values like `--space-7`, or one-off pixel sizes for controls.
  Use `--control-height-*`.
- Don't add dark mode styles piecemeal.
  The system is light only until tokens for it are added to `theme.css`.
- Don't put the Google brand colors anywhere except the Google sign-in logo.
- Don't use an em dash in UI copy or docs.
  Use a plain hyphen.
- Don't edit `frontend/AGENTS.md` or `frontend/CLAUDE.md`.
  `next dev` regenerates them.
- Don't put component styles in `globals.css`.
  New tokens and `.wp-*` classes go in `src/styles/theme.css`, and this file gets updated in the same change.

## Visual reference

`public/styleguide.html` is an optional rendered reference.
It links to a `tokens.css` that is not in the repo, so it may not render fully.
It is not a source of truth.
