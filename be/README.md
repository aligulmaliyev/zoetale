# Zoetale

> **Zoetale is shut down (2026-11-29).** The hosted service has been taken offline. This code is archived for reference only; see the root [README](../README.md).

Turn a topic into a narrated short video: **script → storyboard → voiceover → animation →
render**, with a
human approval gate after every stage. Every scene can be edited, regenerated, or approved, and
nothing is overwritten: regenerating creates a new version.

![Storyboard stage, light mode](docs/screenshots/storyboard-light.png)

This folder is the backend: the API, the background job runner, the pipeline, and the
local database. The web UI is the `fe/` folder next to it. `CLAUDE.md` at the repository root is the full
specification (architecture, state machine, API contract, conventions).

## Contents

- [Requirements](#requirements)
- [Setup from zero](#setup-from-zero)
- [Running the app](#running-the-app)
- [Providers: placeholder vs Gemini](#providers-placeholder-vs-gemini)
- [Checks and tests](#checks-and-tests)
- [Useful commands](#useful-commands)
- [Troubleshooting](#troubleshooting)
- [Screenshots](#screenshots)

## Requirements

| Tool | Version | Install (macOS) |
|------|---------|-----------------|
| Docker (Desktop or Engine + Compose) | any recent | [docker.com](https://www.docker.com/products/docker-desktop/) |
| Python | 3.12 | installed by `uv` automatically |
| [uv](https://docs.astral.sh/uv/) | latest | `brew install uv` |
| Node.js | 20+ | `brew install node` |
| pnpm | pinned in the frontend's `package.json` | `corepack enable` (ships with Node; picks the pinned version) |
| ffmpeg + ffprobe | 6+ | `brew install ffmpeg` |

On Linux use your package manager (`apt install ffmpeg`, etc.) and the official uv installer
(`curl -LsSf https://astral.sh/uv/install.sh | sh`).

Check them:

```bash
docker --version && uv --version && node --version && pnpm --version
ffmpeg -version && ffprobe -version
```

## Setup from zero

### 1. Environment files

```bash
cp .env.example .env
cp ../fe/.env.example ../fe/.env
```

Each app folder has its own `.env`: the backend reads its one through
`app/config.py`, and Next.js loads the frontend's. The defaults
work as they are: placeholder providers, local PostgreSQL, `./storage` for media. You only need
to edit the backend's to use Gemini (see [Providers](#providers-placeholder-vs-gemini)).

Keep every comment in `.env` on its own line, never after a value.

### 2. Database (PostgreSQL 17 in Docker)

```bash
docker compose up -d db
docker compose ps          # wait until the db service is "healthy"
```

This starts two databases on `localhost:5432` (user `app`, password `app`):
`ai_video_studio` for the app and `ai_video_studio_test` for the tests. The test database is
created by `docker/postgres/init/01-create-test-db.sql` the **first** time the volume is created.

If port 5432 is taken, set `POSTGRES_PORT=5433` in your shell before `docker compose up` and
change the port in `DATABASE_URL` / `TEST_DATABASE_URL` in `.env`.

### 3. Backend dependencies and migrations

```bash
uv sync                        # creates .venv with Python 3.12 and all dependencies
uv run alembic upgrade head    # creates the tables
```

### 4. Frontend dependencies

```bash
cd ../fe
pnpm install
```

## Running the app

Use two terminals.

```bash
# Terminal 1: API and background job runner, http://localhost:8000
uv run uvicorn app.main:app --reload --port 8000
```

```bash
# Terminal 2: web UI, http://localhost:3000
cd ../fe
pnpm dev
```

Open <http://localhost:3000>. The home page shows whether the backend and ffmpeg are
reachable. The job runner starts together with the API, so no extra worker process is needed.
Generated media goes to `be/storage/`. It is gitignored, and deleting a
project deletes its folder.

A typical flow:

1. **New project**: title, topic, language, voice, narration style,
   aspect ratio, target length, and the video settings (resolution, mouth motion).
2. **Script**: generate, edit, or reorder scenes, then approve them and press *Continue*.
3. **Storyboard**: generate scene 1 first, approve it (it becomes the character reference),
   then generate the rest.
4. **Voiceover**: generate the audio, listen to each scene or play them all, then approve.
   The voice and narration style can change here; existing audio then goes
   back to draft, and the page offers to regenerate all of it.
5. **Animation**: every scene becomes a short video clip made from its approved image. Write
   the motion prompts (from each image) or edit them, check the cost per scene and in total,
   then *Generate all clips*, watch, and approve them. The clip length is planned from the
   audio: the shortest supported clip that covers the scene (4, 6, or 8 s at 720p; 8 s at
   1080p), slowed down by at most 15 %, or up to three segments chained from the last frame.
6. **Render**: render the MP4 from the approved clips (at the clip resolution), watch it, then
   approve or download it.

### Without the UI

`scripts/run_pipeline.py` runs the whole pipeline with auto-approval and prints the
path of the finished MP4:

```bash
uv run python -m scripts.run_pipeline "How volcanoes work"
uv run python -m scripts.run_pipeline "Bakı" --language az-AZ --aspect-ratio 9:16 --subtitles
uv run python -m scripts.run_pipeline "Mars" --voice Puck \
    --narration-style "calm documentary narrator"
uv run python -m scripts.run_pipeline "A robot learns to cook" --series --subtitles
```

`--series` makes a cartoon series: two characters (each with an approved main design, a
three-view turnaround, and its own voice), then an episode with both in the cast. The script
writes dialogue for that cast only; each scene image gets the characters' design views as
references; the render joins the lines with short gaps and the subtitles show the speaker's
name. The CLI also animates every scene with `VIDEO_PROVIDER` (the free placeholder by
default).

## Series (cartoon mode)

A series is the show bible: visual style (and up to three uploaded style images), aspect ratio,
language, narrator voice, target episode length, subtitles default, world, tone,
and audience. Characters belong to the series: generate and approve the main design (the front
view), then the turnaround (three-quarter, side, back), and pick a voice. A character with every
view approved and a valid voice is ready, and only ready characters can join an episode's cast.
Episodes inherit the standards (they may override only their length and the subtitles default)
and run Script → Storyboard → Voiceover → Animation → Render. A completed episode is frozen: later changes
to the series or its characters never touch it until you reopen it, which sends back to draft
whatever changed since.

A new character can start from just a name or a short phrase in the series language ("Quzu",
"qara quzu"): *Fill in* asks the text provider for a name, personality, look, and voice style
that fit the series, and fills the form; nothing is saved until you add the character. In the
character studio, *Suggest voices* ranks the Gemini voices for the character (three by default,
`VOICE_SUGGESTION_COUNT`) and each one speaks the same in-character line; optionally a Voice
Design candidate speaks it too. *Use this voice* picks one; the other suggestions are discarded
and the other designed candidates released. The gender and tone notes used for ranking are our
own and marked unverified (`VOICE_TRAITS` in `app/providers/gemini_voices.py`).

## Providers: placeholder vs Gemini

Text (script) and image (storyboard) generation are behind swappable providers, chosen in
`.env`:

| Setting | `placeholder` (default) | `gemini` |
|---------|-------------------------|----------|
| `TEXT_PROVIDER` | Deterministic template script, offline, free | `GEMINI_TEXT_MODEL` with structured JSON output |
| `IMAGE_PROVIDER` | Gradient + "Scene N" drawn locally by ffmpeg, free | `GEMINI_IMAGE_MODEL` (Nano Banana 2), scene 1 as character reference |
| `TTS_PROVIDER` | Silent MP3 as long as the text would take to speak, with sentence subtitles, free | `GEMINI_TTS_MODEL` (Gemini TTS) |
| `ELEVENLABS_ENGINE` | `off` by default (ElevenLabs not offered); `placeholder`: silent MP3 and eight test voices, free | `elevenlabs`: `ELEVENLABS_TTS_MODEL` (Eleven v3) with the platform's `ELEVENLABS_API_KEY` |
| `VIDEO_PROVIDER` | A slow zoom on the scene image drawn locally by ffmpeg, planned like Wan, free | `runpod_wan`: Wan 2.2 image-to-video on the platform's RunPod endpoint ([docs/runpod.md](docs/runpod.md)); Veo was removed in M27 |

The placeholders make the whole app usable offline and at no cost, which is what you want for
development and tests.

Every voice is a Gemini voice: one of the 30 multilingual prebuilt voices (`Kore`, `Puck`, ...)
or a Voice Design ID (`voice_...`). The narration style is sent to Gemini TTS as the delivery
instruction. `TTS_PROVIDER` only picks the engine that speaks them: `placeholder` for
development (silent audio, offline, free) or `gemini` for real speech. With `gemini` and no
`GEMINI_API_KEY` or `GEMINI_TTS_MODEL`, audio cannot be generated and the UI explains why.
Gemini returns WAV, which is converted to MP3; its subtitles are built by sharing the audio
duration across the narration's sentences.

A series or narration project can speak with ElevenLabs instead (milestone 28), when the server
offers it (`ELEVENLABS_ENGINE`). ElevenLabs is paid by the platform's `ELEVENLABS_API_KEY`
(never a user's key), so in production only the roles in `PLATFORM_ENGINES_ALLOWED_ROLES` may
choose it. Its voices are the platform account's voice library; each costs
`ELEVENLABS_PRICE_USD_PER_1K_CHARS` per 1,000 characters sent, recorded in "Spent" and checked
against the series budget. Styles become Eleven v3 audio tags (`[whispers]`, `[laughs]`, ...),
and a dialogue line may carry up to two tags of its own. ElevenLabs returns the time of every
character, so subtitles and word-by-word captions follow the real speech. Switching a series
to another provider gives the narrator and every character a voice of it, shown as voice
replacement notices, and sends the speech made with the old voices back to draft.

Microsoft Edge TTS was removed (milestone 15). Migration `0009` moved every project, series,
and character that used an edge voice to Gemini voices (the narrator gets `Kore`, characters
get prebuilt voices nobody in the series uses). Each replacement is shown as a notice on the
Voiceover and Characters pages until you dismiss it; audio made with the old voices in
unfinished projects went back to draft, completed ones are untouched.

### Video clips and cost control

With `VIDEO_PROVIDER=runpod_wan`, each AI clip is one Wan 2.2 job on the platform's RunPod
endpoint, billed by GPU time with the platform's `RUNPOD_API_KEY` (never a user's key);
lip-sync clips use the second RunPod endpoint (InfiniteTalk). Camera moves and your own
uploaded clips are free. The app guards the money:

- **Never pays twice.** A generation is recorded before it is started and started at most once
  per clip version and segment; after a restart the job resumes polling the running job
  instead of starting a new one. A start whose outcome is unknown (the server crashed during
  the call) fails the clip rather than risking a second payment; it may still have been
  charged, so the message asks you to check the RunPod billing. A job the app gives up is
  cancelled on RunPod.
- **The price you saw.** The Animation page shows the plan and estimated cost of every scene
  and the total before anything starts; the request carries that amount (`expected_cost_usd`),
  and the server refuses (409) if the cost changed meanwhile.
- **Spent.** The actual cost of every paid generation (clips from the GPU time RunPod reports,
  and Gemini text, images, and speech from the tokens used) is recorded. "Spent: $X" is shown
  for each series and each episode or project.
- **Spending limit.** A series can have a limit (series settings); paid work that would pass
  it is refused with the remaining budget. Parallel requests are checked one after the other,
  each counting what the others reserved.
- **Unknown prices.** Voice Design has no published price: it is recorded as "price unknown",
  and "Spent" says so ("Spent: $X (+ Voice Design, price unknown)").

Wan clips have no sound; the final video's soundtrack is the voiceover (plus the clip sound of
uploaded clips and older Veo clips, when a scene keeps it, and the series music).

Resolution and mouth motion (*closed*, the default: nobody moves their mouth; *talking*:
speakers move their mouths, not lip-synced; for dialogue choose lip-sync on a scene) are set
per series (episodes inherit them) or per narration project. The resolution is the size of the
final video: AI clips are made at 720p (lip-sync at 480p) and scaled to it.

To use Gemini:

1. Create an API key in [Google AI Studio](https://aistudio.google.com/apikey) and **enable
   billing** on its project. The image model is not offered on the free tier; without billing,
   jobs fail with "Model not available on this API tier; enable billing."
2. In `.env`:

   ```dotenv
   GEMINI_API_KEY=your-key
   TEXT_PROVIDER=gemini
   IMAGE_PROVIDER=gemini
   TTS_PROVIDER=gemini
   ```

   You can switch just one of them, for example real images with placeholder scripts and
   silent placeholder audio.
3. Check that `GEMINI_TEXT_MODEL`, `GEMINI_IMAGE_MODEL`, and `GEMINI_TTS_MODEL` are still
   current in the [Gemini API model list](https://ai.google.dev/gemini-api/docs/models),
   because model IDs change often. `GEMINI_IMAGE_SIZE` (`512`, `1K`, `2K`, `4K`) trades quality for cost.
4. Restart the backend.

To try one provider call on its own:

```bash
uv run python -m scripts.try_text "history of tea" --language az-AZ
uv run python -m scripts.try_image "a red fox in snow" --aspect-ratio 9:16
uv run python -m scripts.try_tts "Salam, dünya!" --voice Kore \
    --style "calm documentary narrator, medium pace"
uv run python -m scripts.try_tts --list-voices az-AZ
# One Wan clip on the RunPod endpoint (paid by the platform): prints the exact request and
# its estimated cost, then asks before starting; --dry-run only prints
uv run python -m scripts.try_video path/to/image.png "The fox turns its head slowly." \
    --engine runpod_wan --resolution 720p --duration-ms 5000
```

## Checks and tests

Run these before every commit. The backend tests need the database from step 2; they use
`ai_video_studio_test` and roll back every test.

```bash
uv run ruff check . && uv run ruff format --check . && uv run mypy app tests
uv run pytest

cd ../fe
pnpm lint && pnpm typecheck && pnpm test
```

## Useful commands

**Regenerate the frontend API types** (`src/types/api.ts` in the frontend, never edited by
hand) after changing a backend schema. `pnpm gen:api` reads `http://localhost:8000/openapi.json`, so
the backend must be running on port 8000. If you need a temporary server instead, start it on
another port, remember its PID, and stop only that process:

```bash
uv run uvicorn app.main:app --port 8001 & SERVER_PID=$!
cd ../fe
pnpm exec openapi-typescript http://localhost:8001/openapi.json -o src/types/api.ts
kill "$SERVER_PID"
```

**New migration** after changing a model (never edit a migration that was already applied):

```bash
uv run alembic revision --autogenerate -m "describe the change"
uv run alembic upgrade head
```

**Reset the database** (deletes all projects; media in `storage/` stays unless you delete it):

```bash
docker compose down -v && docker compose up -d db
uv run alembic upgrade head
```

## Deployment

The production setup (server, deploy scripts, backups) lived in a separate private
repository and is not part of this archive. The `Dockerfile` here builds the release image;
the checks run from `.github/workflows/` at the repository root.

## Troubleshooting

| Symptom | Cause and fix |
|---------|---------------|
| "Can't reach the server" banner, or "Backend unreachable" on the home page | The backend is not running, or `NEXT_PUBLIC_API_BASE_URL` / `API_PROXY_TARGET` in the frontend's `.env` point elsewhere. Start uvicorn, then restart `pnpm dev` after editing that `.env`. |
| Browser console shows CORS errors | The UI runs on an origin not listed in `CORS_ORIGINS` (comma-separated). Add it and restart the backend. |
| "ffmpeg missing" on the home page | Install ffmpeg and make sure `ffmpeg` and `ffprobe` are on `PATH` for the shell running uvicorn. |
| "Burn in subtitles" is unavailable | Your ffmpeg build lacks the `subtitles` filter (libass). Check with `ffmpeg -filters \| grep subtitles`. Videos still render, without subtitles. |
| Placeholder images show no "Scene N" text | Your ffmpeg lacks `drawtext` (libfreetype). The gradient is still produced. |
| Tests fail with `database "ai_video_studio_test" does not exist` | The volume predates the init script. Recreate it with `docker compose down -v && docker compose up -d db`. |
| "Gemini TTS is not available" on the Voiceover page | `TTS_PROVIDER=gemini`, but `GEMINI_API_KEY` or `GEMINI_TTS_MODEL` is not set. Set both and restart the backend, or use `TTS_PROVIDER=placeholder` for silent development audio. |
| Audio is silent | `TTS_PROVIDER=placeholder` (the default) makes silent audio. Set `TTS_PROVIDER=gemini` for real speech. |
| Gemini jobs fail with "enable billing" | The model is not available on the free tier; see [Providers](#providers-placeholder-vs-gemini). |

## Screenshots

| | Light | Dark |
|---|---|---|
| Projects | ![](docs/screenshots/projects-light.png) | ![](docs/screenshots/projects-dark.png) |
| New project | ![](docs/screenshots/new-project-light.png) | ![](docs/screenshots/new-project-dark.png) |
| Script | ![](docs/screenshots/script-light.png) | ![](docs/screenshots/script-dark.png) |
| Storyboard | ![](docs/screenshots/storyboard-light.png) | ![](docs/screenshots/storyboard-dark.png) |
| Voiceover | ![](docs/screenshots/voiceover-light.png) | ![](docs/screenshots/voiceover-dark.png) |
| Render | ![](docs/screenshots/render-light.png) | ![](docs/screenshots/render-dark.png) |
