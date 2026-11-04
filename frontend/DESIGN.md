# Waypoint Design System

Waypoint looks like a quiet travel print: warm paper, deep pine ink, thin outlines, flat colour, and a terracotta and sun accent.
Trips feel like posters and tickets, not SaaS dashboards.
This document describes what exists in `src/styles/theme.css` today.
If this file and `theme.css` disagree, `theme.css` wins and this file is the bug.
The approved visual reference is `.lavish/waypoint-poster-redesign.html` at the repo root (Pine skin).

## How it is wired

- `src/styles/theme.css` holds all tokens (`:root` custom properties), a Tailwind `@theme inline` block, keyframes, and the `.wp-*` component classes.
- `src/app/globals.css` imports Tailwind, then `theme.css`, then maps the font tokens to the `next/font` variables and styles `body`.
- `src/app/layout.tsx` loads Bricolage Grotesque, Figtree and Space Mono through `next/font/google` and exposes them as `--font-bricolage`, `--font-figtree` and `--font-space-mono`.
- `globals.css` overrides `--font-family-display`, `--font-family-body` and `--font-family-mono` after the `theme.css` import, so the literal family names in `theme.css` are only a fallback.
  Do not remove that override or the fonts will silently fall back to system-ui.
- The theme is light by default.
  A dark theme lives in `theme.css` under `:root[data-theme='dark']`, which redefines the semantic tokens (not the palette).
  Only the landing page and its auth modal routes set `data-theme="dark"`, from the day/night switch in the hero (`ThemeSwitch`, remembered in `localStorage` as `waypoint-theme`, applied before first paint by a small script in `layout.tsx`); other pages still have hard-coded colors and stay light, and leaving the landing removes the attribute.
  `prefers-color-scheme` is not followed.

## Look and feel

- Flat.
  No gradients (except `.wp-hero-wash` over photos), no glass, no neumorphism, no emoji, no pastel icon tiles.
- Outlined.
  Cards, buttons, chips and panels use a 1.5px ink outline (`--border-line` with `--color-border-strong`).
  Hairline dividers and idle inputs use the soft `--color-border`.
- Round.
  Buttons, chips, tags and segmented controls are pills.
  Cards and panels use `--radius-md` (1rem).
- Calm type.
  Headlines are sentence case, semibold, tightly tracked.
  Small labels are monospace uppercase.
- One loud thing per view.
  Pine is the primary action, terracotta highlights one word or one route, sun marks pins and avatars.
- Scenes, not stock.
  Trip artwork is flat illustration or real place photos, never decorative blobs.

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
| `bg-background`, `bg-ground` | paper `#eeebdd` |
| `bg-surface`, `bg-panel` | paper-light `#f8f5ec` |
| `bg-surface-muted` | paper-deep `#e1ddc8` |
| `border-border` | line `#cdc9b3` |
| `text-muted` | ink-soft `#55645a` |
| `text-ink` | ink `#16291f` |
| `text-amber`, `bg-amber`, `border-amber` | legacy alias for pine-700 `#234a39` |
| `text-highlight`, `bg-highlight`, `border-highlight` | terracotta `#b95a2b` |
| `bg-sun`, `text-sun`, `border-sun` | sun `#d9b653` |
| `font-display` | Bricolage Grotesque |
| `font-body`, `font-sans` | Figtree (`font-sans` is remapped in `globals.css`) |
| `font-mono` | Space Mono |

## Color

### Palette (raw values, do not use directly in components)

| Token | Value |
| --- | --- |
| `--palette-paper` | `#eeebdd` |
| `--palette-paper-light` | `#f8f5ec` |
| `--palette-paper-deep` | `#e1ddc8` |
| `--palette-ink` | `#16291f` |
| `--palette-ink-soft` | `#55645a` |
| `--palette-ink-faint` | `#66736a` |
| `--palette-line` | `#cdc9b3` |
| `--palette-pine-100` | `#d9e0c9` |
| `--palette-pine-700` | `#234a39` |
| `--palette-pine-800` | `#1a3a2d` |
| `--palette-pine-900` | `#12291f` |
| `--palette-terracotta` | `#b95a2b` |
| `--palette-terracotta-100` | `#f0dccb` |
| `--palette-sun` | `#d9b653` |
| `--palette-sun-100` | `#f3e8c0` |
| `--palette-sage` | `#7a9f68` |

