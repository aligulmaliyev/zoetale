# Zoetale: web UI

> **Zoetale is shut down (2026-11-29).** The hosted service has been taken offline. This code is archived for reference only; see the root [README](../README.md).

The Next.js frontend of Zoetale. The API, the job runner, and the database live in the
`be/` folder; its README covers the whole setup, and `CLAUDE.md` at the
repository root is the full specification.

## Setup

```bash
cp .env.example .env
corepack enable        # picks the pnpm version pinned in package.json
pnpm install
pnpm dev               # http://localhost:3000
```

The browser reaches the API on this app's own origin: Next.js forwards `/api/*` to
`API_PROXY_TARGET` (the backend, `http://localhost:8000` by default), so start the backend
first.

## Checks

Run these before every commit.

```bash
pnpm lint && pnpm typecheck && pnpm test
```

## API types

`src/types/api.ts` is generated from the backend's OpenAPI schema and never edited by hand.
With the backend running on port 8000:

```bash
pnpm gen:api
```

## Deployment

The production setup (server, deploy scripts, backups) lived in a separate private
repository and is not part of this archive. The `Dockerfile` here builds the release image;
the checks run from `.github/workflows/` at the repository root.
