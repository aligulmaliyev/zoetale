<!-- BEGIN:nextjs-agent-rules -->

# This is NOT the Next.js you know

This version has breaking changes — APIs, conventions, and file structure may all differ from your training data. Read the relevant guide in `node_modules/next/dist/docs/` (resolved from this file's directory; in monorepos the `next` package may not be visible from the repo root) before writing any code. Heed deprecation notices.

This block is written and re-added by `next dev` — verify at `node_modules/next/dist/server/lib/generate-agent-files.js`. Removing it from a diff only re-creates the uncommitted change; committing it with your work keeps the tree clean.

<!-- END:nextjs-agent-rules -->

## Admin Panel Rules

The Zoetale admin panel (`admin.example.com`, port 3001 in development) is its own repository
next to `be/` and `fe/`. It follows the studio's frontend rules
(`fe/AGENTS.md`, CLAUDE.md §12) with the differences below. Nothing is imported
across repositories: configs, tokens, and UI primitives are copies.

### What the panel may do

- Admins only. Every page but `/sign-in` needs a live admin session on this origin
  (`GET /auth/admin/me`); `AdminGate` sends anyone else to `/sign-in`. Every `/admin/*` route
  answers 404 to a non-admin: `api-client.ts` treats a 401, or a 404 from an `/admin/*` route,
  as "maybe signed out", and the gate checks the session again before redirecting (a 404 for a
  row that is gone stays an ordinary error).
- M40: admins sign in with an email and a password, then a 6-digit authenticator code once
  turned on (no Google). With ADMIN_REQUIRE_TOTP an admin without a code gets 403
  `totp_required` from every `/admin/*` route and `must_set_up_totp` from `/auth/admin/me`;
  the gate then shows only `/security`. Passwords are never kept in state longer than the
  form needs them, never logged, and never put in a query key.
- The admin session has its own cookies: `admin_session` (HttpOnly) and `admin_csrf`
  (`__Host-` prefixed in production). Every state-changing request sends `X-CSRF-Token` from
  `admin_csrf`, never from the studio's `csrf` cookie.
- Read-only views of users' work: the panel never edits a user's project, scenes, or media. Its
  actions are the admin endpoints only (account status and role, sessions, access grants,
  waitlist, job cancel, per-user limits and a storage recount), each written to the audit log
  by the server.
- Self-protection is the server's rule (409 for disabling oneself or removing one's own admin
  role); the interface also disables those buttons when `is_self` is true.
- API types come only from `src/types/api.ts`, generated from the backend's OpenAPI schema
  (CLAUDE.md §15); never hand-write them. Re-export the schemas you use from
  `src/lib/api-client.ts`.

### Design Tokens

- `src/app/globals.css` holds the studio's semantic tokens (Zoetale, `plans/brand/`): each
  colour one `light-dark(daylight, dark)` value, the theme set by `color-scheme` on `<html>`
  from the `theme` cookie (`dark` by default, `light`, or `system`), read on the server so
  nothing flashes. The panel has no density switch: it always uses the studio's compact sizes.
- Use the semantic utilities (`bg-background`, `bg-bar`, `bg-surface`, `text-muted`,
  `text-faint`, `border-divider`, `border-border`, `bg-primary`, `bg-primary-soft`,
  `text-primary-ink`, `bg-info-surface`, `bg-success-surface`, `bg-danger-surface`, …). No raw
  colours, no one-off zinc or indigo, no `dark:` variants in components.
- One gradient only, `--brand-gradient` (rose → spotlight → amber): the mark's lit half; never
  on text, buttons, charts, or other UI.
- Spotlight (`primary`) marks the one main action of a view, links, the active nav item, and
  focus. Reel (`info`) is for anything moving: queued and running jobs, and the cost chart's
  bars. Status colours keep one meaning: green done or approved, amber needs attention, red
  failed, neutral draft or inactive.
- Space Grotesk (`font-display`, 600, `tracking-[-0.02em]`) for the product name and page
  titles; Inter for text; JetBrains Mono with tabular figures (`timecode`) for amounts,
  counts, IDs, job types, and times in tables. `slate` is the small muted label above a value.
- Tables use `components/ui/table.tsx`: they scroll sideways inside their card, never the page.
  The layout must work at 390 px: the sidebar becomes a top bar with a menu below `lg`.
- Charts are plain SVG (no chart library): one series in reel, a recessive grid with round
  ticks (`chartScale`), a tooltip for the bar under the pointer, and a table view of the same
  numbers.

### Interface Languages

- `src/i18n/messages/en.ts` is the English catalogue and defines the `Messages` shape;
  `src/i18n/messages/az.ts` must contain exactly the same keys. Every visible string goes in
  both catalogues, including `aria-label`, `title`, placeholders, empty states, loading text,
  toasts, and dialog texts. Never hard-code those strings in JSX.
- Client components read messages with `useMessages()`, server components with
  `getServerMessages()`, and plain helpers receive `messages: Messages` as their last argument.
  API data stays as the API gives it: error details, job errors, engine labels, job types,
  model names, and user content are not translated.
- Intentionally untranslated texts are listed in `SAME_IN_BOTH` in `src/i18n/i18n.test.ts`
  (product names, provider names, words that are the same in both languages); the test also
  fails on an allowlist entry that no longer matches anything. Do not widen it to silence a
  missing translation.
- Azerbaijani: never attach a suffix to a variable (write "Girişi sil: {email}", "1–50 / 120");
  keep nouns singular after a number; column headings may be plural ("Layihələr").
- Money stays `$1.20` in both languages (`formatUsd`, up to four decimals for a fraction of a
  cent); dates and days go through `src/i18n/format.ts` in the interface language.
- The locale is the one-year `locale` cookie, read on the server by `getServerLocale()`; the
  switcher updates the cookie and the provider, then calls `router.refresh()`.

### Every action

- Server state only through TanStack Query (`src/hooks/use-admin.ts`); filters and paging live
  in the page address (`?state=failed&user_id=…`), so a view can be linked.
- Every async action shows loading (the button's spinner, disabled while in flight), success (a
  toast), and error (`ErrorAlert`, with the server's message). Destructive or account-changing
  actions ask first with `ConfirmDialog`.