### Semantic tokens (use these)

| Token | Value | Use |
| --- | --- | --- |
| `--color-background` | paper | page background |
| `--color-surface` | paper-light | cards, panels, modals, inputs |
| `--color-surface-muted` | paper-deep | segmented track, hover fills, skeletons, assistant chat bubbles |
| `--color-border` | line | soft hairlines, idle inputs |
| `--color-border-strong` | ink | outlines on cards, buttons, chips, panels, modals |
| `--color-text-primary` | ink | headings and body text |
| `--color-text-secondary` | ink-soft | supporting text, helper text, inactive tabs |
| `--color-text-placeholder` | ink-faint | input placeholders, utility buttons |
| `--color-accent` | pine-700 | primary actions, links, eyebrows |
| `--color-accent-hover` | pine-800 | hover on accent |
| `--color-accent-pressed` | pine-900 | active on accent |
| `--color-accent-subtle` | pine-100 | selected dropdown row, soft pine fills |
| `--color-on-accent` | paper-light | text on accent backgrounds |
| `--color-on-accent-muted` | paper-light at 72% | secondary text on accent backgrounds |
| `--color-highlight` / `--color-highlight-subtle` | terracotta / terracotta-100 | one emphasised word, map route, selected tab underline |
| `--color-sun` / `--color-sun-subtle` | sun / sun-100 | map pins, avatars, user chat bubble |
| `--color-success` / `--color-success-subtle` | `#4d7a52` / `#e0ead8` | success text / background |
| `--color-warning` / `--color-warning-subtle` | `#8a6a14` / `#f3e8c0` | warning text / background |
| `--color-error` / `--color-error-subtle` | `#a8432f` / `#f3dcd4` | error text / background |
| `--color-error-hover`, `--color-error-pressed` | `#8f3524`, `#772a1b` | hover and active fill of `.wp-button--danger` |
| `--color-on-error` | paper-light | text on error backgrounds |
| `--color-info` / `--color-info-subtle` | `#3f6b73` / `#dbe7e6` | info text / background |
| `--color-surface-inverse` | pine-900 | the near ridge and the night sky on the landing |
| `--color-border-inverse` | paper-light at 16% | hairlines on inverse bands |
| `--color-accent-on-inverse` | pine-100 | eyebrows and focus rings on inverse bands |
| `--color-scrim-inverse` | pine-900 at 82% | caption panels over photos |
| `--color-sage` | sage | illustration only (far ridge) |
| `--color-focus` | terracotta at 40% | focus ring colour |
| `--color-overlay` | ink at 45% | modal scrim |
| `--color-nav-background` | paper at 94% | translucent navbar |
| `--color-nav-background-inverse` | pine-900 at 92% | the landing navbar during the night scene |
| `--color-photo-wash-start`, `--color-photo-wash-mid` | paper at 50% / 75% | gradient over hero photos (`.wp-hero-wash`) |
| `--color-on-dark`, `--color-on-dark-muted` | paper-light, at 72% | text over a dark landing sky or photo overlay, in either theme |
| `--color-on-light`, `--color-on-light-muted` | ink, ink-soft | text over a light landing sky, in either theme |
| `--color-on-sun` | ink | text on sun fills (markers, avatars), in either theme |
| `--color-night-ground` | ink | the landing footer before Landscape sets `--lp-ground` |
| `--color-google-blue`, `-green`, `-yellow`, `-red` | brand colors | the Google sign-in logo only |

The dark theme also adds palette shades `--palette-pine-200`, `-pine-600`, `-terracotta-300`, `-terracotta-900` and `-sun-900`.

