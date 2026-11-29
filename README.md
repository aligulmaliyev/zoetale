# Zoetale

> **Status: Archived — no longer maintained.** Zoetale ran as a hosted product in 2026 and has
> been shut down. The code is published as-is for reference and as a portfolio piece. No issues
> or pull requests are being accepted.

Zoetale turned a topic into a narrated, animated short video through a five-stage pipeline
with a **human approval gate after every stage**: nothing moved on until the user approved it.

```
topic → script → storyboard → voiceover → animation → render
          ✓           ✓            ✓           ✓          ✓   (approve, edit, or regenerate each step)
```

| # | Stage      | Produces (per scene)            | Engine                                              |
|---|------------|---------------------------------|-----------------------------------------------------|
| 1 | Script     | narration + image prompt        | Gemini (structured JSON output)                     |
| 2 | Storyboard | one image                       | Gemini image model                                  |
| 3 | Voiceover  | audio + subtitles               | Gemini TTS or ElevenLabs                            |
| 4 | Animation  | one video clip                  | Wan 2.2 image-to-video / InfiniteTalk lip-sync on RunPod, or a free camera move |
| 5 | Render     | the final MP4                   | FFmpeg                                              |

Besides standalone narration projects it supported **series**: a show with shared standards
(style, voices, world), a cast of characters designed once (main design + turnaround views +
a voice) and reused across episodes with dialogue, music, compilations, and exports. Around
that sat accounts (Google sign-in), plans and credits, and a separate admin panel.

[`CLAUDE.md`](CLAUDE.md) is the full architecture spec the project was built from: domain
model, state machine, invalidation rules, API contract, and every pipeline stage in detail.

## Screenshots

| Projects | Storyboard |
|---|---|
| ![Projects](docs/screenshots/projects.png) | ![Storyboard](docs/screenshots/storyboard.png) |
| **Animation** | **Render** |
| ![Animation](docs/screenshots/animation.png) | ![Render](docs/screenshots/render.png) |

Taken on a local stack with the free placeholder providers (gradient images, silent speech,
slow-zoom clips), which is what the Quickstart below gives you.

## Repository layout

| Folder      | What                                                                 |
|-------------|----------------------------------------------------------------------|
| `be/`       | Backend: Python 3.12, FastAPI, SQLAlchemy 2 (async), Alembic, the job runner, providers, FFmpeg media code, the RunPod worker image (`be/runpod-worker/`) |
| `fe/`       | Studio and public site: Next.js (App Router), TypeScript, Tailwind CSS, TanStack Query; English and Azerbaijani |
| `admin-fe/` | Admin panel: Next.js, on its own origin with its own sessions        |

These were three repositories during development; this archive holds them as folders of one
repository, without their history. The production setup (server, deploy, backups) lived in a
separate private repository and is not included.

## Tech stack

- **Backend:** Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2.0 (async) + asyncpg, Alembic,
  PostgreSQL 17, `uv`, ruff, mypy `--strict`, pytest (against a real Postgres).
- **Frontend / admin:** Next.js (App Router), TypeScript (strict), Tailwind CSS, TanStack
  Query, Vitest + Testing Library, ESLint, Prettier, pnpm.
- **AI:** Google Gemini via the `google-genai` SDK (Interactions API) for text, images, speech,
  Voice Design, and music; ElevenLabs over plain `httpx`; Wan 2.2 and InfiniteTalk in our own
  ComfyUI worker image on RunPod Serverless, with inputs and outputs passed through Cloudflare
  R2 (presigned with our own SigV4 code, no boto3).
- **Media:** FFmpeg and ffprobe as subprocesses (argument lists, never shell strings), two-pass
  `loudnorm`, ducked ambience and music beds.
- **Billing:** a `BillingProvider` interface with a fake provider for development and Paddle.

## Architecture

```mermaid
flowchart LR
    subgraph Browser
        Studio["Studio + landing<br/>(fe, Next.js)"]
        Admin["Admin panel<br/>(admin-fe, Next.js)"]
    end

    subgraph API["Backend (be, FastAPI)"]
        Routes["Routes<br/>(no business logic)"]
        Services["Services<br/>state machine, invalidations,<br/>ownership, spending, credits"]
        Runner["Job runner<br/>claims with SKIP LOCKED"]
        Providers["Providers<br/>(Protocols + factory)"]
        Media["FFmpeg media<br/>(render, mixing, captions)"]
    end

    DB[("PostgreSQL<br/>data + jobs table<br/>+ cost ledger")]
    Files[("Versioned media<br/>local storage / R2")]

    Gemini["Gemini<br/>text, image, TTS, music"]
    Eleven["ElevenLabs<br/>TTS, sound effects"]
    RunPod["RunPod Serverless<br/>Wan 2.2, InfiniteTalk"]
    R2[("Cloudflare R2<br/>worker inputs/outputs")]
    Placeholder["Placeholder providers<br/>(offline, free)"]

    Studio -- "/api (same origin)" --> Routes
    Admin -- "/api (admin origin)" --> Routes
    Routes --> Services
    Services -- "queue job (202)" --> DB
    Runner -- "claim / save" --> DB
    Runner --> Providers
    Runner --> Media
    Media --> Files
    Providers --> Gemini
    Providers --> Eleven
    Providers --> RunPod
    RunPod <--> R2
    Providers --> Placeholder
    Routes -- "stream (Range)" --> Files
```

