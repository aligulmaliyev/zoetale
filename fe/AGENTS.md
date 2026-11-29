<!-- BEGIN:nextjs-agent-rules -->

# This is NOT the Next.js you know

This version has breaking changes — APIs, conventions, and file structure may all differ from your training data. Read the relevant guide in `node_modules/next/dist/docs/` (resolved from this file's directory; in monorepos the `next` package may not be visible from the repo root) before writing any code. Heed deprecation notices.

This block is written and re-added by `next dev` — verify at `node_modules/next/dist/server/lib/generate-agent-files.js`. Removing it from a diff only re-creates the uncommitted change; committing it with your work keeps the tree clean.

<!-- END:nextjs-agent-rules -->

## Frontend Rules

### Design Tokens

- Put the semantic design tokens in `src/app/globals.css`. The token layer owns the light and
  dark theme values for page background, bars, panels, surfaces, text (primary, secondary,
  muted, faint), borders (divider, default, strong), primary actions, focus, status colors,
  media surfaces, overlays, radii, shadows, and the density sizes. Each colour token is one
  `light-dark(daylight, dark)` value; the theme is `color-scheme` on `<html>`, set from the
  `theme` cookie (`dark` by default, `light`, or `system`), read on the server so nothing
  flashes. The density is `data-density` on `<html>` from the `density` cookie (`compact` by
  default, or `comfortable`), read the same way.
- The look is Zoetale's (`plans/brand/`): a compact, dark-first studio where media leads, a
  near-black ground with warm off-white text and surfaces in close steps, one brand colour,
  spotlight (`primary`, a warm orange) for the main action of a view, links, and focus, with
  `primary-soft` / `primary-ink` for selected or "new" things, and reel (`info`, a teal) for
  playback, progress, and generating. One gradient only, `--brand-gradient` (rose → spotlight
  → amber): the mark's lit half, the gradient icon tile (`BrandTile`, also on the sign-in
  card), the sign-in card's soft glow behind the sting (M40), and at most one hero accent on
  the landing; never on text, buttons, or other UI. Space Grotesk (`font-display`, 600,
  `tracking-[-0.02em]`) for the product name, page titles, and landing headlines; Inter for
  text (13 px body, 12 px secondary, never below 11 px: `text-sm`, `text-xs`, `text-2xs`), and
  JetBrains Mono with tabular figures (`timecode`) for timecodes, durations, counters, and
  costs. `slate` is the small muted label above a value; no text is upper-cased by CSS. Media
  sits in `MediaFrame`. Icons come from `components/ui/icon.tsx` (decorative; the control
  carries the name).
- Sizes follow the density: controls `h-control` / `min-h-control` (28 px compact, 32 px
  comfortable; `-sm` and `-lg` variants), rows `h-row` (36 / 44 px), on a 4 px grid, radii
  6–10 px (`rounded-control`, `rounded-card`).
- Use the semantic Tailwind utilities exposed by that file (`bg-background`, `bg-bar`,
  `bg-panel`, `bg-surface`, `text-muted`, `text-faint`, `border-divider`, `border-border`,
  `bg-primary`, `bg-accent-surface`, `bg-info-surface`, `bg-success-surface`,
  `bg-danger-surface`, `bg-stale-surface`, and their related foreground/strong tokens). Do not
  introduce one-off zinc, indigo, or status colors, and do not add unnecessary `dark:`
  variants; theme changes belong in `globals.css`.
- Status colours keep one meaning: green approved, amber (`accent`) needs review, red failed,
  violet (`stale`) stale, teal (`info`, reel) generating or queued, neutral draft.
- Use the shared radius and elevation utilities (`rounded-control`, `rounded-card`,
  `rounded-pill`, `shadow-low`, `shadow-mid`, `shadow-high`) and visible focus styles. Preserve
  keyboard access and respect reduced motion.

### Interface Languages

- `src/i18n/messages/en.ts` is the English catalogue and defines the `Messages` shape;
  `src/i18n/messages/az.ts` must contain exactly the same keys. Every new visible string goes
  in both catalogues, including labels, button text, `aria-label`, `title`, `alt`, placeholders,
  empty states, loading text, and generic error messages. Never hard-code those strings in JSX.
- Client components read messages with `useMessages()`, server components with
  `getServerMessages()`, and plain helpers receive `messages: Messages` as their last argument.
  API error details, job errors, and Gemini terms remain in English; only their titles and
  generic messages are translated.
- Intentionally untranslated values must be explicit in the `SAME_IN_BOTH` allowlist in
  `src/i18n/i18n.test.ts`. This includes the product name (`Zoetale`), language-independent
  links, symbols, units, and approved technical labels. Do not expand the allowlist merely to silence a missing translation.
- Azerbaijani suffixes must not be attached directly to variables. Put a variable name in quotes
  and give the suffix to a common word, or use a format such as `Label: 7 / 9`. Keep nouns
  singular after numbers and use `ordinal()` for ordinal forms such as `3-cü səhnə`.
- The selected locale is stored in the one-year `locale` cookie (`LOCALE_COOKIE`), read on the
  server by `getServerLocale()` so the first paint and `<html lang>` use the chosen language.
  The language switcher updates the cookie and provider, then calls `router.refresh()`.
- English is the default locale. Adding a language requires its code and native name in
  `src/i18n/locales.ts`, its catalogue in `src/i18n/messages/`, and matching tests.