Legacy aliases kept for the existing pages: `--color-ground` (paper), `--color-panel` (paper-light), `--color-muted` (ink-soft), `--color-ink` (ink), `--color-amber` (pine-700).
Prefer the semantic names in new code.

### Illustration palette

Trip scenes use four swatches taken from the tokens: pine, terracotta, sun and sage, on paper with ink outlines.
Each scene picks one swatch for the sky, one for the sun, and two for the land.
Never use a swatch outside this set for artwork.

## Typography

Three families:

- Display: Bricolage Grotesque.
  Headlines, the logo, big numbers, and map pin numbers.
- Body: Figtree.
  Everything else, including buttons and inputs.
- Mono: Space Mono.
  Eyebrows, labels, tags, times, and small metadata.

### Scale

| Token | Value | `.wp-*` class |
| --- | --- | --- |
| `--font-size-display` | `clamp(2.75rem, 6vw, 5.25rem)` | `.wp-display` (semibold, line-height 0.98) |
| `--font-size-h1` | `clamp(2.25rem, 4.4vw, 3.5rem)` | `.wp-h1` |
| `--font-size-h2` | `clamp(2rem, 3.8vw, 3.25rem)` | `.wp-h2` |
| `--font-size-h3` | `1.5rem` | `.wp-h3` |
| `--font-size-h4` | `1.125rem` | `.wp-h4` |
| `--font-size-body-lg` | `1.125rem` | `.wp-body-lg` |
| `--font-size-body` | `1rem` | `.wp-body` (also the `body` default) |
| `--font-size-body-sm` | `0.875rem` | `.wp-body-sm` |
| `--font-size-caption` | `0.75rem` | `.wp-caption` |
| `--font-size-label` | `0.6875rem` | `.wp-label`, `.wp-eyebrow`, `.wp-badge`, `.wp-tag` |

Headings `.wp-h1` to `.wp-h4` and `.wp-display` use weight 600 with `--letter-spacing-tight` (-0.035em).
Other classes: `.wp-eyebrow` (pine mono uppercase label), `.wp-label` (ink mono uppercase label), `.wp-emphasis` (terracotta colour for one highlighted word inside a heading, no italics because the display face has none).

### Other typography tokens

- Weights: `--font-weight-light` 300, `-regular` 400, `-medium` 500, `-semibold` 600, `-bold` 700.
- Line heights: `--line-height-tight` 1, `-heading` 1.15, `-body` 1.55.
- Letter spacing: `--letter-spacing-tight` -0.035em, `-body` 0, `-label` 0.1em, `-eyebrow` 0.12em.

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
| `--control-height-sm` / `-md` / `-lg` | `2.25rem` / `2.75rem` / `3.25rem` | button and input heights |
| `--breakpoint-sm` / `-md` / `-lg` / `-xl` | `40rem` / `48rem` / `64rem` / `80rem` | same values as Tailwind's defaults; the only custom media query is `max-width: 47.99rem` |

Layout helpers: `.wp-container` (centered, max width, gutters), `.wp-container--narrow` (same gutters, capped at `--content-max` for forms and reading pages), `.wp-section` (vertical padding), `.wp-section-header` (title row, stacks on mobile).
Tailwind padding, margin and sizing utilities lose to a `.wp-*` rule that sets the same property, because `theme.css` is not in a cascade layer.
Use an inline style when you need to override one.

## Shape, elevation, motion

- Radius: `--radius-xs` 0.375rem, `--radius-sm` 0.625rem (inputs, dropdowns), `--radius-md` 1rem (cards, modals, panels), `--radius-lg` 1.25rem (large feature blocks), `--radius-full` (buttons, chips, tags, avatars, markers).
- Border: `--border-hairline` is 1px for dividers.
  `--border-line` is 1.5px for outlines.
  Outlines use `--color-border-strong`, dividers and idle inputs use `--color-border`.
- Shadows: elevation comes from outlines, not blur.
  `--shadow-soft` is a faint shadow used only on toasts and dropdowns, `--shadow-floating` is for modals, and `--shadow-active` is `none`.