HTTP requests never wait for AI or rendering: they validate, create the new asset version as
`generating`, and queue a job in one transaction, then return `202` with the job. The runner
does the slow work and the UI polls the job.

## Key engineering points

- **Database job queue.** Jobs are rows in Postgres, claimed with `SELECT … FOR UPDATE SKIP
  LOCKED`, so they survive restarts and no two workers take the same job. Claiming is fair
  across users (fewest running jobs first, per-user limits); crashed jobs are recovered on
  start; retries live in exactly one place per failure type (providers retry transient
  errors, the runner retries only crashes and unexpected errors, with backoff via
  `run_after`). Handlers never hold a row lock during a provider or FFmpeg call.
- **Paid work is started once.** Every paid video segment is recorded as an operation row and
  committed *before* the provider call, and updated after it. A restart resumes polling and
  never starts a second generation for the same clip version and segment; an operation found
  half-started is failed with an "it may have been charged" message instead of retried.
  Operations that are given up are cancelled on RunPod with their GPU time recorded. Nothing
  paid starts without an `expected_cost_usd` the user has seen (`409 cost_changed` otherwise).
- **Cost ledger and budgets.** Every priced provider call writes a ledger row from the usage
  the provider reported (tokens, characters, GPU seconds). Queued jobs reserve their estimate
  under a per-series advisory lock, so parallel requests are checked one after another
  against a series spending limit; later, credits are held from estimates and settled from
  recorded costs.
- **Human in the loop, enforced by a state machine.** All status changes go through one
  module; invalid transitions are `409`. Editing an upstream input invalidates exactly the
  downstream assets it affects (image → clip → render, voice → audio, character design →
  scene images…), moves the project back to the earliest incomplete stage, and reports what
  changed and why. Nothing is overwritten: every regeneration is a new version.
- **Envelope-encrypted user API keys.** When users brought their own Gemini key it was sealed
  with AES-256-GCM under a random per-secret data key, wrapped by a master key from the
  environment (rotatable), bound to the row and owner as associated data. Keys were never
  returned, logged, or stored in plaintext; a redaction layer masks them everywhere, and a test
  scans every API response, log line, and database row for them.
- **Per-user isolation.** Every root row has an `owner_id`; every load goes through the owner,
  so another user's work answers `404`, never `403`. An isolation suite calls every endpoint
  as a second user and fails when a new route is not classified.
- **Placeholder providers.** Text, image, speech, video, music, and sound all have free,
  deterministic, offline implementations (templates and FFmpeg drawings), chosen by
  environment variables in one factory. Development, the test suite, and the Quickstart need
  no API keys and cost nothing.

## Quickstart (offline, no API keys)

Requirements: Docker, [uv](https://docs.astral.sh/uv/), Node.js 22+ with pnpm (`corepack
enable` installs the pinned version, or `npm install -g pnpm`), and FFmpeg
(`brew install ffmpeg`, or your package manager).

```bash
git clone https://github.com/aligulmaliyev/zoetale.git
cd zoetale/be

# 1. Settings: the defaults use the placeholder providers. Turn on development sign-in and
#    name the email that becomes the first admin (admins are never charged credits).
cp .env.example .env
sed -i.bak -e 's/^DEV_LOGIN_ENABLED=.*/DEV_LOGIN_ENABLED=true/' \
           -e 's/^INITIAL_ADMIN_EMAIL=.*/INITIAL_ADMIN_EMAIL=dev@example.com/' .env

# 2. PostgreSQL 17 in Docker (port 5432; set POSTGRES_PORT and the port in .env's
#    DATABASE_URL / TEST_DATABASE_URL if it is taken)
docker compose up -d db

# 3. Backend: dependencies, tables, then the API with its job runner on :8000
uv sync
uv run alembic upgrade head
uv run uvicorn app.main:app --port 8000
```

In a second terminal, the studio on <http://localhost:3000>:

```bash
cd zoetale/fe
cp .env.example .env
pnpm install
pnpm dev
```

Open <http://localhost:3000>, choose **Sign in**, and use the **Development** sign-in with
`dev@example.com`. Then **New project** → write a topic → go through Script, Storyboard,
Voiceover, Animation (choose clips, all free with the placeholders), and Render.

Optionally, the admin panel on <http://localhost:3001> (development sign-in with the same
admin email):

```bash
cd zoetale/admin-fe
cp .env.example .env
pnpm install
pnpm dev
```

Real providers are switched on per kind in `be/.env` (`TEXT_PROVIDER=gemini`,
`VIDEO_PROVIDER=runpod_wan`, …) and need their own keys and billing; see `be/README.md` and
`be/docs/runpod.md`.

## Checks

```bash
cd be && uv run ruff check . && uv run ruff format --check . && uv run mypy app tests && uv run pytest -q
cd fe && pnpm lint && pnpm typecheck && pnpm test && pnpm build
cd admin-fe && pnpm lint && pnpm typecheck && pnpm test && pnpm build
```

The backend tests need the Postgres container (they use the `ai_video_studio_test`
database it creates). The same checks run in `.github/workflows/`.

## Notes

- Model IDs, prices, and API details were verified in late 2026 and will drift.
- The legal pages and `be/app/legal/gemini_terms.md` are drafts, not legal advice. The
  operator line (`<Operator name>` in `fe/src/i18n/messages/`) is a placeholder to fill in.
- References to `plans/…` in the docs point to planning notes that are not part of this
  archive.

## License

[MIT](LICENSE) © 2026 Ali Gulmaliyev
