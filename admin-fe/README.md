# Zoetale · Admin

> **Zoetale is shut down (2026-11-29).** The hosted service has been taken offline. This code is archived for reference only; see the root [README](../README.md).

The admin panel of Zoetale: users, closed-beta access and the waitlist, every user's jobs, the
platform's costs, and the audit log. Only admins can sign in, and the panel has its own session,
separate from the studio's.

In production it runs at `https://admin.example.com`; in development on
`http://localhost:3001`. It is the third repository next to:

- `be/`: the API (FastAPI). The panel uses `/api/v1/auth/admin/*` and
  `/api/v1/admin/*`.
- `fe/`: the studio (Next.js, port 3000).

Stack: Next.js (App Router) + strict TypeScript + Tailwind CSS 4 + TanStack Query, pnpm, ESLint +
Prettier, Vitest. The versions and configs match the studio's. UI, token, and language rules are in
[AGENTS.md](AGENTS.md).

## Setup

```bash
cp .env.example .env
pnpm install
pnpm dev            # http://localhost:3001
```

The backend must be running (`be/`, port 8000). Next.js forwards `/api/*` to
`API_PROXY_TARGET`, so the API is on the panel's own origin and the session cookies need no
cross-site rules. The backend accepts this origin through its `ADMIN_PUBLIC_BASE_URL` setting
(default `http://localhost:3001`).

| Variable                   | Default                 | What it is                                 |
| -------------------------- | ----------------------- | ------------------------------------------ |
| `NEXT_PUBLIC_API_BASE_URL` | `/api/v1`               | The API on the panel's origin              |
| `API_PROXY_TARGET`         | `http://localhost:8000` | Where the backend listens                  |
| `NEXT_PUBLIC_APP_URL`      | `http://localhost:3000` | The studio, for the "Open the studio" link |

## Signing in

- **Email and password (M40):** then a 6-digit code from an authenticator app once the admin
  has turned one on (Security page). The panel has no Google sign-in; the studio keeps it.
  The first password is set on the server, which is also the recovery path (there is no e-mail
  service): from `be/`, `uv run python -m scripts.set_admin_password --email …`
  (`--reset-totp` also turns the code off).
- **Authenticator required:** with `ADMIN_REQUIRE_TOTP` (on by default in production) an admin
  without a code sees only the Security page until they turn one on.
- **Development:** when the backend has dev sign-in enabled (`GET /api/v1/auth/config`), the
  sign-in page also offers sign-in by email.
- Only an existing, active user with the `admin` role and a password gets in; every refusal
  reads "Email or password is incorrect." Five failures lock the account for 15 minutes.
- The panel's cookies are `admin_session` and `admin_csrf` (`__Host-` prefixed in production).
  Admin sessions are short (12 hours at most, 60 minutes idle), and signing in here does not
  sign you in to the studio, or the other way round.

## Pages

| Path                        | What it shows                                                           |
| --------------------------- | ----------------------------------------------------------------------- |
| `/sign-in`                  | Email and password, then the code; dev sign-in when enabled             |
| `/`                         | Overview: users, renders, spend today / this month, jobs, engine status |
| `/users`, `/users/[userId]` | Users with search and paging; a user's details, spend, and actions      |
| `/access`                   | Waitlist (approve, dismiss) and the emails with access (add, remove)    |
| `/jobs`                     | Every user's jobs with filters; cancel a queued job                     |
| `/projects/[projectId]`     | A user's project, read-only                                             |
| `/costs`                    | The cost ledger: filters, daily chart, CSV, per video                   |
| `/audit`                    | Every admin action                                                      |
| `/security`                 | Change the password; set up or turn off the authenticator code          |

## Commands

| Command                     | What it does                                  |
| --------------------------- | --------------------------------------------- |
| `pnpm dev`                  | Development server on port 3001               |
| `pnpm build` / `pnpm start` | Production build, served on port 3001         |
| `pnpm lint`                 | ESLint, then `prettier --check .`             |
| `pnpm format`               | Prettier, writing                             |
| `pnpm typecheck`            | `next typegen`, then `tsc --noEmit`           |
| `pnpm test`                 | Vitest (run once)                             |
| `pnpm gen:api`              | API types from a backend running on port 8000 |

Run `pnpm lint`, `pnpm typecheck`, and `pnpm test` before every commit.

### API types without a server

`src/types/api.ts` is generated, never written by hand. Without a running backend: from
`be/`,

```bash
uv run python -c "import json; from app.main import create_app; print(json.dumps(create_app().openapi()))" > /tmp/openapi.json
```

then from this repository, `pnpm exec openapi-typescript /tmp/openapi.json -o src/types/api.ts`.

## Deployment

The production setup (server, deploy scripts, backups) lived in a separate private
repository and is not part of this archive. The `Dockerfile` here builds the release image;
the checks run from `.github/workflows/` at the repository root.