- Focus: `--focus-ring` is a 3px `--color-focus` ring, paired with an ink border.
- Durations: `--duration-fast` 100ms (button press), `-hover` 150ms, `-tab` 200ms (card hover), `-modal` 250ms, `-image` 400ms.
- Easing: `--ease-standard` and `--ease-enter` (modal entrance).
- Landing motion: `--duration-reveal` 700ms, `--duration-lift` 1500ms, `--ease-lift`, `--ease-reveal`, `--ease-accordion`.
- Keyframes: `waypoint-spin`, `waypoint-pulse`, `waypoint-modal-in`.
- `--route-line` is the colour of map route lines and defaults to terracotta.

## `.wp-*` classes

All classes live in `src/styles/theme.css`.
Modifiers use BEM style double dashes.
State is driven by ARIA attributes, not extra classes.

### Buttons

- `.wp-button` is the base and must be combined with a variant.
- Variants: `--primary` (pine fill, ink outline), `--secondary` (transparent, ink outline), `--google` (same look as secondary), `--ghost` (pine underlined text, no chrome), `--danger` (error fill, ink outline, for destructive actions), `--utility` (dashed, placeholder-colored).
- Sizes: default 2.75rem, `--sm` 2.25rem, `--lg` 3.25rem.
- Behavior: lifts 1px on hover, `:disabled` is 48% opacity with no lift, `:focus-visible` shows the focus ring.
- `.wp-spinner` is a small inline loading ring that inherits `currentColor`.
- `aria-busy="true"` on a button hides its `.wp-button-label` and centers a `.wp-spinner` over it, so the width does not change.
  `aria-disabled="true"` looks like `:disabled`.
- `.wp-icon-button` is a 2.25rem square, borderless icon button.

### Forms

- `.wp-field` stacks a label, control, and helper with a 0.5rem gap.
- `.wp-control` is the input, select, and textarea style.
  It has a soft outline that turns ink on hover and focus.
  Mark invalid with `aria-invalid="true"`.
- `.wp-textarea` adds a 6rem minimum height and vertical resize.
- `.wp-helper` is helper text, `.wp-helper--error` turns it red.
- `.wp-input-wrap` with `.wp-input-action` places an action (such as show password) inside the right edge of a control.

### Selection

- `.wp-segmented` with `.wp-segment` is an outlined pill toggle.
  Selected state is `aria-pressed="true"` and fills the segment with ink.
- `.wp-tabs` with `.wp-tab` is an underlined tab bar.
  Selected state is `aria-selected="true"` and underlines in terracotta.
- `.wp-chip` is a filter or choice pill.
  Selected state is `aria-pressed="true"` and fills with ink.
- `.wp-option` is a larger outlined choice tile (a button) for picking one or several of a few options, such as trip type or travel style.
  Selected state is `aria-pressed="true"` and fills with `--color-accent-subtle`.
  Modifiers: `--exclude` (selected state uses the error colors), `--inline` (single row, icon beside label), `--center` (centered content).
  `:disabled` is 40% opacity on the muted fill.

### Dropdown and search

- `.wp-select` wraps a `.wp-control.wp-select-trigger` button and a `.wp-dropdown.wp-select-menu` listbox of `.wp-dropdown-item.wp-select-option` rows.
  Selected row uses `aria-selected="true"`, and an optional `.wp-meta` shows a hint on the right.
  Use the shared `Dropdown` component in `src/components/Dropdown.tsx` rather than a native `select`.
- `.wp-search` is the outlined pill search bar.
  Each `.wp-search-segment` holds a `.wp-search-trigger` with a `.wp-search-label` over its value.
  End the bar with a `.wp-search-submit` button.
  It stacks vertically below 48rem.

### Cards and content

- `.wp-card` is an ink-outlined card that lifts 3px on hover.
  Use `.wp-card-image` (12.5rem tall, image zooms on hover) and `.wp-card-body` (1.25rem padding) inside.
- `.wp-card--flat` turns off the hover lift and image zoom, for cards that are not links.
  `.wp-card--padded` pads the card itself when it has no `.wp-card-body`.
- `.wp-card-grid` is the responsive card grid (`--card-min-width` columns, `--grid-gutter` gap).
- `.wp-card-badges` pins a row of `.wp-badge` to the top left of `.wp-card-image`, `.wp-card-action` pins an icon button to the top right, and `.wp-card-credit` truncates a photo credit chip.
- `.wp-card-chip` with `--start` or `--end` is a dark translucent pill pinned to the bottom of `.wp-card-image` (rating, duration).
- `.wp-badge` is a mono uppercase pill.
  Inside `.wp-card` it is pinned to the image's top left.
- `.wp-tag` is the same pill for use anywhere, and `.wp-tag--solid` inverts it to ink.
- `.wp-avatar` is a 1.75rem sun-yellow circle that works as an image or an initials fallback.
- `.wp-meta` is small secondary text for dates and counts.
- `.wp-skeleton` is a pulsing loading placeholder.
  Give it explicit dimensions.
- `.wp-image-fallback` fills its parent when an image fails.
- `.wp-state` is the bordered empty, error, or loading block.
- `.wp-panel` is a plain ink-outlined container.
- `.wp-card--panel` makes a card a form or section container: it does not clip overflow (so dropdowns can extend past the edge) and pads `--space-6`, or `--space-8` from 40rem up.

### React components (`src/components/ui`)

Thin wrappers over the classes above, imported from `@/components/ui`.
Use them in new code instead of hand-rolling buttons, inputs, cards, and modals.

- `Button`: `variant` (`primary`, `secondary`, `ghost`, `danger`), `size` (`sm`, `md`, `lg`), `loading`, `disabled`, and `href` to render a Next `Link`.
  A disabled or loading link gets `aria-disabled`, `tabIndex={-1}`, and does not navigate.
- `Input` and `Textarea`: `label`, `error`, `hint`, forwarded ref, an auto id, and `aria-invalid` and `aria-describedby` wired for you.
  `adornment` places a control inside the right edge (see `PasswordInput`).
- `Card`: `as`, `interactive`, `padded`, `href`, with `Card.Image` and `Card.Body`.
  Flat unless `interactive` or `href`.
- `Toast`: `message`, `onClose`, `duration`.
  A `.wp-toast` pinned bottom right (full width on phones) with `role="status"`, shown while `message` is set.
  With `onClose` it calls it after `duration` (6 seconds by default), and you clear `message` there.
  One at a time.
  The trip pages use it for "This trip was just updated by someone else. Showing the latest version."
- `Modal`: `open`, `onClose`, `title`, `description`, `footer`, `busy`, `size`, `closeOnBackdrop`, `initialFocusRef`.
  It portals to the body, traps focus, returns focus to the opener, locks body scroll, and closes on Escape or backdrop unless `busy`.
  Omit `title` and pass `ariaLabel` for a bare header (the auth tabs).
  Use `initialFocusRef` instead of `autoFocus` inside a modal.

### Overlays

- `.wp-modal-overlay` is the fixed scrim (z-index 100) and `.wp-modal` is the outlined dialog (max width 26.25rem) with `.wp-modal-body` (2rem padding).
- `.wp-modal--wide` raises the width to 36rem.
  `.wp-modal-header` holds a `.wp-modal-title` and an optional `.wp-modal-description`.
  `.wp-modal-footer` is a right aligned action row.
  The row wraps when the buttons do not fit, and each `.wp-button` in it keeps its label on one line (`white-space: nowrap`), so at narrow widths a whole button moves to the next line instead of its text breaking.
- `.wp-modal-close` positions a `.wp-icon-button` in the modal's top right corner.
- `.wp-alert` is an inline error banner, and `.wp-alert--info` is the neutral variant, and `.wp-alert--success` is the green confirmation variant.
- `.wp-toast`, `.wp-tooltip`, and `.wp-dropdown` share an outlined, soft-shadow base.
  `.wp-dropdown-item` is a row inside a dropdown.
  `.wp-tooltip` is paper on ink.

### Navigation and chrome

- `.wp-navbar` is a sticky translucent bar, `--nav-height` tall (5rem, 4rem below 48rem), with `.wp-navbar-inner` for the flex row, a larger logo, display-face links that draw the dotted route under them on hover and on the current page, and a full-size Sign up button.
  Pages put their own toolbars and full-height layouts under it with `--nav-height` (`sticky top-(--nav-height)`, `h-[calc(100dvh-var(--nav-height))]`).
  `.wp-navbar--landing` (the landing and its auth modal routes) only adds the night behavior: it turns pine with `--color-nav-background-inverse` during the landing's night scene.
  `SiteHeader` renders it once from the root layout (`src/app/layout.tsx`), so pages must not draw their own logo or user menu.
  `.wp-nav-links` holds `.wp-nav-link` items, and the current page gets `aria-current="page"` (ink text with a terracotta underline).
  Below 48rem the links and user menu move into `.wp-nav-menu`, a dropdown opened by a `.wp-nav-menu-button` (`aria-expanded`, Escape closes and returns focus, it also closes on route change and on an outside click).
  `.wp-nav-actions` is the right hand group.
  Signed in, the bar shows My Trips and Create Trip (the calendar is per trip, reached from the trip planner) and an account chip (`AccountMenu`, `.wp-account-*`): the profile photo or the username's initial on a sun avatar with the username, opening a menu with who is signed in and how, the profile page's three tabs (Account & username, Trip preferences, Password & security; these replace the old Settings link), and Log out. It is marked current on the profile page, and the mobile menu shows the same identity inline. Signed out it shows Log in and Sign up.
  Neither appears until auth has loaded.
- `.wp-logo` (Bricolage, semibold) and `.wp-logo-mark` (2rem pine circle).
- `.wp-footer` has a top hairline.

### Trip-specific

- `.wp-stop` is an itinerary row with a three column grid: marker, content, actions.
- `.wp-marker` is a numbered sun-yellow map pin with an ink outline.
  `.wp-marker--suggested` is the dashed variant for suggestions not yet on the itinerary.
- `.wp-route-line` is a 4rem dotted terracotta connector in `--route-line`.
- `.wp-chat` lays out `.wp-bubble` messages.
  `.wp-bubble--user` is right aligned with the sun-subtle fill.
- `.wp-hero-wash` is the paper gradient laid over hero photos.

## Current adoption status

The landing page (`LandingPage`, rendered by `src/app/page.tsx`, with `src/app/landing.css` for layout only) and the shared `SiteHeader` and `SiteFooter` components use `.wp-*` classes and tokens.
The landing is a scroll sequence built by `LandingStage`.
A short intro types the wordmark on a pine overlay, then the hero appears: a misty full-bleed photo under `.wp-hero-wash`, a left-aligned display headline with one `.wp-emphasis` word, the subline on the right, the `.wp-search` bar built from the shared `Dropdown`, and a pine `.wp-button--primary` Find button.
`Landscape` draws three ridgelines at the foot of the hero (sage, pine, and the inverse pine) with a dotted `--route-line` route and four numbered `.wp-marker` stops.
The ridges then stay pinned to the bottom of the viewport for the whole page, over the scenes, so content rises out from behind them, and they change shape scene by scene (`landGeometry.ts`): rolling hills under the trips, a low coast under the planner, golden hills under group trips, and the hero's peaks again, taller, at night.
The sky behind the page shifts with them (paper, then sun-subtle, highlight-subtle at dusk, and pine-900 at night), with a flat sun disc sliding along the horizon and a moon and stars at night.
Every color comes from a token, read at runtime and mixed in JS; there are still no CSS gradients.
Each ridge, and the route on the near one, keeps its own share of the visible strip, so the route and its stops stay on screen in every scene; at night the land also lifts clear of the footer.
Not every scene is driven by the page scroll.
`TripShelf` is a row of postcards the reader moves through sideways (swipe, mouse drag, or the arrow buttons beside the style chips), with a dotted route under it whose pin tracks the position; the hero search and the chips filter it.
Each of the ten premade cards is a real public trip, seeded into Firestore by `scripts/seed_premade_trips.py`, and links to `/trip-planning?id=premade-<slug>`, which opens it read-only for a signed out visitor.
The card's day count, stop count and route motif come from `GET /trips/featured` (a single stored summary document), and only its title, blurb, region, style and photo are the landing's own content (`premadeTrips.ts`, `tripPhotos.ts`).
The route motif is the trip's real path, projected and fitted into the 300 by 200 box (`routeMotif`).
Cards show no ratings, review counts or prices, because a seeded trip has none to show.
While the trips load the row shows four `.wp-skeleton` postcards of the same size, and if they cannot load it shows a calm message with a retry rather than invented cards.
Travelers' public listed trips join the row after the premade ones (up to twelve, newest first) as postcards marked "Community trip", with a route motif drawn from their trip id because they have no stored path.
`PlannerTour` is a mock of the trip planner on a real Lisbon day that plays itself when it comes into view (stops and route on a map drawn from real coordinates, a stop's details, a suggested swap, an assistant answer added to the plan) and pauses off screen; the reader can jump to a step, pause it, open any stop from the list or the map, and press Swap or Add to plan themselves.
`CrewScene` (invite, vote and album cards that rise in, via `useScrollProgress`) and `ClosingCta` follow, ending on the night ridges with the footer continuing the night ground.
A day/night switch sits in the hero's top right (where a subline used to be). Night turns the landing dark and runs its day backwards: the moon travels the ridges and the page ends at dawn with the sun up, so the two bodies trade places (`FRAMES` and `DARK_FRAMES` in `landGeometry.ts`, which use palette swatches since the land is an illustration). Flipping it grows the new theme out of the switch in a circle (View Transitions), or cross-fades where those are not supported.
The travelling body follows one arc for the whole page, keyed to scroll progress (`skyArc`): it rises out of the ridges on the left as the hero scrolls away, crosses the top of the sky mid-page, and sets into the ridges on the right at dusk, warming toward terracotta as it gets low; then the closing body rises out of the mountains (`finaleRise`). Both glide toward their place rather than jumping. Once the closing content comes on screen, the land gives way to it: the hills drop to let it through and the final peaks rise behind it, sized at runtime so the tallest peak stays clear on any window height. Landscape reports the sky's brightness as `data-lp-sky` on `<html>` (the closing text and, in the light theme, the navbar follow it) and the near ridge's color as `--lp-ground` (the footer).
While the planner tour plays, a demo cursor glides to what each step looks at and clicks, with a ripple; it hides while the reader's own pointer is over the planner.
With reduced motion nothing follows the scroll and nothing plays on its own: the ridges rest at the foot of the hero, the planner rests on the full day and steps only when asked, and the crew and closing scenes get flat sun-subtle and pine bands.
On the night scene text uses `--color-on-accent` and `--color-on-accent-muted`, and a `.wp-emphasis` word is terracotta, which is 3.35:1 on pine-900 and only acceptable for large display text.
Landing copy stays short and concrete: show the product rather than describe it, and avoid stat bands and numbered "how it works" steps.
The landing uses the sticky `SiteHeader`, not a transparent overlay nav.
The landing shows its section links (Browse trips, The planner, Group trips) in the shared `SiteHeader` to signed out visitors; below 48rem they are hidden.
Login and create account are one tabbed modal (`AuthModal`, built on `Modal`) over the landing page, served at `/login` and `/register`.
Page-specific layout classes are prefixed `lp-` and `auth-`.
Trip card artwork is a real place photo from Wikimedia Commons (`tripPhotos.ts`, files in `public/landing/`), never an illustration or a tinted block; a card with no photo falls back to `.wp-image-fallback`.
CC BY and BY-SA photos show their photographer and license on the card in a `.wp-card-credit` chip (`needsCredit`); CC0 and public domain photos show none.
`SiteHeader` is the app-wide nav, mounted in the root layout, on every page.
`/weather` and `/calendar` keep their page controls in a toolbar under it, and `/trip-planning` fits its full-height layout and `PlanningHeader` under it.
`trips/page.tsx` is on `.wp-*` classes and the `Button`, `Card` and `Modal` components, with its delete confirmation on `Modal`.
`trips/create/page.tsx`, `profile/page.tsx` and the components they use (`MustVisitPicker`, `LocationPicker`, `EditableTripTitle`, `OffPathDistanceField`, `TripCreationProgress`, `DeleteAccountSection`) now take every color from tokens (`bg-(color:--color-surface)` and similar), use `.wp-container`, and have no stone, red or hex colors left.
Their buttons, inputs and cards are still hand written Tailwind in the token colors, not yet the `Button`, `Input` and `Card` components, so moving them onto those is the next step.
Still on the old gold, cream and stone utilities: `calendar/page.tsx`, `weather/page.tsx`, `trip-planning/page.tsx` and the components `TripMap`, `planning/*` and `itinerary/*`.
The hard-coded colors do not match the tokens, so migrating a page means replacing them, not keeping both.
Migration order for the redesign: trips list, create trip, trip planning and itinerary, profile and settings.
The first, second and last are done as above.

## Do

- Reach for a `.wp-*` class first, then a themed Tailwind utility, then `var(--token)`.
- Use semantic tokens (`--color-accent`, `--color-text-secondary`) in components, never `--palette-*`.
- Use Bricolage only for headlines, the logo, big numbers and pin numbers.
  Use Figtree for all UI text, including buttons and inputs.
  Use Space Mono only for short uppercase labels, tags and times.
- Keep headings semibold (600) and sentence case.
- Use pine for the primary action and terracotta for one highlight.
  One primary button per view.
- Outline interactive and container elements with `--border-line` and `--color-border-strong`.
- Pick spacing from the `--space-*` scale and keep to the 4px grid.
- Express state with ARIA attributes (`aria-pressed`, `aria-selected`, `aria-invalid`) so styling and accessibility stay in sync.
- Keep a visible focus state on every interactive element.
  Use `--focus-ring`.
- Use `--color-text-primary` or `--color-text-secondary` for text.
  Contrast has not been formally audited, so check new combinations.
- Use `--color-on-accent` for text on pine.
- Use `next/image` or `.wp-image-fallback` behavior for photos, and keep a skeleton while they load.

## Don't

- Don't hard-code hex values, or use Tailwind `stone-*`, `red-*`, `blue-*`, or `slate-*` utilities for UI color.
  Add or reuse a token instead.
- Don't use `--color-text-placeholder` for text that must be read.
  It is for placeholders and de-emphasized controls only.
- Don't use terracotta or sun as small body text on paper.
  Use them for large text, fills, pins and the route.
- Don't introduce a new font, a third accent colour, or gradients other than `.wp-hero-wash`.
- Don't add offset "hard" shadows, rotated stickers, or heavy uppercase display type.
  The look is calm, not loud.
- Don't use pure black or `#fff` page backgrounds.
  The page is paper and cards are paper-light.
- Don't use italics in display text.
  Bricolage has no italic.
- Don't invent spacing values like `--space-7`, or one-off pixel sizes for controls.
  Use `--control-height-*`.
- Don't add dark mode styles piecemeal.
  Dark values belong in the `:root[data-theme='dark']` token block in `theme.css`; a component that looks wrong in the dark theme should be fixed by using the right semantic token, not by a one-off `[data-theme='dark']` rule.
- Don't put the Google brand colors anywhere except the Google sign-in logo.
- Don't use an em dash in UI copy or docs.
  Use a plain hyphen.
- Don't edit `frontend/AGENTS.md` or `frontend/CLAUDE.md`.
  `next dev` regenerates them.
- Don't put component styles in `globals.css`.
  New tokens and `.wp-*` classes go in `src/styles/theme.css`, and this file gets updated in the same change.

## Visual reference

`public/styleguide.html` is an optional rendered reference from the previous design.
It links to a `tokens.css` that is not in the repo, so it may not render fully.
It is out of date and is not a source of truth.
