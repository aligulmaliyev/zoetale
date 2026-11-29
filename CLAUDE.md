# CLAUDE.md — Zoetale

This file is the source of truth for building this project. Read it fully before writing code.
When something here conflicts with a habit or a default, follow this file. When something is
unclear or missing, ask before inventing a new convention.

---

## 1. Project overview

Zoetale (M39; formerly AI Video Studio) turns a topic into a narrated, animated short video through a **5-stage pipeline
with a human approval gate after every stage**. Nothing moves to the next stage until the user
approves it.

| # | Stage        | Input                    | Engine                         | Output per scene      |
|---|--------------|--------------------------|--------------------------------|-----------------------|
| 1 | Script       | Topic + settings         | Gemini (text, structured JSON) | narration + image prompt |
| 2 | Storyboard   | Approved script          | Gemini image (Nano Banana 2)   | 1 image               |
| 3 | Voiceover    | Approved narration       | Gemini TTS, or ElevenLabs (M28) | 1 audio file + subtitles |
| 4 | Animation    | Approved image + audio duration + motion prompt | Wan 2.2 image-to-video, or InfiniteTalk lip-sync, on RunPod (`VideoProvider`, M25; Veo removed in M27) | 1 video clip (one or more segments) |
| 5 | Render       | Approved clips + audio   | FFmpeg                         | 1 final MP4 per project |

A project has a **format** (§5): `narration` (the table above: one narrator per scene, a
standalone project) or `cartoon`: an **episode** of a **series** whose characters speak dialogue
lines. Episodes run the same five stages; their audio is generated per dialogue line. See
"Product vision" below.

The Animation stage (milestone 17) animates every scene with AI image-to-video. **Budget mode**:
a scene whose `clip_source` is `camera` gets a free clip instead, a slow zoom or pan over its
approved still drawn with ffmpeg by a `make_camera_clip` job (provider `camera`, cost 0, no
motion prompt needed, no ambience; migration 0026). Changing `clip_source`
(`PATCH /scenes/{id}`) invalidates nothing; it applies to the next clip.

**Video engines (M25, M27).** AI clips have one engine, chosen by the server, not per show:
`VIDEO_PROVIDER=runpod_wan` (Wan 2.2 I2V on the platform's own RunPod Serverless endpoint), or
the free `placeholder` for development and tests. Veo was removed in M27: there is no
`video_engine` or model tier to choose, and old Veo clips stay readable (§8 "Stage 4"). A scene
may also use `clip_source = lip_sync`: InfiniteTalk on the platform's second RunPod endpoint
moves the lips of the face in the approved image with the scene's approved speech; the clip
lasts exactly as long as the speech. Both RunPod engines are **platform engines**: paid with
the server's `RUNPOD_API_KEY`, allowed for every user in development and only for
`PLATFORM_ENGINES_ALLOWED_ROLES` (default `admin`) in production (others keep camera moves and
their own clips), and recorded and budgeted (§8 "Platform engines on RunPod"). Deploying them is
a manual step (`docs/runpod.md`).

### Product vision

Two kinds of work live side by side:

1. **Narration projects** — standalone: topic → script → storyboard → voiceover → animation → render.
2. **Series (cartoon)** — a show made of episodes that share a look, a world, and a cast:

```
Series (show bible: standards)
 ├── Characters (belong to the series)
 │     0. From a name: the user types a name or short phrase ("qara quzu"); Gemini drafts
 │        name, personality, and look to fit the standards (all editable)          (M16)
 │        or from 1–3 photos of a person, pet, or toy (rights confirmed, metadata
 │        stripped; Gemini describes it, the main design is drawn from them)        (M29)
 │        or a copy of a character from the user's library (M29)
 │     1. Main design = the front view    generate → regenerate → approve   (versioned)
 │     2. Turnaround: three-quarter, side, back views
 │        (made from the approved main design; each view versioned and approved separately)
 │     3. Voice: Gemini suggests 3 prebuilt voices (+ optionally a Voice Design candidate),
 │        each speaks an in-character sample; the user picks one, the rest are discarded (M16)
 │     → "ready" when the main design and all three views are approved and the voice is valid
 ├── Music library (M20): intro, background bed, and outro tracks: uploaded (rights
 │     confirmed) or generated with Lyria; the series picks its default tracks
 ├── Episodes (cartoon projects inside the series)
 │     inherit the standards, choose their cast from ready characters,
 │     and run Script → Storyboard → Voiceover → Animation → Render;
 │     each clip's own sound plays under the voices (per scene: keep / drop) (M19),
 │     the series music plays under the whole episode unless the episode overrides it (M20)
 └── Export (M18): all completed episodes as a ZIP; compilations (chosen episodes, ordered,
       optional title cards) rendered as one versioned, approvable video
```

- **Naming.** A series is any show, channel, or brand campaign (a story, a lesson, an ad);
  the interface and the AI prompts never call it a "cartoon" (the internal format value
  `cartoon` stays). Its visual style is free (drawn, 3D, photographic); the forms offer
  ready-made style presets.
- **Series standards** are the defaults every episode inherits: visual style prompt and optional
  style reference images, aspect ratio, language, narrator voice and narration style, TTS provider,
  video resolution and mouth motion (M17), target episode duration, subtitles on/off,
  world/setting description, tone, and target audience. An episode may override only its target
  duration and subtitles on/off (§5): everything else shapes the look or the voices every episode
  must share.
- **Characters are prepared once, at series level**, not per episode. The script writer never
  invents characters: it writes dialogue for the episode's cast (validated).
- **Character library (M29).** Each user keeps their own characters outside any series (the
  sidebar's "Characters"): designed, voiced, and approved like series characters, each with
  its own style. A series takes a **copy** (drawn again in its style, or the library views as
  they are) that then belongs to it; when the library character changes, the copy offers an
  explicit update, never an automatic one. A series character can be saved to the library.
  M34: a narration project may **cast** up to 4 library characters (no copy, visual only):
  its scenes show them and their images keep their look (§5 "Library characters in narration
  projects").
- **Episodes** reuse the whole pipeline (dialogue lines, per-line audio, assembled dialogue render,
  speaker subtitles). Their storyboard sends the cast's turnaround views as references.
- **Completed episodes are frozen.** A later change of the series or of a character never touches a
  `completed` episode; episodes in progress get the normal invalidations. Reopening a completed
  episode applies what changed since (§5).

Accounts (M21–M23) turn the single-user studio into a hosted service:

- **Users sign in with Google** (OIDC, a proven library, no passwords of our own) on one
  sign-in card (M40: a modal over the landing or a page; Apple and email are shown as "Soon").
  Everything a user makes belongs to them; nobody can read, change, generate with, or
  download another user's work (M21).
- **The platform pays, users pay in credits (M42).** Every provider call uses the platform's
  keys (`GEMINI_API_KEY` in every environment); users buy a plan (monthly credits) or credit
  packs through a merchant of record (Paddle; a `fake` provider in development) and every paid
  job is charged in credits (§5 "Plans and credits"). M22's own keys are gone: saving one is
  `410 gone`, and `scripts/retire_user_keys.py` moves their designed voices to the platform.
- **Users share the workers fairly** and have a storage quota (M23, built in M38).
- **An admin panel** (M38) on its own origin runs the closed beta: users, access, the
  waitlist from the public landing page, jobs, costs, and an audit log (§5 "Admin panel").
  M40: admins sign in there with an email and a password, then an authenticator code
  (TOTP; required in production), not with Google.
- **Hosting** is planned in M24 (a plan only), on `example.com` (the studio and the landing
  page) and `admin.example.com` (the admin panel) (M39). Paid registration through a merchant of record
  (e.g. Paddle) comes later; the account model leaves room for a subscription without breaking
  changes (§5 "Accounts and ownership").

Status: milestones 1–22 are built (the series backend and UI, Voice Design, Gemini-only TTS,
characters from a name with voice suggestions, the Animation stage (first with Veo 3.1),
Export, clip ambience, background music, accounts, and each user's own Gemini key), and so are
milestones 25 (RunPod video engines: Wan 2.2 and lip-sync), 26 (lip-sync with several
characters, each with its own voice and mask), 27 (Veo removed: Wan 2.2 is the only AI clip
engine), 28 (ElevenLabs voices: a second TTS provider per series or narration project,
paid by the platform), 29 (the character library and characters from the user's own
photos), 30 (RunPod speed settings: per-job worker tuning, off by default, measured by
hand), 31 (clip finishing: frame interpolation and a talking-head upscale in the worker,
and a sound generated from each clip, all off by default), 31b (ElevenLabs Sound Effects
as the commercially usable clip sound engine, MMAudio marked non-commercial, and interface
fixes), 32 (scripts written with the
voices' measured pace and a shot plan that picks each scene's clip source, an optional
review pass, and a check of every generated scene image that also finds the characters'
boxes), and 33 (quality: a story outline before every script, the review pass on, recurring
subjects and structured image prompts, wider image checks, speech and clip checks, quality
mode with one automatic image fix, one speech redo, and two image candidates, regenerate
reasons, end frames for Wan clips, and a quality benchmark), and 34 (library characters in
narration projects: a cast of up to 4, shown per scene and sent as references, their looks
invalidating like episodes'; Gemini's HTTP 402 explained), and the M34b fixes (a narration
cast member drawn in the project's style or as in the library, English image prompts, and a
missing look written from the approved main design), and M35a (five clips at once with a
limit per RunPod engine, real-time motion prompts, and two Wan tuning keys against the
Lightning LoRAs' slow motion), and the M36-0 hotfix (lip-sync clips keep the hands still and
their images are framed chest-up), and M36 (polish: shorter scenes with "Split into two
shots", clips started early with a scene-ordered queue and ETA, estimates by clip length, job
cancel, prices on every button, audio and render versions, a pronunciation list, thumbnails,
"Use this version again", fewer extra people and missing props in images, and an interface
clean-up), and M37 (no strangers in the frame: negative guidance at cfg 1 (NAG) and a
recorded seed for every RunPod clip, images framed without open edges, a clip check that
counts people every 0.5 s up to the cut and repairs an intruder, plus speech pace, names
the speech check may mishear, replacing a narration cast member, the likeness of photo
characters, and retries for a flaky network), and M38 (the first rebrand, a public
landing page with a waitlist and draft legal pages, the admin panel as a third repository,
bulk delete with sizes and "Free up space", and M23's fair claiming, per-user limits, and
storage quota), and M39 (the name Zoetale with the domains `example.com` and
`admin.example.com`, the Unfold mark and its icons, the brand gradient, and the logo sting
and loader), and M40 (admin sign-in with a password and an authenticator code instead of
Google, a new studio sign-in card with "Last used", the sting's last frame fixed, and the
tagline "Stories that come alive."), and M41 (error states that explain themselves: request
ids, `503 unavailable`, one error vocabulary, page and section error cards, the connection
banner, and the "Zoetale AI" site title), and M42 (plans, credits, and subscriptions through a
billing provider (fake or Paddle), the platform paying every provider call, and every amount in
the studio shown in credits with the credit icon), and M43 (the admin panel runs the
business: revenue, the catalog editor, subscriptions, refunds, credits, coupons, user
profiles, invites, feature flags, engine kill switches, maintenance, announcements,
providers, health, analytics, and content review), and M44 (the product site: the landing
with a live studio mockup, a "Try it" demo, real stage screenshots, pricing, FAQ, SEO, and
`GET /public/catalog`), and M45 (the Zoetale end card on plans that have it, a 390 px polish
pass, and Zoe the mascot in the studio), and M46 (the studio under `/app`: `/` always the
landing with "Open studio" for a visitor with a session, old addresses redirected, the guard
and sign-in returns on `/app`, and the studio kept out of search), and M47 (open sign-up with
0 credits, a sign-up limit per network, and credit gifts: the launch gift for the first users
and gift codes, with the pop-up, "Redeem a gift code", and the admin Gifts page), and M48
(production deploys: release images and deploys from
`release/x.y` only; `BILLING_PROVIDER=off`; dev and prod apart). Text marked **(M17)** … **(M23)**
and **(M25)** … **(M34)** (with **(M31b)**, **(M34b)**, **(M35a)**, **(M36-0)**, **(M36)**, **(M37)**, **(M38)**, **(M39)**, **(M40)**, **(M41)**, **(M42)**, **(M43)**, **(M44)**, **(M45)**, **(M46)**, **(M47)**, and **(M48)**) describes what those
milestones built. Milestone 24 is planned (§14): text
marked **(M24)** describes its target and is not built yet; until a milestone is
built, the code follows the rule it replaces.

Core principles:

- **Human in the loop.** Every generated asset can be edited, regenerated, or approved.
- **Scene is the unit of work.** Images, audio, and video clips are generated, regenerated, and
  approved per scene.
- **Paid work is started once.** A paid long-running generation (a RunPod job) is started at
  most once per asset version segment; a restart resumes polling it, never starts a second one
  (M17, M25). A RunPod job that is given up is cancelled, never queued again.
- **Nothing is overwritten.** Regenerating creates a new version; old versions stay on disk.
- **Long work runs in the background.** HTTP requests never block on AI calls or rendering.
- **Providers are swappable.** Every external service sits behind an interface in `providers/`.
- **Every row has an owner (M21).** Work is always loaded through its owning user; another
  user's rows answer `404`, never `403`, so their existence is not revealed.
- **The owner's key pays (M22).** Every provider call of a job uses the Gemini key of the user who
  owns the job; no user's work is ever paid with another user's key or the server's. The one
  exception (M25): clips of the platform engines (RunPod; since M27 every AI and lip-sync clip)
  are paid with the platform's `RUNPOD_API_KEY`, only for roles allowed to use them, and are
  recorded in the owner's ledger and checked against the series budget like any paid work.
  M28: ElevenLabs speech is the second platform engine, paid with `ELEVENLABS_API_KEY` under
  the same role rule.
  **M42 replaces this rule:** the platform pays every call (`GEMINI_API_KEY` in every
  environment); the owner pays in credits, held from the job's estimate when it is queued and
  charged from its recorded cost when it ends (§5 "Plans and credits").

---

## 2. Tech stack

| Layer      | Choice                                   | Notes                                  |
|------------|------------------------------------------|----------------------------------------|
| Frontend   | Next.js (App Router) + TypeScript + Tailwind CSS | Strict TS. Server state via TanStack Query. |
| Backend    | Python 3.12 + FastAPI                    | Async throughout.                      |
| Validation | Pydantic v2                              | All request/response bodies and AI outputs. |
| Database   | PostgreSQL 17 via SQLAlchemy 2.0 (async) + `asyncpg` + Alembic | Runs locally in Docker (`docker-compose.yml`). |
| Text AI    | `google-genai` SDK (pinned), **Interactions API**, `gemini-3.8-flash` | Structured output with a JSON schema. |
| Image AI   | `google-genai` SDK, Interactions API, `gemini-3.1-flash-image` (Nano Banana 2) | Supports reference images for character consistency. Needs billing. |
| Text (dev) | Placeholder provider: deterministic templates | Default (`TEXT_PROVIDER=placeholder`); free, offline, for development. |
| Image (dev) | Placeholder provider: local ffmpeg (`gradients` + `drawtext`) | Default (`IMAGE_PROVIDER=placeholder`); free, offline, for development. |
| TTS        | `google-genai` SDK, Interactions API, `gemini-3.8-flash-tts` (`gemini-3.8-flash-lite-tts` cheaper) | The `gemini` TTS provider (edge-tts removed in M15). Returns WAV, converted to MP3. Needs `GEMINI_API_KEY` and billing. |
| TTS (platform, M28) | ElevenLabs over HTTP with `httpx` (`providers/elevenlabs_tts.py`, no SDK), `eleven_v3`, `POST /v1/text-to-speech/{voice_id}/with-timestamps`, `mp3_44100_128` | The `elevenlabs` TTS provider, chosen per series or narration project. Paid with the platform's `ELEVENLABS_API_KEY` (allowed roles only in production); exact SRT and word timings from its character alignment; `ELEVENLABS_ENGINE=off` (default) \| `placeholder` \| `elevenlabs`. |
| Clip sound (platform, M31b) | ElevenLabs Sound Effects over HTTP with `httpx` (`providers/elevenlabs_sfx.py`), `eleven_text_to_sound_v3`, `POST /v1/sound-generation`, MP3 | `AMBIENCE_PROVIDER=elevenlabs_sfx`: a clip's sound from the scene's `ambience_prompt`, paid with the same `ELEVENLABS_API_KEY` (allowed roles only in production), per second requested (`ELEVENLABS_SFX_PRICE_USD_PER_SECOND`); paid-plan output may be used commercially inside a video. `runpod_foley` (MMAudio, M31) stays, marked non-commercial. |
| TTS (dev)  | Placeholder engine: silent MP3 (duration from text length) + proportional SRT | Default (`TTS_PROVIDER=placeholder`, M15); free, offline, for development and tests. Speaks Gemini voice IDs; never shown in the UI. M28: `ELEVENLABS_ENGINE=placeholder` is the same for ElevenLabs, with eight test voices (`TestVoiceAyla0000001`, ...) and estimated word timings. |
| Voice Design | `google-genai` SDK, `client.aio.voices` (`type: "prompted"`) | Creates a stored `voice_...` from a description (series characters). The one `store=True` exception (§8). Needs billing. |
| Video (platform, M25) | RunPod Serverless: our own worker image (`runpod-worker/`: ComfyUI with Wan 2.2 I2V A14B + Lightning LoRAs, and InfiniteTalk single speaker, M26 also multi with per-speaker masks, via ComfyUI-WanVideoWrapper), called over HTTP with `httpx` (`providers/runpod_client.py`, no RunPod SDK in the backend) | The only AI video (M27: Veo removed): AI clips with `VIDEO_PROVIDER=runpod_wan`, and `clip_source = lip_sync`. Behind `VideoProvider`. Paid with the platform's `RUNPOD_API_KEY`, billed by GPU time. Deployed by hand (`docs/runpod.md`). M30: speed settings per job (`tuning`, from `RUNPOD_TUNING`); unset, the worker runs as before. M31: finishing per job (`finish`, from `RUNPOD_FINISH`: RIFE interpolation, the talking head's 2× Real-ESRGAN upscale), and a third endpoint (`WORKER_ENGINE=foley`, MMAudio: non-commercial weights) that makes a clip's sound (`AMBIENCE_PROVIDER=runpod_foley`); both off by default. |
| Object storage (M25) | Cloudflare R2 over the S3 API, presigned URLs signed with our own SigV4 code (`providers/object_storage.py`, stdlib + `httpx`; no boto3) | How RunPod workers get their inputs and return their clips (payload limits). Objects live under `runpod/`, deleted after use and by a 1-day lifecycle rule. |
| Video (dev) | Placeholder video provider: local ffmpeg (slow zoom of the still), planned like Wan (exact length, 16 fps, at most 8 s per segment, M27) | Default (`VIDEO_PROVIDER=placeholder`, M17); free, offline, for development and tests. |
| Media      | FFmpeg + ffprobe (system binaries), called via `subprocess` | No MoviePy. |
| Admin (M38) | Next.js (App Router) + TypeScript + Tailwind CSS + TanStack Query, its own repository (`admin-fe/`), port 3001 | The frontend's versions and configs; the same i18n (en, az) and theme cookies; its own UI primitives (copied, not a package). |
| Tooling    | `uv` (Python deps), `ruff` (lint + format), `mypy`, `pytest`; `pnpm`, ESLint, Prettier | |

Model names are **never hard-coded**. They come from environment variables (see §10).
Before first use, verify current model IDs in the Gemini API docs — they change often.
Model IDs above were verified on 2026-09-28 (TTS models on 2026-09-29). The ElevenLabs API,
`eleven_v3`, its audio tags, and its price were checked on 2026-11-18 (`plans/milestones/M28/M28-decisions.md`). Old clips made with Veo
3.1 (M17–M26) keep their model ID (`veo-3.1-...`) on the clip and in the ledger.
The RunPod API and R2 were checked on 2026-11-16, the worker image, workflows, and model files
on 2026-11-17 (§8 "Platform engines on RunPod"). The RunPod engines' model names
(`RUNPOD_MODEL_WAN_I2V`, `RUNPOD_MODEL_TALKING_HEAD`) are labels recorded on clips and costs; what
actually runs is the worker image's workflows (`runpod-worker/workflows.py`).

All Gemini calls use the **Interactions API** (`client.aio.interactions.create`), which Google
recommends for new projects; `generateContent` is legacy. One exception, because the feature is
not offered there: Voice Design (`client.aio.voices`). (Veo video generation,
`client.aio.models.generate_videos`, was the other until M27 removed it.) `google-genai` is pinned
to an exact version because error classification in `providers/gemini_client.py` depends on SDK
internals.

---

## 3. Repository structure

No `__init__.py` files; implicit namespace packages only (PEP 420). mypy uses
`explicit_package_bases`, pytest uses `--import-mode=importlib` with `pythonpath = ["."]`, and every
backend command runs from `be/` so `app.*`, `tests.*`, and `scripts.*` resolve.

The backend (`be/`), the frontend (`fe/`), and (M38) the admin panel (`admin-fe/`) were
three git repositories during development; this open-source archive holds them as folders
of one repository, without their history. The production setup (server compose file,
deploy and backup scripts) lived in a fourth, private repository that is not included. Frontend-specific UI, design-token, and i18n rules live in
`fe/AGENTS.md`; the admin panel's in `admin-fe/AGENTS.md`.

```
zoetale/                            # the repository root
├── be/             # backend repository
│   ├── README.md
│   ├── .gitignore
│   ├── .env.example
│   ├── docker-compose.yml          # postgres:17 (main + test databases); project name fixed to zoetale
│   ├── docker/
│   │   └── postgres/
│   │       └── init/
│   │           └── 01-create-test-db.sql   # creates ai_video_studio_test on first start
│   ├── storage/                    # gitignored; runtime media
│   ├── pyproject.toml
│   ├── alembic.ini
│   ├── alembic/
│   │   └── versions/
│   ├── app/
│   │   ├── main.py                 # FastAPI app factory, router registration
│   │   ├── config.py               # Settings (pydantic-settings), reads .env
│   │   ├── logging_config.py       # JSON log formatter, contextvars (project_id, scene_id, job_id, series_id; M41 request_id)
│   │   ├── db/
│   │   │   ├── base.py             # DeclarativeBase, naming convention
│   │   │   ├── enums.py            # ProjectFormat, ProjectStage, ContentStatus, JobStatus, JobType, TtsProviderName, CharacterView, VideoResolution
│   │   │   ├── session.py          # async engine + session dependency
│   │   │   ├── registry.py         # imports every model (mappers + Alembic metadata)
│   │   │   └── models/             # one file per aggregate; import from the module
│   │   │       ├── project.py          # narration projects and cartoon episodes
│   │   │       ├── series.py           # series standards + style reference images
│   │   │       ├── scene.py
│   │   │       ├── character.py        # series characters (M29: and library characters)
│   │   │       ├── character_photo.py  # M29: a character's photos (metadata stripped)
│   │   │       ├── episode_character.py # an episode's cast
│   │   │       ├── project_character.py # M34: a narration project's library cast
│   │   │       ├── designed_voice.py   # every Voice Design voice the app created
│   │   │       ├── dialogue_line.py    # cartoon dialogue lines
│   │   │       ├── scene_character.py  # characters shown in a cartoon scene's image
│   │   │       ├── asset.py            # every versioned asset type (incl. video clips, compilation renders)
│   │   │       ├── video_operation.py  # one paid video generation per clip segment (M17)
│   │   │       ├── voice_replacement.py # persisted voice replacement notices (M15)
│   │   │       ├── voice_suggestion.py # suggested voices with samples (M16)
│   │   │       ├── compilation.py      # compilations + their ordered episodes (M18)
│   │   │       ├── music_track.py      # the series music library (M20)
│   │   │       ├── user.py             # users, sessions, acknowledgements (M21)
│   │   │       ├── user_api_key.py     # users' envelope-encrypted Gemini keys (M22)
│   │   │       ├── generation_cost.py  # ledger of paid generations (M17)
│   │   │       ├── ambience_operation.py # M31: one paid sound generation per `generate_ambience` job
│   │   │       ├── job.py
│   │   │       ├── waitlist_request.py # M38: requests for access from the landing page
│   │   │       ├── access_grant.py     # M38: emails an admin let in
│   │   │       ├── admin_audit_log.py  # M38: every admin change
│   │   │       ├── admin_sign_in_attempt.py # M40: admin sign-in attempts per address (the limit)
│   │   │       ├── credit_gift.py      # M47: credit gifts and their claims
│   │   │       └── user_storage_usage.py # M38: each user's counted bytes
│   │   ├── schemas/                # Pydantic DTOs (API contracts)
│   │   │   ├── project.py          # projects and episodes
│   │   │   ├── series.py
│   │   │   ├── scene.py            # scenes + dialogue lines
│   │   │   ├── character.py
│   │   │   ├── asset.py
│   │   │   ├── job.py
│   │   │   ├── voice.py            # voices + TTS providers
│   │   │   ├── voice_design.py     # Voice Design candidates and status
│   │   │   ├── video.py            # clips, cost estimates (M17)
│   │   │   ├── export.py           # ZIP exports, compilations (M18)
│   │   │   ├── library.py          # M29: the character library
│   │   │   ├── regenerate.py       # M33: a regenerate's optional reason
│   │   │   └── music.py            # music library, generation (M20)
│   │   ├── api/
│   │   │   ├── deps.py
│   │   │   └── routes/
│   │   │       ├── projects.py
│   │   │       ├── review.py               # the review queue across projects and episodes
│   │   │       ├── series.py           # series, style images, episodes of a series
│   │   │       ├── scenes.py
│   │   │       ├── characters.py       # M29 also: photos, save to library, library update
│   │   │       ├── library.py          # M29: the user's character library (get, start)
│   │   │       ├── lines.py
│   │   │       ├── locations.py            # series locations
│   │   │       ├── assets.py
│   │   │       ├── jobs.py
│   │   │       ├── voices.py
│   │   │       ├── voice_design.py     # Voice Design availability + stored count
│   │   │       ├── auth.py             # sign-in (Google, dev), me, 18+, sign out (M21)
│   │   │       ├── account.py          # Gemini terms, the user's key, account deletion (M22)
│   │   │       ├── voice_replacements.py # voice replacement notices: list, dismiss
│   │   │       ├── tts_providers.py
│   │   │       ├── clips.py            # scene clips + cost estimates (M17)
│   │   │       ├── exports.py          # series ZIP exports, compilations (M18)
│   │   │       ├── music.py            # music library: upload, generate, approve, delete (M20)
│   │   │       ├── health.py
│   │   │       ├── dev.py              # M41: /dev/raise?status=500|503|429 (development only)
│   │   │       ├── public.py           # M38: the waitlist form (no sign-in)
│   │   │       ├── gifts.py            # M47: the offered gift, claim, redeem, /public/gift, /admin/gifts
│   │   │       ├── admin.py            # M38: /admin/* (admin sessions only, 404 otherwise)
│   │   │       └── deletions.py        # M38: bulk delete and its preview
│   │   ├── services/               # business logic, no HTTP, no SDK calls
│   │   │   ├── script_service.py
│   │   │   ├── storyboard_service.py
│   │   │   ├── voiceover_service.py
│   │   │   ├── animation_service.py # motion prompts, clip plans, clip versions (M17)
│   │   │   ├── ambience_service.py # clip ambience: write, restore, keep / drop (M19)
│   │   │   ├── clip_sound_service.py # M31: a clip's generated sound: offer, on demand, after RunPod clips
│   │   │   ├── music_service.py    # music library, defaults, episode picks, render plan (M20)
│   │   │   ├── auth_service.py     # sign-in, sessions, allowlist, first admin, 18+ (M21)
│   │   │   ├── ownership.py        # acting_as / only_visible: a request sees its user's rows (M21)
│   │   │   ├── api_key_service.py  # the user's key: terms, check, seal, retire, decrypt (M22)
│   │   │   ├── api_key_voices.py   # designed voices when the key changes (M22)
│   │   │   ├── generation_access.py # which jobs need the user's key; 409 api_key_required (M22)
│   │   │   ├── account_service.py  # account deletion and its background finish (M22)
│   │   │   ├── clip_planning.py    # audio duration -> clip segments (pure, M17)
│   │   │   ├── video_pricing.py    # cost estimates from the pricing table (pure, M17)
│   │   │   ├── spending.py         # record costs, "Spent", series spending limit (M17)
│   │   │   ├── stage_estimates.py  # M36: prices per scene and still missing per stage
│   │   │   ├── auto_clips.py       # M36: clips started as soon as a scene is ready (opt-in)
│   │   │   ├── clip_eta.py         # M36: active clips' state and the project's ETA
│   │   │   ├── job_cancel.py       # M36: cancel a queued job (or a clip waiting on RunPod)
│   │   │   ├── version_reuse.py    # M36: "Use this version again" when its inputs are unchanged
│   │   │   ├── waitlist_service.py # M38: the landing page's requests (honeypot, rate limit)
│   │   │   ├── admin_service.py    # M38: the admin panel's reads and audited changes
│   │   │   ├── admin_auth_service.py # M40: admin password, TOTP, challenges, lockout, address limit
│   │   │   ├── deletion_service.py # M38: bulk delete, sizes freed, thumbnail / kit / sample deletes
│   │   │   ├── cleanup_service.py  # M38: "Free up space": which old versions may go
│   │   │   ├── entitlements.py     # M38 (M23): a user's limits (admin override or default)
│   │   │   ├── gifts.py            # M47: offer, claim (row-locked), redeem, admin list / create / edit
│   │   │   ├── storage_usage.py    # M38 (M23): counted bytes, upload reservations, the quota
│   │   │   ├── render_service.py
│   │   │   ├── export_service.py   # series ZIP, compilations (M18)
│   │   │   ├── project_service.py  # project CRUD, PATCH rules, advance
│   │   │   ├── review_service.py   # review_count, the review queue
│   │   │   ├── scene_service.py    # add / edit / reorder / delete scenes, approve scripts
│   │   │   ├── series_service.py   # series CRUD, standards, style images, change propagation
│   │   │   ├── episode_service.py  # create episodes, cast, reopen (snapshot comparison)
│   │   │   ├── project_settings.py # effective_settings: a project's own or its series' standards
│   │   │   ├── character_service.py # series characters, main design, turnaround, readiness, previews
│   │   │   ├── character_drafting.py # character from a name, voice suggestions (M16)
│   │   │   ├── library_service.py  # M29: the library, copies into a series, update, save to library
│   │   │   ├── library_snapshots.py # M29: which library views a copy used; changed? (pure)
│   │   │   ├── project_cast.py     # M34: a narration project's library cast: add, remove, check
│   │   │   ├── character_photos.py # M29: photos: consent, upload, describe, "as is" main design
│   │   │   ├── design_description.py # M34b: a missing look written from the approved main design
│   │   │   ├── photo_images.py     # M29: a photo made upright for a job (ffmpeg, jobs only)
│   │   │   ├── scene_rewrite_service.py # rewrite suggestions for one scene (job result)
│   │   │   ├── recurring_subjects.py # M33: a narration project's recurring subjects, scenes' subject_ids
│   │   │   ├── prompt_language.py  # M34b: words that cannot be English in an image prompt (pure)
│   │   │   ├── english_prompts.py  # M34b: written image prompts made English, one retry at most
│   │   │   ├── audio_review.py     # M33: speech checks (pitch, transcript), quality mode's redo
│   │   │   ├── clip_review.py      # M33: the six-frame clip check (never regenerates a clip)
│   │   │   ├── end_frame_service.py # M33: a scene's end-frame image for Wan's first-and-last frame
│   │   │   ├── regenerate_reasons.py # M33: reason codes per kind, correction lines, counts
│   │   │   ├── character_regions.py # M26: characters' boxes on scene images: detect, edit, tracks
│   │   │   ├── voice_replacements.py # record + list + dismiss voice replacement notices (M15)
│   │   │   ├── voice_design_service.py # Voice Design candidates, use / discard, cleanup sweep
│   │   │   ├── voice_suggestions.py # discard open voice suggestions, remove their samples (M28)
│   │   │   ├── tts_provider_change.py # M28: switch a series / project to another TTS provider
│   │   │   ├── designed_voices.py  # release designed voices nobody uses (called on voice changes)
│   │   │   ├── reference_selection.py # which turnaround views a scene image gets (pure)
│   │   │   ├── line_service.py     # add / edit / reorder / delete dialogue lines
│   │   │   ├── location_service.py # series locations: upload, from a scene, rename, delete
│   │   │   ├── job_service.py      # queue: create, claim (SKIP LOCKED), retry, fail, recover
│   │   │   ├── project_loading.py  # load a project graph, optionally row-locked
│   │   │   ├── media_service.py    # media file lookup + versioned media URLs
│   │   │   ├── voice_service.py    # TtsProviders: every TTS provider, availability, cached voices
│   │   │   ├── voice_sample_service.py # prebuilt voice samples: request, store, serve
│   │   │   ├── asset_versions.py   # new version -> current, old one invalidated and kept
│   │   │   ├── progress.py         # ProgressThrottle: limits job progress writes
│   │   │   └── state_machine.py    # all status transitions live here
│   │   ├── providers/              # thin wrappers around external services
│   │   │   ├── base.py             # Protocols: TextProvider, ImageProvider, TtsProvider, VideoProvider
│   │   │   ├── gemini_client.py    # the only interactions.create call + error classification
│   │   │   ├── retry.py            # call_with_retry: backoff for transient errors only
│   │   │   ├── gemini_text.py
│   │   │   ├── gemini_image.py
│   │   │   ├── gemini_tts.py       # Gemini TTS: WAV -> MP3, sentence-proportional SRT
│   │   │   ├── gemini_voice_design.py # VoiceDesigner: create / delete stored voices
│   │   │   ├── gemini_voices.py    # prebuilt voices, our traits table, voice ID shapes (pure data)
│   │   │   ├── placeholder_text.py # free dev TextProvider from templates
│   │   │   ├── placeholder_image.py # free dev ImageProvider drawn with ffmpeg
│   │   │   ├── placeholder_tts.py  # free dev/test TTS: silent MP3 + proportional SRT (M15; M28 ElevenLabs stand-in)
│   │   │   ├── elevenlabs_tts.py   # M28: ElevenLabs TTS (httpx): with-timestamps, voices, cost
│   │   │   ├── elevenlabs_sfx.py   # M31b: ElevenLabs Sound Effects AmbienceProvider (httpx)
│   │   │   ├── audio_tags.py       # M28: styles -> ElevenLabs audio tags (pure)
│   │   │   ├── placeholder_video.py # free dev/test VideoProvider drawn with ffmpeg (M17)
│   │   │   ├── runpod_client.py    # the only RunPod HTTP client: /run, /status, /cancel (M25)
│   │   │   ├── runpod_video.py     # Wan 2.2 and talking-head VideoProviders on RunPod (M25; M31 `finish`)
│   │   │   ├── runpod_foley.py     # M31: MMAudio foley AmbienceProvider on RunPod
│   │   │   ├── placeholder_ambience.py # M31: free dev/test AmbienceProvider (brown noise)
│   │   │   ├── object_storage.py   # R2 (S3 API): SigV4 presigned URLs, put / get / delete (M25)
│   │   │   ├── gemini_music.py     # Lyria through the Interactions API (M20)
│   │   │   ├── google_oidc.py      # Google sign-in (OIDC via Authlib) (M21)
│   │   │   ├── gemini_keys.py      # the free key check (list one model) (M22)
│   │   │   ├── placeholder_music.py # free dev/test MusicProvider: a chord drawn with ffmpeg (M20)
│   │   │   └── factory.py          # the only place providers are picked / built
│   │   ├── media/
│   │   │   ├── ffmpeg.py           # build + run ffmpeg commands
│   │   │   ├── end_card.py         # M45: the Zoetale end card (assets/zoetale-end-card.mp4)
│   │   │   ├── probe.py            # ffprobe helpers (duration, dimensions)
│   │   │   ├── dialogue.py         # timing of a cartoon scene's lines and gaps (pure)
│   │   │   ├── ambience.py         # speech intervals and the ambience gain curve (pure, M19)
│   │   │   ├── driving_audio.py    # a lip-sync clip's driving audio: spans, ffmpeg args (pure, M25)
│   │   │   ├── speaker_masks.py    # M26: a lip-sync speaker's mask PNG from its box (pure)
│   │   │   ├── music.py            # music plan, looped ducked bed arguments (pure, M20)
│   │   │   ├── title_cards.py      # compilation title card arguments (pure, M18)
│   │   │   ├── loudness.py         # two-pass loudnorm: targets, report parser, filters (pure)
│   │   │   ├── image_metadata.py   # M29: strip EXIF / GPS / XMP / text from photos (pure)
│   │   │   ├── pitch.py            # M33: median pitch (YIN) of a speech file (numpy)
│   │   │   ├── speech_check.py     # M33: transcript vs text: skipped, extra, misread, cut off (pure)
│   │   │   ├── pronunciation.py    # M36: the pronunciation list applied to speech text (pure)
│   │   │   ├── thumbnails.py       # M36: 320 px JPEG thumbnails of stored images
│   │   │   ├── clip_frames.py      # M33: frames of a clip for its check (ffmpeg arguments)
│   │   │   └── subtitles.py        # merge per-scene SRTs; build SRT from sentences + duration
│   │   ├── workers/
│   │   │   ├── runner.py           # background job loop
│   │   │   ├── handlers.py         # job_type -> handler function
│   │   │   ├── video_handler.py    # generate_clip: start or resume RunPod operations, per segment (M17, M25)
│   │   │   ├── ambience_handler.py # M31: generate_ambience: started once, polled, stored, cancelled
│   │   │   ├── voice_sweeper.py    # periodic: expire candidates, delete released voices on Google
│   │   │   ├── export_sweeper.py   # periodic: delete series ZIPs older than EXPORT_MAX_AGE_HOURS (M18)
│   │   │   └── storage_sweeper.py  # M38: recount stale users every minute, everyone every 6 hours
│   │   ├── security/               # M22
│   │   │   ├── envelope.py         # AES-256-GCM envelope encryption, master keys (pure)
│   │   │   ├── passwords.py        # M40: scrypt password hashes, the length rule (pure)
│   │   │   ├── totp.py             # M40: RFC 6238 codes, base32 secrets, otpauth URIs (pure)
│   │   │   └── redaction.py        # mask API keys (M40: and admin passwords) in logs, errors, responses
│   │   ├── legal/                  # M22
│   │   │   ├── gemini_terms.md     # the Gemini terms users acknowledge (draft: lawyer review)
│   │   │   └── terms.py            # GEMINI_TERMS_VERSION + the text
│   │   ├── storage/
│   │   │   └── local.py            # path building, atomic writes
│   │   └── prompts/
│   │       ├── loader.py           # load_prompt(name)
│   │       ├── script_system.md
│   │       ├── episode_script_system.md # episode dialogue for a given cast
│   │       ├── cartoon_scene_characters.md  # the cast block of a cartoon scene's image prompt
│   │       ├── narration_scene_characters.md # M34: the same for a narration scene (its own style)
│   │       ├── character_image.md           # main design (front view) rules
│   │       ├── character_turnaround.md      # one turnaround view from the main design
│   │       ├── character_from_name.md       # draft a character from a name (M16)
│   │       ├── character_from_photos.md     # M29: describe a character from its photos
│   │       ├── character_photo_reference.md # M29: main design drawn from the photos
│   │       ├── character_library_reference.md # M29: a library character in the series' style
│   │       ├── voice_ranking.md             # rank prebuilt voices for a character (M16)
│   │       ├── motion_prompt.md             # a scene's motion prompt (M17)
│   │       ├── scene_rewrite.md             # rewrite one scene as the user instructs
│   │       ├── character_regions.md         # M26: find the shown characters' boxes on an image
│   │       ├── script_outline.md            # M33: hook, beats, landing, one line per scene
│   │       ├── speech_check.md              # M33: transcribe a speech file (for its check)
│   │       ├── clip_review.md               # M33: check six frames of a clip
│   │       ├── english_image_texts.md       # M34b: image prompts with non-English words, into English
│   │       ├── character_design_description.md # M34b: a character's look from its main design
│   │       └── image_style.md
│   ├── scripts/
│   │   ├── run_pipeline.py         # CLI: run the full pipeline without UI
│   │   ├── sample_all_voices.py    # one sentence with every prebuilt voice (paid; run by hand)
│   │   ├── quality_benchmark.py    # M33: five fixed scenarios to approved clips, one table (placeholders; --real is paid)
│   │   ├── fill_character_descriptions.py # M34b: missing looks from approved main designs (lists; --apply --real is paid)
│   │   ├── make_thumbnails.py      # M36: the missing image thumbnails (free; --apply writes them)
│   │   ├── set_admin_password.py   # M40: an admin's first password, or recovery (--reset-totp); free
│   │   └── try_video.py            # one clip from an image + prompt on a RunPod engine, prints the request (paid; run by hand)
│   ├── runpod-worker/              # M25: the RunPod worker image (not part of the app)
│   │   ├── Dockerfile              # FROM runpod/worker-comfyui:5.10.0-base + pinned custom nodes (M30: + sageattention; M31: + RIFE, MMAudio)
│   │   ├── install_nodes.py        # every custom node from its reviewed registry archive, sha256 checked (M31; WanVideoWrapper and VideoHelperSuite since 2026-11-18)
│   │   ├── handler.py              # RunPod handler: fetch inputs, run the workflow, PUT the MP4 (M31: or the FLAC)
│   │   ├── workflows.py            # the ComfyUI workflows (API format) + input, `tuning`, `finish` checks; M31 foley (pure)
│   │   └── extra_model_paths.yaml  # models on the network volume (/runpod-volume)
│   ├── docs/
│   │   └── runpod.md               # M25: deploying the RunPod engines and R2 by hand
│   └── tests/
│       ├── conftest.py
│       ├── fakes/                  # fake providers + Gemini HTTP stub (no real API calls)
│       ├── unit/
│       └── integration/
├── fe/             # frontend repository
│   ├── AGENTS.md                   # frontend UI, design-token, and i18n rules
│   ├── README.md
│   ├── .env.example
│   ├── package.json
│   ├── next.config.ts
│   ├── tsconfig.json
│   └── src/
│       ├── app/
│       │   ├── layout.tsx
│       │   ├── page.tsx                        # M46: always the landing ("Open studio" with a session cookie)
│       │   ├── sign-in/page.tsx                # M21: Google (or dev) sign-in; M40: the sign-in card as a page
│       │   ├── @modal/                         # M40: (.)sign-in: the card as a modal over the landing; null elsewhere
│       │   ├── confirm-age/page.tsx            # M21: "I am 18 or older"
│       │   ├── (public)/                       # M38: terms, privacy, refunds, acceptable-use, contact (drafts); M44: pricing
│       │   ├── robots.ts, sitemap.ts           # M38: from NEXT_PUBLIC_SITE_URL; M46: /app disallowed, public pages only
│       │   ├── manifest.ts                     # M39: the web app manifest (the 192 / 512 icons); M46: starts at /app
│       │   ├── icon.svg, favicon.ico, apple-icon.png # M39: from plans/brand/ (the SVG follows light / dark)
│       │   └── app/                            # M46: the studio, URLs /app/* (paths from lib/routes.ts)
│       │       ├── layout.tsx                  # AuthGate (and AppShell); robots noindex, nofollow
│       │       ├── page.tsx                    # Studio overview (counters, continue, recent work)
│       │       ├── account/page.tsx            # M22: key onboarding, terms, key, deletion; M38: storage bar, voice samples
│       │       ├── account/storage/page.tsx    # M38: "Free up space"
│       │       ├── billing/page.tsx            # M42: Plan & billing (was /account/billing)
│       │       ├── billing/checkout/[sessionId]/page.tsx # M42: the checkout's order and result
│       │       ├── characters/                 # M29: the user's character library
│       │       │   ├── page.tsx                # library gallery ("Start my library")
│       │       │   └── [characterId]/page.tsx  # a library character's studio
│       │       ├── locations/, music/, review/ # the user's locations, music, the review queue
│       │       ├── projects/
│       │       │   ├── page.tsx                # every narration project
│       │       │   ├── new/page.tsx
│       │       │   └── [projectId]/            # narration projects and episodes
│       │       │       ├── layout.tsx          # stage stepper (episode: series link, Reopen)
│       │       │       ├── script/page.tsx
│       │       │       ├── storyboard/page.tsx
│       │       │       ├── voiceover/page.tsx
│       │       │       ├── animation/page.tsx  # clips, motion prompts, cost (M17)
│       │       │       ├── music/page.tsx      # a narration project's music library
│       │       │       └── render/page.tsx
│       │       └── series/
│       │           ├── page.tsx                # every series
│       │           ├── new/page.tsx
│       │           └── [seriesId]/
│       │               ├── layout.tsx          # series header + tabs
│       │               ├── episodes/page.tsx   # setup checklist + episodes
│       │               ├── episodes/new/page.tsx # cast picker
│       │               ├── characters/page.tsx
│       │               ├── characters/[characterId]/page.tsx # character studio
│       │               ├── locations/page.tsx  # the series locations
│       │               ├── music/page.tsx      # music library and defaults (M20)
│       │               ├── export/page.tsx     # ZIP download, compilations (M18)
│       │               └── settings/page.tsx
│       ├── components/
│       │   ├── ui/                             # generic: button, card, badge, field, spinner, icon (line icon set)
│       │   ├── app-shell.tsx                   # sidebar (wide) / top bar + drawer (narrow)
│       │   ├── brand.tsx                       # M39: the Unfold mark, the logo, LogoSting (once), LogoLoader (full-page loading)
│       │   ├── zoe.tsx, zoe/                   # M45: Zoe the mascot (poses generated by scripts/generate-zoe.mjs)
│       │   ├── end-card-note.tsx               # M45: "Zoetale end card ({plan} plan)" + "Upgrade to remove"
│       │   ├── gifts.tsx                       # M47: the gift pop-up, "Redeem a gift code"
│       │   ├── theme-provider.tsx              # theme context; the `theme` cookie
│       │   ├── theme-switcher.tsx              # dark / light / system
│       │   ├── page-header.tsx                 # top-level page title block, page column
│       │   ├── media-frame.tsx                 # black viewer surface with crop marks
│       │   ├── stage-track.tsx                 # five-segment stage progress
│       │   ├── landing/                        # landing page; M38: request-access form, public chrome; M44: hero mockup, how it works, Try it, pricing, FAQ
│       │   ├── selection-bar.tsx               # M38: bulk selection on the projects, series, episodes lists
│       │   ├── deletion-dialogs.tsx            # M38: delete dialogs with the space freed (bulk and single)
│       │   ├── cleanup-page.tsx                # M38: "Free up space"
│       │   ├── storage-bar.tsx                 # M38: used / limit
│       │   ├── stage-stepper.tsx               # the five stages as one track above a project
│       │   ├── scene-script-editor.tsx
│       │   ├── scene-image-card.tsx
│       │   ├── scene-audio-row.tsx
│       │   ├── scene-clip-card.tsx             # M17
│       │   ├── animation-stage.tsx             # M17: the Animation page (narration and episodes)
│       │   ├── clip-version-history.tsx        # M17
│       │   ├── story-outline.tsx               # M33: the script's outline (read-only)
│       │   ├── recurring-subjects.tsx          # M33: edit recurring subjects and their scenes
│       │   ├── narration-cast.tsx              # M34: form picker, Script cast panel, scene toggles
│       │   ├── character-usage.tsx             # M34: a library character's "Used in"
│       │   ├── quality-mode-fields.tsx         # M33: quality mode, two candidates, the price line
│       │   ├── project-quality-settings.tsx    # M33: a narration project's quality mode (Animation page)
│       │   ├── regenerate-reason-field.tsx     # M33: "Why regenerate?" chips and note
│       │   ├── speech-review-notes.tsx         # M33: what the speech checks found
│       │   ├── clip-review-panel.tsx           # M33: clip issues with their frames
│       │   ├── end-frame-panel.tsx             # M33: a scene's end frame on the clip card
│       │   ├── clip-preview-player.tsx         # clip + voiceover in sync, as the render cuts it
│       │   ├── video-settings-fields.tsx       # M17: engine and its price (M27), resolution, mouths, limit
│       │   ├── spending-summary.tsx            # M17: "Spent: $X"
│       │   ├── episode-*-stage.tsx             # an episode's Script / Storyboard / Voiceover
│       │   ├── character-studio.tsx            # M29: library mode, save to library, update banner
│       │   ├── character-photos.tsx            # M29: from photos form, photos panel
│       │   ├── library-picker.tsx              # M29: "Add from library"
│       │   ├── library-page.tsx                # M29: the library pages
│       │   ├── voice-suggestions-panel.tsx     # M16: suggested voices with samples
│       │   ├── voice-gallery.tsx               # every voice picker: radios + a sample to hear each
│       │   ├── tts-provider-choice.tsx         # M28: Gemini / ElevenLabs radios (when both are offered)
│       │   ├── cast-picker.tsx
│       │   ├── series-locations.tsx            # the Locations tab
│       │   ├── scene-location.tsx              # an episode scene's location, save image as one
│       │   ├── auth-gate.tsx                   # M21: sign-in redirects, user menu
│       │   ├── language-switcher.tsx           # interface language (header, sign-in, 18+ pages)
│       │   ├── sign-in-page.tsx                # M21: sign-in and 18+ pages (M40: on the card)
│       │   ├── sign-in-card.tsx                # M40: the card (media, options, "Last used", modal / page)
│       │   ├── account-page.tsx                # M22: the Account page
│       │   ├── status-badge.tsx
│       │   ├── error-state.tsx                 # M41: ErrorState (page / section), the error ID, auto-retry
│       │   ├── connection-banner.tsx           # M41: "Connection lost" / "Back online" (/health with backoff)
│       │   ├── not-found-state.tsx             # M41: the not-found card (app/not-found.tsx)
│       │   ├── series-export.tsx               # M18: the Export tab (ZIP card + compilations)
│       │   ├── zip-export-card.tsx             # M18
│       │   ├── compilation-card.tsx            # M18: render, progress, approve, edit, delete
│       │   ├── compilation-editor.tsx          # M18: title, episodes (drag / arrows), title cards
│       │   ├── job-progress-bar.tsx            # M18
│       │   └── video-player.tsx
│       ├── i18n/                               # interface languages (en, az)
│       │   ├── locales.ts                      # LOCALES, default, native names, the cookie (pure)
│       │   ├── messages/
│       │   │   ├── en.ts                       # the English catalogue + the `Messages` type
│       │   │   ├── az.ts                       # the Azerbaijani catalogue (`ordinal`: "3-cü")
│       │   │   └── index.ts                    # getMessages(locale), LANGUAGE_CODES
│       │   ├── locale-provider.tsx             # LocaleProvider, useMessages(), useLocale()
│       │   ├── server.ts                       # getServerLocale / getServerMessages (cookie)
│       │   └── format.ts                       # dates and lists in the interface language (pure)
│       ├── lib/
│       │   ├── api-client.ts                   # fetch wrapper, error handling (M41: request id, Retry-After, NetworkError)
│       │   ├── routes.ts                       # M46: every studio path (/app/...), isStudioPath, the old addresses' redirects
│       │   ├── describe-error.ts               # M41: any failure → kind, title, body, actions (en, az)
│       │   ├── characters.ts                   # readiness, reference budget (pure)
│       │   ├── dialogue.ts                     # line gaps, "Play all" queue (pure)
│       │   ├── jobs.ts                         # waitForJob: a form waiting for a short job
│       │   ├── video.ts                        # M17: costs, plan labels, clip blockers (pure)
│       │   ├── deletion.ts                     # M38: deletion previews, cleanup labels (pure)
│       │   ├── site.ts                         # M38: site and admin URLs
│       │   ├── last-sign-in.ts                 # M40: the `last_sign_in` cookie ("Last used", pure)
│       │   ├── gifts.ts                        # M47: "Later", `?gift=`, whether credits can be bought (pure)
│       │   ├── export.ts                       # M18: episode numbers, reorder, ZIP expiry (pure)
│       │   ├── clip-preview.ts                 # preview timeline + PreviewSync (pure, tested)
│       │   ├── theme.ts                        # THEMES, default (dark), the cookie (pure)
│       │   ├── theme-server.ts                 # getServerTheme (cookie)
│       │   └── query-keys.ts
│       ├── hooks/
│       │   ├── use-project.ts
│       │   ├── use-series.ts                   # series, characters, series job polling
│       │   ├── use-library.ts                  # M29: library, copies, photos
│       │   ├── use-script-outline.ts           # M33: the latest script job's outline
│       │   ├── use-auth.ts                     # M21: me, sign in / out, 18+
│       │   ├── use-account.ts                  # M22: terms, key, account deletion
│       │   ├── use-deletion.ts                 # M38: bulk delete, previews, cleanup, storage
│       │   ├── use-voice-samples.ts            # play prebuilt voice samples, making missing ones
│       │   ├── use-episode.ts                  # cast, lines, line audio, reopen
│       │   ├── use-animation.ts                # M17: estimates, clips, motion prompts, spending
│       │   ├── use-export.ts                   # M18: ZIP export, compilations
│       │   └── use-job-polling.ts
│       └── types/
│           └── api.ts                          # generated from OpenAPI
├── admin-fe/          # M38: admin panel repository (port 3001)
│   ├── AGENTS.md                   # admin UI, token, and i18n rules
│   ├── .env.example                # NEXT_PUBLIC_API_BASE_URL, API_PROXY_TARGET, NEXT_PUBLIC_APP_URL
│   └── src/
│       ├── app/                    # sign-in (M40: password, then the code), overview (/), users
│       │                           # (+ [userId]), access, jobs, projects/[projectId] (read-only),
│       │                           # costs, audit, security (M40: password, TOTP); M43's business
│       │                           # pages; gifts (M47)
│       ├── components/             # admin-shell, admin-gate, cost-chart (plain SVG), brand.tsx (M39: the studio's copy), pages/, ui/
│       ├── hooks/use-admin.ts      # every admin query and mutation
│       ├── i18n/                   # en, az (the frontend's pattern)
│       ├── lib/                    # api-client (admin cookies, CSRF), costs, money, jobs
│       └── types/api.ts            # generated from the backend's OpenAPI schema
├── README.md, LICENSE
└── CLAUDE.md                                   # this file: the architecture spec
```

---

## 4. Naming conventions

### General
- Use full English words. No abbreviations except well-known ones (`id`, `url`, `api`, `tts`, `db`).
- Booleans read as questions: `is_current`, `has_audio`, `isApproved`.
- Units in names when ambiguous: `duration_ms`, `timeout_seconds`, `width_px`.

### Python (backend)
| Thing                | Style               | Example                         |
|----------------------|---------------------|---------------------------------|
| Modules / files      | `snake_case`        | `storyboard_service.py`         |
| Functions, variables | `snake_case`        | `generate_scene_image()`        |
| Classes              | `PascalCase`        | `SceneImageProvider`            |
| Pydantic DTOs        | `PascalCase` + suffix | `SceneRead`, `SceneUpdate`, `ProjectCreate` |
| Constants            | `UPPER_SNAKE_CASE`  | `MAX_SCENES_PER_PROJECT`        |
| Enums                | `PascalCase` class, `snake_case` string values | `AssetStatus.pending_approval` |
| Private helpers      | leading underscore  | `_build_zoompan_filter()`       |

### TypeScript (frontend)
| Thing                  | Style              | Example                        |
|------------------------|--------------------|--------------------------------|
| Files and folders      | `kebab-case`       | `scene-image-card.tsx`         |
| React components       | `PascalCase`       | `SceneImageCard`               |
| Hooks                  | `camelCase`, `use` prefix | `useJobPolling`         |
| Functions, variables   | `camelCase`        | `approveScene`                 |
| Types / interfaces     | `PascalCase`, no `I` prefix | `Scene`, `ProjectStage` |
| Constants              | `UPPER_SNAKE_CASE` | `POLL_INTERVAL_MS`             |

### Database
- Tables: `snake_case`, **plural** (`projects`, `scenes`, `image_assets`).
- Columns: `snake_case`, singular. Foreign keys: `<singular_table>_id` (`project_id`).
- Timestamps: `created_at`, `updated_at` (UTC, ISO 8601).
- Constraint/index names follow the SQLAlchemy naming convention set in `db/base.py`:
  `ix_%(column_0_label)s`, `uq_%(table_name)s_%(column_0_name)s`,
  `fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s`, `pk_%(table_name)s`.

### REST API
- Prefix: `/api/v1`.
- Resource paths: **plural nouns, kebab-case** (`/api/v1/projects/{project_id}/scenes`).
- Actions that are not CRUD use a verb sub-path with `POST`: `/approve`, `/regenerate`.
- JSON field names: `snake_case` everywhere (backend and frontend types). Do not convert case.
- IDs: UUID v4 strings.

### Git
- Branches: `feat/<short-topic>`, `fix/<short-topic>`, `chore/<short-topic>`.
- Commits: Conventional Commits — `feat(storyboard): add regenerate endpoint`.
- Small commits, one logical change each. Never commit `.env` or `storage/`.

### Environment variables
- `UPPER_SNAKE_CASE`. Frontend-exposed variables must start with `NEXT_PUBLIC_`.

---

## 5. Domain model

```
Project (narration, standalone)
Project 1 ── * Scene 1 ── * ImageAsset   (versions; exactly one is_current)
                      1 ── * AudioAsset   (versions; exactly one is_current)   narration only
                      1 ── * DialogueLine 1 ── * LineAudioAsset (versions)     episodes only
                      * ── * Character    (via SceneCharacter: shown in the image, ordered)
                      1 ── * VideoClipAsset (versions; exactly one is_current)       (M17)
                                1 ── * VideoOperation (one paid generation per segment)
Project 1 ── * RenderAsset                (versions; exactly one is_current)

Series 1 ── * SeriesStyleImage            (uploaded style references, not versioned)
Series 1 ── * Character 1 ── * CharacterDesignAsset (versions per view; one is_current per view)
                        1 ── * VoiceSuggestion (suggested voices with samples)     (M16)
Series 1 ── * Project (episode, format = cartoon)
Project (episode) * ── * Character        (via EpisodeCharacter: the cast, ordered)
Project (narration) * ── * Character      (library characters, via ProjectCharacter: ordered) (M34)
Series 1 ── * Compilation * ── * Project  (via CompilationEpisode, ordered)         (M18)
Compilation 1 ── * CompilationRenderAsset (versions; exactly one is_current)       (M18)
DesignedVoice  (every Voice Design voice the app created; outlives its character)
VoiceReplacement (persisted notice of an automatic voice change)                  (M15)
Job        (background work; references project / series / scene / asset)

Series 1 ── * MusicTrack  (the series' music library: intro / bed / outro)          (M20)
User 1 ── * Series, Project, Job, GenerationCost, DesignedVoice, VoiceReplacement
                          (`owner_id` on every root; children belong to their root) (M21)
User 1 ── * Session       (server-side sign-in sessions)                             (M21)
User 1 ── 0..1 UserApiKey (the user's Gemini key, envelope-encrypted)               (M22)
User 1 ── * UserAcknowledgement (18+ at sign-in (M21), versioned Gemini terms (M22))
```

`ProjectFormat` — `narration` (a standalone project, one narrator per scene) or `cartoon` (an
**episode**: `series_id` is set, characters speak dialogue lines; a line whose `character_id` is
null is spoken by the narrator). `format = cartoon` exactly when `series_id` is set; the format of
an existing project never changes. Narration projects keep every setting on their own row, as
before.

### Series

A series holds the **standards** every episode inherits (§6 `series`). Episode rows do not copy
them: code reads a project's settings only through `effective_settings(project)`
(`services/project_settings.py`), which returns the series value unless the episode overrides it
(narration projects: their own row).

| Standard                              | Episode may override? | Why                                    |
|---------------------------------------|-----------------------|----------------------------------------|
| `target_episode_duration_seconds`     | yes (`target_duration_seconds`) | Only shapes the script length. |
| `is_subtitles_enabled`                | yes                   | Only the render's default "Burn in subtitles". |
| `style_prompt`, style reference images | no                   | Every episode must share the look.     |
| `aspect_ratio`                        | no                    | Character designs are made in it.      |
| `language`                            | no                    | Voices and dialogue are chosen for it. |
| `tts_provider`, `voice_name`, `narration_style` | no          | Characters' voices belong to the provider; the narrator is part of the show. |
| `world_description`, `tone`, `target_audience` | no           | Script writer inputs shared by the show. |
| `video_resolution`, `mouth_motion` (M17) | no             | One look per show; the resolution also sets the render size. M27: `mouth_motion` defaults to `closed`. |
| `spending_limit_usd` (M17)            | no                    | One budget per show.                   |
| `quality_mode`, `image_candidates` (M33) | no                 | One quality and price policy per show. |

M27 removed `video_model_tier` (Veo's) and `video_engine` (M25): the AI clip engine is the
server's `VIDEO_PROVIDER`, not a standard.

An episode's own fields are `title`, `topic` (its synopsis), and the two overrides.

Changing series standards (`PATCH /series/{series_id}`):
- `title`, `world_description`, `tone`, `target_audience`, `style_prompt`, style reference images,
  `video_resolution`, `mouth_motion`, and the defaults `target_episode_duration_seconds` /
  `is_subtitles_enabled` apply to generations started afterwards; nothing is invalidated (as
  `style_prompt` of a narration project). A clip made at another resolution stays valid; the
  render scales every clip to the current render size.
- `language` and `aspect_ratio` are `409` once the series has a character design version or an
  episode with scenes.
- `voice_name`, `narration_style`: the invalidations below, applied to every episode **in
  progress**.
- `tts_provider` (M28: `gemini` or `elevenlabs`; `services/tts_provider_change.py`): the
  narrator gets the `voice_name` sent with it when the new provider has it, otherwise a default
  voice of it; every character whose voice the new provider lacks gets a default voice of it
  (`pick_character_voices`); each such change is a visible voice replacement (reason
  `tts_provider_changed`) with the usual voice-change invalidations (episodes in progress;
  completed ones are frozen). The characters' open voice suggestions are discarded and their
  Voice Design candidates released (they belong to the old provider). `409` while a
  `suggest_voices` or `design_voice` job of the series is queued or running; `403
  engine_not_allowed` for ElevenLabs and a role that may not use the platform engines.
  Switching back gives default voices again, never the old ones.

### Characters (series level)

A character belongs to its series and may appear in any episode of it. Fields: `name` (unique per
series ignoring case, never `narrator`), `personality`, `visual_description` (English), `voice_name`
(a voice of the series' `tts_provider`), `voice_style`, `voice_design_prompt`. At most
`MAX_CHARACTERS_PER_SERIES` (12) characters per series.

**From a name (M16).** The user may type only a name or a short phrase in the series language
("Quzu", "qara quzu", "canavar"). A `draft_character` job asks Gemini for a `CharacterDraft`
(`name` in the series language, `personality` in the series language, English
`visual_description`, and a short `voice_style`) that fits the series standards (world, tone,
audience, style prompt) and does not repeat an existing character. The draft is the job's
`result`; nothing is created until the user saves it (edited or not) with the normal
`POST /series/{series_id}/characters`, so name rules apply unchanged.

**Voice suggestions (M16).** A `suggest_voices` job asks Gemini to rank the prebuilt Gemini TTS
voices (name + description) for the character and keeps the best `VOICE_SUGGESTION_COUNT` (3),
each with a one-line reason, plus one short in-character sample line in the series language. Each
suggested voice speaks that line (with the character's `voice_style`); the samples are
`VoiceSuggestion` rows (not versioned). Optionally (`include_designed_voice: true`, Gemini Voice
Design available) it also queues a `design_voice` job with the same sample line: a normal Voice
Design candidate (§8). The user listens and picks one: picking a suggestion sets `voice_name`
(the usual voice change and invalidations, §5), picking the designed candidate is the existing
"Use this voice". Either way only that **suggestion round** is closed: its other suggestions
are discarded and the Voice Design candidate the round asked for is released (unless it is the
one picked). Candidates designed separately with "Design a voice" stay open (they still expire
after `VOICE_CANDIDATE_MAX_AGE_DAYS`). A new suggestion request discards the previous open
suggestions; the previous round's candidate stays open as a normal candidate.

Its look is a set of **design views** (`CharacterView`), each a versioned `CharacterDesignAsset`
approved separately:
1. `main` — the main design, which **is** the front view: made from `style_prompt` + style
   reference images + `visual_description` (no character reference), and its prompt asks for
   "front view, full body, neutral pose, plain background" so it is a good base for the turnaround.
2. `three_quarter`, `side`, `back` — the **turnaround**, each made with the approved
   current `main` design as reference (+ style reference images). Turnaround generation is `409`
   while `main` is not `approved`.

A character is **ready** (`is_character_ready`, derived, never stored) when its `main` and all three
turnaround views have an `approved` current version and its `voice_name` is valid for the series'
`tts_provider`. There is no character status column.

A character can be **archived** (`archived_at`): it stays in the casts (and lines, scenes) of the
episodes that already have it, but cannot join a cast (new episode or `POST .../cast`: `409`) until
it is unarchived. Archiving invalidates nothing. The UI lists archived characters apart and shows
them disabled in the cast picker.

**Character library (M29, `services/library_service.py`, `plans/milestones/M29/M29-decisions.md`).** Each user
has at most one library: a hidden series (`series.is_library`, one per owner: a partial
unique index) created by `POST /library` (`{language}`, the interface language; idempotent)
or by the first "Save to library". It is never listed with the series (`GET /series`), cannot
have episodes (`409`), and holds at most `LIBRARY_MAX_CHARACTERS` (30) characters
(`check_room`; series keep 12). Its characters are ordinary characters, made, designed,
voiced, and approved through the usual series routes with the library's `series_id`, plus
their own `style_prompt` (nullable; `422` on a series character): a library character's
design prompt takes it instead of the series style. Changing it invalidates nothing.
- **Into a series: a copy** (`POST /series/{series_id}/characters/from-library`,
  `{library_character_id, look, name?}`). It is a new series character with
  `library_character_id` (`SET NULL`) and the name, personality, look, and voice style. The
  voice is kept when the series' provider has it and it is not a Voice Design voice (one is
  never shared: releasing it would delete it under the other character); otherwise the
  series' default. `library_snapshot` records the library views used (`[{"view", "id"}]`).
  - `look = series_style` (default) queues a new `main` drawn in the series' style, sending
    the library views as references (`reference_snapshot` type `library_design`); the
    turnaround follows as usual.
  - `look = library` copies the approved library views (hard links) as new versions,
    `pending_approval` (type `copied_design`).

  `409` without an approved library `main` or in a full series; `422` for a name taken in
  the series or a character outside the library; another user's is `404`.
- **Library changed.** `is_library_changed` (derived) is true when the library character's
  approved current views differ from the copy's `library_snapshot`; the studio offers
  `POST /characters/{id}/library/update` (`{look}`), which does the same on the copy. The new
  versions invalidate like any new design version (the rows below); completed episodes stay
  frozen. Nothing ever updates by itself.
- **Save to library** (`POST /characters/{id}/save-to-library`, `{name?}`): a library copy of
  a series character with the series' style prompt; the voice kept when it is a prebuilt
  Gemini voice; its approved views copied as approved versions (`generating` →
  `pending_approval` → `approved`, `copied_design`). `409` without an approved `main` or in a
  full library, `422` for a name taken there.

**Characters from photos (M29, `services/character_photos.py`).** A character (series or
library) may have 1–3 photos (`character_photos`: PNG, JPEG, or WEBP detected from the
content, at most `STYLE_IMAGE_MAX_BYTES` each; not versioned). Every upload needs
`likeness_consent=true` (M52: "I have the permission of every person in these photos to use
their likeness", `require_likeness_consent` in `app/legal/terms.py`; `422`
`likeness_consent_required` otherwise, nothing stored), recorded on each photo as
`likeness_consent_at` (migration 0063; older photos got their upload time) and as
`photo_rights_confirmed_at`; the first one sets `characters.source = photo`. Metadata is
stripped in the request, in pure Python (`media/image_metadata.py`: no ffmpeg in requests),
before anything is written: JPEG keeps only JFIF, ICC, and Adobe segments plus a minimal
EXIF holding the orientation (also stored as `orientation`); PNG keeps the critical and
colour chunks; WEBP drops `EXIF` and `XMP ` and fixes its flags and size. A file that does
not parse is `422`. Jobs make a photo upright with ffmpeg (`-noautorotate`, explicit
transforms; `services/photo_images.py`) before sending or using it.
- `POST /series/{series_id}/characters/from-photos` (multipart `name`, `files`,
  `likeness_consent`) creates the character and queues a `describe_character_photos` job; so
  does `POST /characters/{id}/photos` (more photos, at most 3 in all, `409` beyond) and
  `POST /characters/{id}/photos/describe` ("Describe again"). The job (text provider,
  `character_from_photos.md`, a `CharacterDraft` as its `result`) fills the look,
  personality, and voice style only where still empty and only before a main design exists,
  so it invalidates nothing; otherwise the UI offers "Use this description", a normal edit.
- The main design of a character with photos sends them as its references (type
  `character_photo`, with `character_photo_reference.md`): drawn from the photos, in the
  style. "Use as main design" (`POST /characters/{id}/designs/main/from-photo`,
  `{photo_id}`) is the photo as it is: a free `import_character_photo` job makes it upright
  and fits it, uncropped, on white into the series' frame (1920×1080 / 1080×1920) as a new
  main version.
- Deleting a photo is `409` while a main design is generating. Gemini may refuse photos of
  real people or minors: the reason shows on the failed version, as for any permanent error.

**A missing look (M34b, `services/design_description.py`).** A character whose look has no
letter (empty, or "." typed to get past a form) and whose current `main` is approved gets
its look from that design: a `describe_character_design` job (`target_id` = the character;
one small multimodal text call, `character_design_description.md`: English, 30–70 words,
no art style, pose, background, or name), reserved like other text work. It is queued by
itself (best effort: skipped while one runs, without the user's key, or past the budget)
when a main design is approved, when a library character without a look is copied into a
series (for the library character; the copy gets its own on its approval), and when a
character is saved to the library. It writes only a look that is still missing and only
for the approved main it was queued for, so it invalidates nothing. The character form
asks for a look only while there is no main design, and a look change that would send an
approved or waiting main and its turnaround to draft asks first ("This sends the main design
and its turnaround back to draft. Continue?"; the same for "Use this description").
`scripts/fill_character_descriptions.py` lists the characters made before (and the price);
`--apply --real` fills them with Gemini (paid; run by hand), running only its own jobs.

### Library characters in narration projects (M34)

`services/project_cast.py`, `plans/milestones/M34/M34-decisions.md`. A narration project has a **library
cast** (`project_characters`, ordered, `Project.library_cast`; empty for episodes, whose cast
stays `episode_characters`): 0–4 (`MAX_NARRATION_CAST`) characters of the owner's library,
visual only (no lines, no voices, no copy).
- **Joining** (`POST /projects/{id}/cast`, or `character_ids` on `POST /projects`): a library
  character of the owner, not archived, whose current `main` is approved. Another user's is
  `404`; a series character (even one's own) `422`; main not approved, archived, already in
  the cast, or a full cast `409`. Removing one is `409` while a scene shows it, while a
  script job runs, or while the render generates.
- **Scenes** show cast members (`scene_characters`, at most 4; `PATCH /scenes/{id}`
  `character_ids`, `422` for anyone outside the cast). The script writer (outline, script,
  review, the user's own words' image prompts) gets the cast and answers each scene's
  `character_names` (validated against the cast, retried once; it never invents one). A
  recurring subject named like a cast member is dropped and its scenes show the character.
  Split copies a scene's characters; merge keeps the first scene's; dubbing copies the
  cast and the scenes' characters. The placeholder shows the first cast member everywhere.
- **Images** (§8 "Stage 2"): a shown character needs an approved `main` (`409` otherwise);
  its approved views are sent first, scene 1's approved image after them.
- **Look (M34b)**: each cast member has a `look` (`CastLook`): `project_style` (the
  default when the project has a style prompt) keeps the character's identity (face, hair,
  body, clothes, colours) from its views but draws it in the project's style, quoting the
  style prompt; `library` draws it as its views show it (the default without a style
  prompt; the image check is told so, not to flag that style). `POST /projects/{id}/cast`
  takes an optional `look`; `PATCH /projects/{id}/cast/{character_id}` (`{look}`) changes
  it (rows below; `404` for a character outside the cast, `422` for an episode).
- **Invalidations** (rows below): the library's `SeriesScope` also loads (and locks, after
  the library) the narration projects in progress that cast its characters
  (`narration_projects`, `projects_showing`), so a library look reaches them like an
  episode's. Completed narration projects are never touched (there is no narration
  reopen). Voices and names change nothing in them.
- **Usage**: `GET /characters/{id}/usage` lists a library character's series copies and the
  narration projects casting it (only the owner's); the library studio shows it as "Used in".

### Locations (series level)

A **location** is a place the series keeps coming back to: a name (unique per series, ignoring
case), an English description, and one reference image, uploaded or saved from an episode
scene's approved image. At most 20 per series; not versioned, not approved (a new image is a
new location; renaming or redescribing applies to generations started afterwards). An episode
scene may be set in one (`scenes.location_id`, `PATCH /scenes/{id}`; 422 for a narration
scene or another series' location): its image prompt gets "Setting (shown in the setting
reference image): name: description", and the location image is sent first among the object
images (it does not count against `IMAGE_MAX_CHARACTER_REFERENCES`; `reference_snapshot`
entry of type `location`). Changing a scene's location sends its image back to `draft` (like
its image prompt). Deleting a location is `409` while a scene is set in it.

### Episodes

An episode is created inside a series (`POST /series/{series_id}/episodes`) with a **cast**: 0–6
characters of the series (`episode_characters`, ordered), each **ready** when added. With no
cast the narrator speaks every line and scenes show no characters (an ad or a channel episode
without recurring characters). The script
writer gets the series standards and the cast (names, personalities, looks) and writes dialogue
only for the cast (§8). Line speakers and scene characters must belong to the cast (`422`).
Adding a ready character to the cast is allowed while scenes can change; removing one is `409`
while it speaks a line or is shown in a scene.

A cast member that stops being ready (e.g. its main design is regenerated) stays in the cast;
image generation for a scene that shows it is `409` ("not ready") until every design view of it is
approved again.

### Status enums

`ProjectStage` — where the project is in the pipeline, the same for both formats
(characters are prepared at series level, so episodes have no Characters stage):
`script` → `storyboard` → `voiceover` → `animation` (M17) → `render` → `completed`.

`ContentStatus` — shared by scene script text, image assets, audio assets, video clip assets (M17),
render assets, compilation render assets (M18), character design views, and line audio:

| Value              | Meaning                                         |
|--------------------|-------------------------------------------------|
| `draft`            | Exists but is not ready for review (or was invalidated). |
| `generating`       | A background job is producing it.               |
| `pending_approval` | Ready for the user to review.                   |
| `approved`         | User approved; downstream stages may use it.    |
| `failed`           | Generation failed; `error_message` is set.      |

`JobStatus`: `queued` → `running` → `succeeded` | `failed`; `running` → `queued` for retries and crash recovery (§9).

### State machine rules

All transitions go through `services/state_machine.py`. **No other code writes a status column
directly**, with one exception: an Alembic data migration may, when the new code could not load
the old rows (e.g. the edge-tts removal, M15). Such a migration applies the §5 rules, and its
planning step is a pure function with tests.
Invalid transitions raise `InvalidTransitionError` → HTTP `409 Conflict`.

Allowed `ContentStatus` transitions:
```
draft            → generating
generating       → pending_approval | failed
failed           → generating
pending_approval → approved | generating (regenerate) | draft (edited)
approved         → draft (invalidated or edited) | generating (regenerate)
                   | pending_approval (scene script edited — script_status only)
```

`approved → pending_approval` exists **only** for a scene's `script_status` when the user edits its
narration (episode: its dialogue lines). Editing `image_prompt` never changes `script_status`. Image, audio, and render assets
never use it. Editing a narration that is already `pending_approval` keeps it `pending_approval`
(no transition).

`draft → pending_approval` exists **only** for restoring an older asset version
(`set_restored_asset_status`): a non-current version that finished generating (has a file, status
`draft`) becomes current again and goes back to review; its old approval is never restored. The
previous current version is invalidated as on regenerate (`approved`/`pending_approval` → `draft`,
cascading to the render and project stage); restoring while it is `generating` is `409`.

Stage gates:
- The project advances from `script` to `storyboard` only when **every** scene's script is
  `approved` (episode: and every scene has at least one line; approving a scene without lines is `409`).
- Same rule for `storyboard` → `voiceover` (every scene has an approved current image),
  `voiceover` → `animation` (every scene has approved current audio; episode: every line of every
  scene has approved current line audio), and `animation` → `render` (M17: every scene has an
  approved current clip whose `reference_snapshot` is the scene's current image and whose planned
  length covers the scene's current audio duration, `covers_duration` in `clip_planning.py`;
  M25: a lip-sync clip must also have been made from the scene's current speech, its
  `driving_audio` entries equal to the current audio versions, `is_driven_by_current_speech`).
- The project reaches `completed` when the current render is `approved`.
- Moving **forward** is explicit: the UI "Continue" button calls `advance_stage()`, which checks the gate
  for the current stage and raises `InvalidTransitionError` (→ `409`) if it is not met.
- Moving **back** is automatic, as a result of invalidation (see below).

### Invalidation rules (downstream staleness)

| User action                         | Effect                                                          |
|-------------------------------------|-----------------------------------------------------------------|
| Edits a scene's `narration`         | That scene's `script_status` → `pending_approval`; its current audio → `draft`. |
| Edits a scene's `image_prompt`      | Its current image → `draft`. `script_status` stays as it is: `image_prompt` is a storyboard input, not script text, so the project never moves back to `script` for it. |
| Adds, deletes, or reorders scenes   | Current render → `draft`.                                       |
| Splits a scene                      | Narration: the original keeps its image; its shorter narration → script `pending_approval`, audio `draft`; the new scene (same image and motion prompts, no media) waits for review. Episode: the lines from the split point move to the new scene as new lines without audio (same characters shown). Current render → `draft`. |
| Merges a scene with the next        | The next scene is deleted with its media; its narration (episode: lines as new lines without audio, at most 8; its characters join, image → `draft`) is appended; script → `pending_approval`, audio → `draft`, render → `draft`. `409` while the next scene has media generating. |
| Any image, audio (scene or line), or clip changes status away from `approved` | Current render → `draft`. |
| A scene's current image leaves `approved` (M17) | Its current clip → `draft` (the clip starts from that image). |
| Edits a scene's `motion_prompt` (M17) | Its current clip → `draft`; nothing else.                      |
| Approves a scene's audio (episode: the last unapproved line of a scene) and the new audio duration no longer fits the current clip's plan (M17) | That clip → `draft`, reason `audio_duration_changed`. A duration the clip still covers (trim or slow-down within `VIDEO_MAX_SLOWDOWN`) keeps it. |
| Changes a narration project's `voice_name`, `narration_style`, or `tts_provider` | Every scene's current audio → `draft`. "Regenerate all audio" (`include_existing: true`) stays available. |
| Changes a series' `voice_name` or `narration_style` | Episodes in progress: the narrator lines' audio → `draft`. |
| Changes a series' `tts_provider` (M28) | The narrator and every character whose voice the new provider lacks get a voice of it (visible replacements, `tts_provider_changed`); episodes in progress: their lines' audio → `draft`; open voice suggestions discarded, Voice Design candidates released. |
| Episode: edits a line's `text` or speaker | The scene's `script_status` → `pending_approval`; the line's current audio → `draft`. |
| Episode: edits a line's `style`     | The line's current audio → `draft`; `script_status` stays (a voiceover input). |
| Episode: edits a line's `audio_tags` (M28) | ElevenLabs series: as a `style` edit. Gemini series: nothing (Gemini ignores tags). |
| Episode: adds, deletes, or reorders lines | The scene's `script_status` → `pending_approval`; current render → `draft`. M25: a lip-sync clip of the scene → `draft`, reason `lines_changed` (its lips follow the lines at their offsets). |
| Approves a scene's new audio (episode: the last unapproved line of a scene) whose current clip is a lip-sync clip made from other speech (M25) | That clip → `draft`, reason `audio_changed`, even when the length still fits. While a lip-sync clip is `generating`, edits that change its speech are `409`. |
| Changes a scene's `clip_source` (M25; the M25 `video_engine` setting was removed in M27) | Nothing (applies to clips started afterwards). M26: switching a scene with several characters to `lip_sync` queues a detection of their boxes when its image is approved and has none. |
| Changes the characters' boxes on a scene's current image (M26: edited, or detected again) | A lip-sync clip of the scene made with other boxes → `draft`, reason `regions_changed`. `409` while a detection of the image or the clip is running. A new image version starts without boxes. |
| Episode: changes a scene's `character_ids` | Its current image → `draft`; `script_status` stays. |
| Changes a character's `voice_name` or `voice_style` (incl. Voice Design) | Episodes in progress: the current audio of all its lines → `draft`. |
| Changes a character's `visual_description` | Its `main` design → `draft`, which cascades as the next row. |
| A character's current `main` design leaves `approved` (regenerate, restore, edit) | Its three turnaround views → `draft`, and the images of the scenes it appears in (episodes in progress) → `draft`. |
| A character's current `main` or turnaround view leaves `approved` | Episodes in progress: the images of the scenes the character appears in → `draft`. |
| Renames a character                 | Episodes in progress: current render → `draft` (subtitles show speaker names). |
| Adds a character to the series      | Nothing.                                                        |
| Copies a library character into a series, or saves one to the library (M29) | Nothing (a new character). |
| Updates a copy from its library character (M29) | As a new design version of each view it replaces: a `main` leaving `approved` takes its turnaround and the scenes of episodes in progress with it. |
| Changes a library character's `style_prompt`, or adds / deletes a photo (M29) | Nothing (applies to later generations). |
| Adds a library character to a narration project's cast (M34) | Nothing. |
| Removes one from the cast (M34) | `409` while a scene shows it, while a script job runs, or while the render generates. |
| Changes a narration scene's characters (M34) | Its current image → `draft` (`409` while it or the render generates). |
| A library character's `main` leaves `approved` (M34: regenerate, restore, look edit) | Its turnaround → `draft` (as above), and narration projects in progress: the images of the scenes showing it → `draft`, reason `character_design_changed`; `409` while one of those images or their render is generating. |
| A library character's turnaround view leaves `approved` (M34) | Narration projects in progress: the images of the scenes showing it → `draft` (the view may have been sent). |
| Deletes a library character, or the library (M34) | `409` while it is in any narration project's cast, completed ones included (archive it instead). |
| Archives, unarchives, renames, or re-voices a library character (M34) | Nothing in narration projects (no lines, no subtitles; it stays in its casts). |
| Changes a narration cast member's `look` (M34b) | The current image of every scene showing it → `draft`, reason `cast_look_changed` (`409` while one of those images or the render is generating). The same look again: nothing. |
| A character's missing look is written from its approved main design (M34b) | Nothing (it describes what is already approved). |
| Deletes a character                 | `409` while it is in any episode's cast, completed episodes included (their lines refer to it; archive it instead). Its designed voice is released (§8). |
| Archives or unarchives a character  | Nothing.                                                        |
| Changes the series' style prompt or style images | Nothing (applies to generations started afterwards). |
| Changes the series' (or narration project's) `video_resolution` or `mouth_motion` (M17) | Nothing (applies to clips and motion prompts started afterwards). |
| An episode in a compilation leaves `completed` or gets a new current render (M18) | The compilation's current render → `draft`, reason `episode_changed`. |
| Adds, removes, or reorders a compilation's episodes, or changes its title cards (M18) | The compilation's current render → `draft`. |
| Changes a recurring subject's name or description, or deletes it (M33, narration) | The current image of every scene that shows it → `draft`, reason `subject_changed`. `409` while one of those images or the render is generating. Adding a subject no scene shows: nothing. |
| Changes a scene's `subject_ids` (M33, narration) | Its current image → `draft`, reason `subject_changed`. |
| Switches a scene's `end_frame`, or its end frame gets a new version or leaves `approved` (M33) | Its current AI clip → `draft`, reason `end_frame_changed` (a new or departing end frame only when the clip was made with one). Camera, lip-sync, and uploaded clips never use one. |
| A scene's current image leaves `approved` (M33) | Its current end frame (an edit of that image) → `draft`, reason `image_changed`. Regenerating the scene image is `409` while the end frame is generating. |
| Edits a scene's `end_state` (M33) | Nothing (applies to the next end frame). |
| Changes `quality_mode` or `image_candidates` (M33) | Nothing (applies to generations started afterwards). |
| Changes the pronunciation list (M36, series or narration project) | The current audio of every scene (episodes in progress: every line) whose text contains a word added, changed, or removed → `draft`, reason `pronunciation_changed`; `409` while one of them or the render is generating. Completed episodes are frozen. |
| "Use this version again" on a draft current version (M36: image, end frame, clip, scene or line audio) | It goes back to `pending_approval` (the restore transition) only when its inputs are unchanged; otherwise `409 inputs_changed` naming them. Nothing else changes. |
| Changes `auto_start_clips` (M36) | Nothing (on: the scenes already ready get their clips, within the total the user saw). |
| Changes a `speech_pace` (M37: narration project, series narrator, character) | As a voice style change (reason `voice_changed`): the speech in that voice → `draft`. |
| Replaces a narration cast member (M37) | The images of the scenes showing it → `draft`, reason `cast_replaced` (`409` while one of them or the render generates). |
| Uses a clip's clean part (M37) | A new clip version (the usual invalidations of a new version). |
| Changes a character's `likeness` (M37) | Nothing (applies to the next main design from photos). |

"Episodes in progress" are every episode of the series whose stage is not `completed`. A change
that would invalidate something in progress is `409` if the affected asset is `generating` in any
of them (same rule as below).

When invalidation happens, move `project.stage` back to the earliest stage that is no longer complete.
The UI must show which items were invalidated and why.

Only `approved` and `pending_approval` assets are moved to `draft`; `draft` and `failed` assets are left
as they are. If the affected image, audio, or clip is `generating`, the edit is rejected with
`InvalidTransitionError` (→ `409`): the user must wait for generation to finish. A new or restored
turnaround view, and a new look, are also `409` while an image of one of its scenes (in an episode
in progress) is `generating` (it would finish with the old reference); a new or restored `main`
design is `409` while one of its turnaround views is `generating`.

While the current render is `generating`, scene edits (`narration`, `image_prompt`,
`motion_prompt`, `character_ids`), adding, deleting, or reordering scenes or lines, line edits, and changes to the
episode's cast are all rejected with `InvalidTransitionError` (→ `409`); otherwise
the render could finish with stale content and be approved. Services call
`check_scenes_can_change()` before mutating scenes. A series or character change that would
invalidate that episode is `409` too.

### Completed episodes are frozen

A series or character change never touches an episode whose stage is `completed`. Editing a
completed episode is `409` until the user reopens it (`POST /projects/{project_id}/reopen`).
Reopening (`stale_since_completed` in `episode_service.py`) compares every current asset with what
it would be made from now and invalidates what the rules above would have invalidated, with reason
`changed_since_completed`:
- a scene image whose character design references (`reference_snapshot` entries of type
  `character_design`) differ from the current selection (a new look, a new view version, a
  character no longer ready) → `draft`;
- a line audio whose `prompt_snapshot`, `voice_snapshot`, or `style_snapshot` differs from the
  current text, voice, and style → `draft`;
- a clip (`reference_snapshot` entry of type `scene_image`) that was not made from the scene's
  current image → `draft` (M17). A frozen episode's audio cannot change; a new audio length is
  checked when the new audio is approved (§5, `audio_duration_changed`);
- the render → `draft`, and the stage moves back to the earliest incomplete stage (at least `render`).
Style prompts and style images are not compared: as in progress, they apply to later generations.

### Visible voice replacements

The app never changes a voice silently. Every automatic voice change is **persisted** as a
`voice_replacements` row (`series_id` or `project_id`, `character_id` or null for the narrator,
`character_name`, `previous_voice`, `new_voice`, `reason`, `dismissed_at`), because a replacement
can be made outside a request (the edge-tts removal migration). The UI shows undismissed notices
as "Mira: en-US-GuyNeural → Achernar" ("Narrator: ..." for the narrator) on the series Characters
page and the character studio, the Voiceover page of every episode (the narrator's and its
cast's), and a narration project's Voiceover page; "Got it" dismisses them
(`POST /voice-replacements/{id}/dismiss`). Reasons: `edge_tts_removed` (M15),
`api_key_changed` (M22), and `tts_provider_changed` (M28).

### Sound: ambience and music (M19–M20)

**Ambience (M19).** A clip's own sound is its scene's ambience. Veo (M17–M26) generated a
soundtrack with every clip; uploaded clips keep theirs (`import_clip`); Wan and lip-sync clips
have none of their own; M31 can generate one from the finished clip ("Generated sound" below). From
M19 a clip keeps its sound apart from its video (the clip file stays video only): `video_clip_assets.ambience_path`, an AAC file
joined from the segments' sound exactly as the video was joined (each segment's sound padded or
cut to that segment's video length; a segment without sound becomes silence), written by the
`generate_clip` job when it joins the segments (a failure there leaves the clip without
ambience, logged, rather than failing a paid clip). It is the ambient layer of its scene. Each
scene has an
`ambient_mode` (`keep` / `drop`, null = the default: the series' `ambient_mode`, `keep` for new
series; a narration project's own, `drop` for new ones, so narration renders sound as before). The
render mixes the kept ambience at `AMBIENT_LEVEL_DB` (-18 dB) under the scene's speech, ducked by
`AMBIENT_DUCK_DB` (-10 dB more) during the **speech intervals**: the times someone speaks, known
exactly from the scene's audio (narration: from 0 to the end of the voiceover; episodes: each
line's segment, not the gaps between lines), with linear ramps of `AMBIENT_DUCK_RAMP_MS` (150)
before each interval and after it (`media/ambience.py`: `ambience_gain_db`, and the same curve
as an ffmpeg `volume` expression of `t`). The ambience is stretched like the clip (`atempo`,
pitch kept) and cut or padded to the scene length. The Animation preview applies the very same
gain curve (`ambienceGainDb` in `lib/clip-preview.ts`; both test suites check the same vectors,
and a test measures the rendered levels against the curve), so preview and render match; no
signal-driven compressor is used. Then the whole mix goes through the existing loudness
normalization (§8 "Stage 5"). With `talking` mouths Veo made voices of its own for the moving
lips (often English), so they are in an older Veo clip's ambience: the clip card of such a
clip (provider `gemini`) that keeps it says so and suggests "Drop". The
placeholder video provider gives its clips a quiet, deterministic brown noise, so the feature
works offline. `GET /audio-mix` gives the preview the configured levels.

Clips made before M19 have no stored ambience (`ambience_path` null) and play silent under the
voices. Their downloaded Veo segments usually still hold the generated sound: "Restore
ambience" on a clip queues a free `restore_ambience` job (ffmpeg only, no provider call) that
joins the segments' sound as above and stores it on the clip. Only Veo clips (provider `gemini`)
offer it (`can_restore_ambience`): Wan, lip-sync, camera, and placeholder segments hold no sound,
and an upload's sound is kept when it is imported. The request is `409` for any other clip, when
the clip already has one, is not finished, its segments are gone, a restore is already running, or its
scenes cannot change (render generating, completed episode); the job fails for good
(`JobFailed`, never retried) when no segment has sound. When the scene keeps its ambience and
the clip is current, the render goes to draft (`ambience_changed`).

| User action                                   | Effect                                        |
|-----------------------------------------------|-----------------------------------------------|
| Changes a scene's `ambient_mode` (`PATCH /scenes/{id}`; an explicit null follows the default) | Current render → `draft`, reason `ambience_changed`, when what the render plays changes (the clip has ambience). The clip stays. `409` while the render is generating and for a completed episode. |
| Restores a clip's ambience                    | As above, when the scene keeps it and the clip is current. |
| A clip's sound is generated (M31)             | As above, when the scene keeps it and the clip is current. The clip's video, status, and approval stay. |

**Generated sound (M31, `services/clip_sound_service.py`, `plans/milestones/M31/M31-decisions.md`).**
`AMBIENCE_PROVIDER` (`off`, the default; `placeholder`, free brown noise; `runpod_foley`,
MMAudio on the platform's third RunPod endpoint, a platform engine: allowed roles only, paid
with `RUNPOD_API_KEY`, its weights licensed for non-commercial use only, so the clip card
and the Animation page say so; M31b `elevenlabs_sfx`, below) makes a clip's
sound from the finished clip and the scene's `ambience_prompt` (negative: speech, voices,
talking, singing, music). A `generate_ambience` job (`target_id` = the clip version) stores
it as a new file, `clips/{scene_id}/v{n}/ambience/{job_id}.m4a` (AAC, padded or cut to the
clip), and makes it the clip's `ambience_path` (the earlier file stays); a failed sound
never fails the clip. It is queued on demand ("Generate sound" on the clip card, with
`expected_cost_usd`; `409` while the scenes cannot change, for a clip that is not the
scene's finished current clip or is longer than the engine allows (`too_long`: 32 s for
MMAudio, 10 minutes for ElevenLabs), while a sound job of the clip runs,
and when the engine is off or not set up; `403 engine_not_allowed`), and by itself in the
transaction that sends a RunPod clip (Wan or lip-sync) without a sound of its own to review,
when its scene keeps its ambience (best effort: skipped past the series budget). The clip
estimate shows the sounds that would follow (`ambience_cost_usd`, `ambience_total_usd`);
estimates use the `runpod_foley` GPU-time factor. A generated sound's URL carries its job id
(`&sound=`), so a new sound of the same clip version is never served from the cache.
**Reference loudness** (fix/ambience-level, `write_normalized_ambience` in
`ambience_service.py`): every generated sound (any `AMBIENCE_PROVIDER`) and an uploaded
clip's sound is stored normalized with two-pass `loudnorm` (`build_ambience_loudness_arguments`,
then `build_ambience_arguments` with the pass-2 filter before its single AAC encode) to
`AMBIENCE_REFERENCE_LUFS` (-20), `AMBIENCE_REFERENCE_TRUE_PEAK_DBTP` (-2),
`AMBIENCE_REFERENCE_RANGE_LU` (20), one linear gain when the peak allows it, so
`AMBIENT_LEVEL_DB` means the same for every source (an ElevenLabs sound came back at
-48 LUFS: inaudible under the voices). Silence (below -70 LUFS) is kept as it is. The
segments' own sound joined by `generate_clip` (placeholder clips) and "Restore ambience"
(old Veo clips) are not normalized.

**ElevenLabs sound (M31b, `providers/elevenlabs_sfx.py`, `plans/milestones/M31/M31b-decisions.md`).**
`AMBIENCE_PROVIDER=elevenlabs_sfx` makes the sound from the scene's `ambience_prompt` alone
(not from the video), sent as "{description}. Ambient background sound only, with no
speech, voices, talking, singing, music." (the API has no negative prompt). A platform
engine like the voices: paid with `ELEVENLABS_API_KEY` (needed; `ELEVENLABS_ENGINE` is the
voices' switch and does not matter here), allowed roles only, `platform_engine` on the job.
Paid-plan output may be used commercially inside a video, not resold on its own; the
interface offers no download of a sound alone.
- A scene without an `ambience_prompt` has the problem `no_prompt` (`409`; the card says to
  rewrite the motion prompt, which writes one); the automatic sound skips it.
- Length: the clip's, rounded up to 0.1 s (0.5–30 s). A longer clip gets one 30 s sound with
  `loop: true`, repeated by the job (`-stream_loop -1`) and cut to the clip, priced as one
  30 s generation.
- Cost: seconds requested × `ELEVENLABS_SFX_PRICE_USD_PER_SECOND`: the estimate, the
  reservation, and the ledger row (kind `ambience`, provider `elevenlabs`, units
  `{"duration_ms"}`), recorded when the call returns.
- Started once through the same `generate_ambience` job and `ambience_operations`: the call
  is synchronous (`start` keeps the MP3 in memory for `download` in the same run); a crash
  during it leaves `starting` (failed later: "may have been charged, check the ElevenLabs
  usage"); a restart after it fails the operation as lost; retried only on 429 and
  connection errors.

| Changes the series' (or narration project's) default `ambient_mode` | Nothing; applies to renders started afterwards (like `style_prompt`). |

**Music (M20).** A series has a **music library** (`music_tracks`): each track is uploaded (MP3,
WAV, or M4A, detected from the content, at most `MUSIC_MAX_BYTES`; the user confirms they hold
the rights, stored as `rights_confirmed_at`; `422` without it) or generated with Lyria (paid,
`expected_cost_usd` like clips, the series budget checked and reserved like clips). A track
has a `role` (`intro`, `bed`, `outro`) and a `ContentStatus` with the usual transitions
(`set_music_track_status`): an upload is stored and goes `generating` while an `import_music`
job checks it with ffprobe (it must play and last at most `MUSIC_MAX_DURATION_SECONDS`, 600;
otherwise the job fails for good with the reason); a generation goes `generating` while a
`generate_music` job makes it; both then wait in `pending_approval`. Only `approved` tracks can
be picked (`409` otherwise; `422` for another series' track or another role); an approved track
never leaves `approved`. A track is not versioned: a new upload or generation is a new track.
The series names its default intro, bed, and outro tracks (each optional). An episode's
`music_mode` is `series` (default), `off`, or `custom` (its own picks among the series' approved
tracks). Generated tracks are instrumental only (a fixed instruction in the prompt) and made with
`GEMINI_MUSIC_MODEL` (`lyria-3-clip-preview`, 30 s, $0.04 per clip by default; `lyria-3.5`,
$0.08 per song, can be configured; both paid tier only, verified 2026-09-30). The render plays
the intro before the first scene and the outro after the last, each as its own segment over a
title card (the M18 cards: series title, "{Episode word} {n}: {title}"), at most
`MUSIC_INTRO_MAX_SECONDS` (15) with a fade out; a series can switch intro and outro segments off
(`series.has_music_intro_outro`). The bed is looped to the episode's length with a crossfade at
every loop point (`acrossfade`, `MUSIC_LOOP_CROSSFADE_MS`) so the seam is not audible, fades in
and out, is ducked in the speech intervals like the ambience, and the final mix is normalized.
A narration project has its own music library (`music_tracks.project_id`; the same uploads, generation, approval, and deletion rules; no spending limit) and picks from it: its `music_mode` is null / `off` (no music) or `custom` (its own picks); its intro and outro cards show its title on a dark background. Compilations add no music: their
episodes carry their own. The render reads the music when it starts (`render_music_plan`: the
tracks, the intro card's lines with the episode's number in the series, the style image) and
records it on the render (`music_snapshot`, served as `music`). Levels: the bed at
`MUSIC_BED_LEVEL_DB` (-20), ducked `MUSIC_DUCK_DB` (-10) with `MUSIC_DUCK_RAMP_MS` (300) ramps,
faded in and out over `MUSIC_FADE_MS` (1500); the bed starts after the intro (`adelay`) and is
mixed under the joined scenes before the loudness passes. The placeholder music provider
(`MUSIC_PROVIDER=placeholder`, the default) makes a deterministic 30 s chord offline; Lyria is
called like every Gemini call (`create_interaction`, `store=False`) and retried only on 429 (a
timeout or 5xx may already have made, and billed, a track). A generation's cost is its price
per clip or song (`GEMINI_PRICES`, `per_request`), recorded in the ledger as kind `music`.

| User action                                   | Effect                                        |
|-----------------------------------------------|-----------------------------------------------|
| Changes the series' default tracks            | Episodes in progress with `music_mode = series`: current render → `draft`, reason `music_changed` (`409` while one of those renders is generating). Completed episodes are frozen; reopening one always makes its render draft. |
| Switches the series' intro / outro segments on or off | As above, for episodes in progress with `music_mode` `series` or `custom`. |
| Changes an episode's `music_mode` or its picks | Its current render → `draft`, reason `music_changed` (`409` while it renders, and for a completed episode). |
| Deletes a track                               | `409` while it is being made, is a series default, or an episode (completed included) picks it; the file is deleted with it. |

### Quality mode (M33)

`quality_mode` (`off` | `on`, default `off`) and `image_candidates` (1 | 2, default 1) sit on
a series (episodes inherit them) and on a narration project (`effective_settings`). The checks
(image, speech, clip) run either way and never block approval. Quality mode only turns on
paid steps that run by themselves:
- **an automatic image fix**: one edit of a generated image whose check found a `major` issue
  (the fix itself is never fixed again);
- **two image candidates** (`image_candidates = 2`): each image drawn twice, the one with
  fewer problems kept as current, the other in the history;
- **an automatic speech redo**: one new take of a flagged speech file, the better of the two
  kept.

Each runs **at most once per asset version** (the version records the job it queued, so a
rerun of a check never queues a second one), is reserved within the series budget like any
paid work (skipped and recorded past it), and **never** runs with quality mode off. A clip is
never regenerated automatically. Every regenerate (image, speech, line, clip) takes an
optional `reason` (`code` + `note`), kept in the new version's job payload and counted per
user (`GET /account/regenerations`).

### Accounts and ownership (M21–M23)

- **Users** sign in with Google (OIDC authorization code flow with PKCE, `state`, and `nonce`, via
  Authlib, `providers/google_oidc.py`, built only by `create_identity_provider`; the ID token is
  verified and `email_verified` required; scopes `openid email profile`; the OAuth state,
  nonce, and PKCE verifier live only in a short-lived signed cookie, `oauth_state`, scoped to
  `/api/v1/auth`). The redirect URI is `PUBLIC_BASE_URL` + `/api/v1/auth/google/callback`.
  Only allowlisted emails may sign in (`ALLOWED_EMAILS`, or M38 an admin's access grant)
  until paid registration exists. An
  empty allowlist lets nobody in (only `INITIAL_ADMIN_EMAIL`), never everyone; opening
  sign-in to every verified Google account needs `ALLOW_ALL_EMAILS=true`, which the server
  refuses in production until paid registration exists. Refusals go back to `/sign-in?error=` (`not_allowed`, `unverified`, `disabled`,
  `other_account`, `google_failed`, `unavailable`). A user keeps the Google account they first
  signed in with (another one with the same email is refused). A user row is created at the
  first sign-in, which also records the user's "I am 18 or older" confirmation (Gemini API terms;
  `user_acknowledgements`, kind `age_18_plus`); nothing else works until it is given. A user has
  a `role` (`admin` / `user`) and a `status` (`active` / `disabled`).
- **Development sign-in.** With `APP_ENV=development` only, `DEV_LOGIN_ENABLED` lets a developer
  (and the tests) sign in by email without Google. The server refuses to start when
  `APP_ENV=production` and dev sign-in or `ALLOW_ALL_EMAILS` is enabled, without
  `SESSION_SECRET`, or when
  `PUBLIC_BASE_URL` is not https (`check_settings` in `main.py`, tested).
- **Sessions** are server-side rows; the browser holds only a random token in an HttpOnly,
  Secure, SameSite=Lax cookie (`__Host-` prefix in production); the database stores its hash.
  A session lasts at most `SESSION_MAX_AGE_DAYS` (30) and ends after `SESSION_IDLE_DAYS` (7)
  without use. Sign-out deletes the row; "Sign out of all devices" deletes every session of the
  user. Every state-changing request needs the CSRF token (double submit: a readable cookie
  echoed in `X-CSRF-Token`) and an `Origin` from `CORS_ORIGINS`. The frontend and the API share
  one origin: the API is served under `/api` through a reverse proxy (Next.js rewrites in
  development), so cookies and `<video src>` need no cross-site rules.
- **Sign-in card (M40).** One card (`sign-in-card.tsx`) is the sign-in modal (the landing
  header's "Sign in" opens it over the page through the `@modal` intercepting route; Back,
  Esc, ×, or the backdrop close it), the `/sign-in` page (a direct visit or reload), and the
  18+ page: a media panel (the first example clip, or the sting on a soft gradient glow with
  the tagline; hidden under 768 px, where the card is a full-height sheet; no autoplay under
  reduced motion), "Continue with Google", Apple and email `aria-disabled` with "Soon" and a
  tooltip, the consent line (terms, privacy), `?error=` inside the card, and the development
  sign-in under it marked "Development". **"Last used":** a successful Google callback sets
  the readable `last_sign_in` cookie (`google:{email}` URL-encoded, one year, Lax; `Secure`
  and `__Host-` in production; no secret); sign-out keeps it, sign-out of all devices clears
  it; the card shows "Last used" and the email on Google.
- **Ownership.** `owner_id` (not null, `ON DELETE RESTRICT`, always given explicitly) sits on
  every root: series, projects (narration projects and episodes; an episode's owner is its
  series' owner), jobs (from their project or series), generation costs (from their job),
  designed voices, voice replacements. Characters, scenes, lines, assets, compilations, and
  music tracks belong to their root (no `owner_id` of their own: one path of checks, no
  drift). Every route but `/health` and `/auth/*` depends on `require_member` (`api/deps.py`):
  a live session (401), the 18+ confirmation (403 `age_not_confirmed`), and for a
  state-changing request the app's origin and the session's CSRF token (403); the request then
  acts as the user (`services/ownership.py`: `acting_as`, a context variable). Loads go
  through `project_loading` and its siblings, which apply `only_visible` (a child is looked up
  through its root), so another user's row is `404` with the same message as a missing one;
  jobs (`get_visible_job`), voice replacements, lists, and media files (an asset's owner
  through its root) check it too. Ids of another user inside a body (a cast member, a
  compilation's episode, a music pick, a scene character, a line speaker) are refused like any
  id of another series. Outside a request (the job runner, sweepers, the CLI) nothing is set:
  that code works on rows it was given; the CLI creates with `--owner-email` (default: the
  first admin). The isolation suite (`tests/integration/test_isolation.py`) proves it for
  every endpoint; its guard fails when a route is not classified or cannot be called.
  `GET /voice-design`'s stored count stays global (Google's limit is per project; with each
  user's own key it is an upper bound).
- **Existing data** (M21 migration): a first admin user is created with a fixed id
  (`FIRST_ADMIN_ID`, `db/base.py`) and no Google identity, and every existing row gets it as
  owner. The first sign-in whose verified email is `INITIAL_ADMIN_EMAIL` (always allowed, on
  the allowlist or not) claims that user; once claimed it is an ordinary account. When the
  database already has data, the migration needs `INITIAL_ADMIN_EMAIL` (read only to refuse):
  without it, it stops with a clear message before changing anything, so no row is ever left
  with an owner nobody can claim (`missing_admin_problem`, tested on a real database).
- **Frontend.** The API is reached on the app's own origin (`NEXT_PUBLIC_API_BASE_URL=/api/v1`;
  Next.js rewrites `/api/*` to `API_PROXY_TARGET`). `AuthGate` (M46: the studio's layout, `/app/*` only) sends a
  signed-out visitor to `/sign-in?next=...` and an unconfirmed user to `/confirm-age`, and
  shows the user menu (sign out, sign out of all devices); any later 401 or missing
  confirmation does the same (`setAuthProblemHandler` in `lib/api-client.ts`). Every
  state-changing request sends `X-CSRF-Token` from the readable CSRF cookie. Only same-app
  paths are followed after signing in.
- **Gemini key (M22).** One key per user (`user_api_keys`, `services/api_key_service.py`).
  Saving one (`PUT /account/api-key`) needs the current version of the Gemini terms
  acknowledged (`409 terms_not_acknowledged`), configured master keys, and a key Google
  accepts: a free call listing one model (`KeyValidator`, `providers/gemini_keys.py`; `422` when
  rejected, `502` when Google cannot be reached; nothing is stored then). It is then sealed with
  envelope encryption (`app/security/envelope.py`: a random 256-bit data key per secret,
  AES-256-GCM, the data key wrapped with a master key from config, `ENCRYPTION_MASTER_KEYS` +
  `ENCRYPTION_ACTIVE_KEY_ID`, never in the database; both bound to the row and owner as
  associated data, so a ciphertext copied elsewhere does not decrypt; several master keys may be
  configured for rotation). The API returns only its last 4 characters. The plaintext is never
  stored, logged, or returned: every key the process receives or decrypts is registered for
  redaction (`app/security/redaction.py`), and every log line, error message, error detail, and
  error response masks registered keys and anything shaped like a Google API key; validation
  errors never echo the submitted input. The terms (`app/legal/gemini_terms.md`, version
  `GEMINI_TERMS_VERSION`; a new text asks everyone again) say: Google bills the key; paid
  features need billing; users in the EEA, Switzerland, and the UK must use a billing-enabled
  (Paid Services) key; on unpaid quota Google may use inputs and outputs and human reviewers may
  read them; users must be 18 or older; Google's terms and prohibited use policy apply, the API
  is for professional or business use in available regions; how the key is kept. The text is a
  draft until a lawyer has reviewed it (required before release). The Account page (`/account`)
  shows an onboarding section while there is no key (why, then step by step with the official
  Google pages: create a key in AI Studio, enable billing, set a budget alert), the terms, the
  key (a password field sent once and cleared; the mutation is never cached), and account
  deletion; a banner on every page and a link in `api_key_required` errors lead there.
- **The owner's key pays.** Requests never hold a key. `require_member` works out what the user
  may generate (`services/generation_access.py`, `GenerationAccess`): queueing a job that calls
  a provider (`JOB_ENGINES`) without a key is `409 api_key_required` (`create_job` checks it).
  In production every provider job needs the user's key (placeholder engines are for
  development only); in development only real (Gemini) engines do, and the server's
  `GEMINI_API_KEY` counts as a key. Setting things up (projects, series, characters, voice
  lists and checks, clip plans and estimates) needs no key, and no clip does (M27: Veo was the
  last clip engine paid with the user's key; `generate_clip` is not in `JOB_ENGINES`). The runner builds each job's
  providers with its owner's key (`bind_owner_key` in `workers/handlers.py`: decrypted for the
  job, never another user's); provider work whose owner has no key fails for good
  (`JobFailed`). Free work (renders, exports, imports, ambience restores) keeps the shared
  context. The CLI uses the server key.
- **Platform engines (M25), the one exception.** Clips of the RunPod engines (AI clips with
  `VIDEO_PROVIDER=runpod_wan`, and `clip_source = lip_sync`) are paid by the platform's `RUNPOD_API_KEY` (a secret
  from the host, registered for redaction like users' keys) and need no Gemini key. Who may use
  them: every user in development; in production only roles in
  `PLATFORM_ENGINES_ALLOWED_ROLES` (default `admin`) until paid registration exists
  (`GenerationAccess.may_use_platform_engines`; later `entitlements(user)`); other users keep
  camera moves and their own clips, and the UI says "AI video is not available for your
  account" (M27). Choosing one (`clip_source = lip_sync` on a scene), queueing a clip with
  one, and running that job each check the role: `403 engine_not_allowed` (the queued job carries `payload.platform_engine = true` and is failed
  for good if the role no longer allows it). An engine this server cannot call (no endpoint,
  key, or object storage) is `409 engine_not_configured`. Every RunPod job is recorded in
  `generation_costs` (provider `runpod`) of the clip's owner and series, and reserved and
  checked against the series' `spending_limit_usd` like any paid work.
- **Server key.** `GEMINI_API_KEY` is used only with `APP_ENV=development` (`server_key`); the
  server refuses to start with it set in production, and without master keys in production.
  The master encryption keys come from the host's secret manager as environment variables.
- **Things that live in the key's Google project** (designed voices; until M27 also running
  Veo operations, whose old rows keep their `api_key_id`) record which key made them
  (`api_key_id`; null for the server's development key); the voice sweep deletes each
  designed voice with its own key (`voice_designer_lookup`), then destroys retiring keys whose
  voices are all gone. Replacing or removing a key is `409` while any provider job of the user
  is queued or running. Saving a new key looks every designed voice of the previous key (or of
  the development key) up with the new one (`VoiceDesigner.has_voice`, a free `voices.get`)
  before anything is locked (`services/api_key_voices.py`): a voice of the same project is
  rebound to the new key; otherwise an open candidate is released, and a voice in use is
  replaced everywhere it is used (characters, series narrators, narration projects) by a default
  voice, recorded as a visible voice replacement (reason `api_key_changed`) with the usual
  invalidations (completed work keeps its audio). Removing the key treats every voice made with
  it as unreachable. The old key stays encrypted as `retiring` until its designed voices are
  deleted on Google, then it is destroyed (row deleted). The key responses report
  `replaced_voice_count` and `invalidations`.
- **Account deletion** (`DELETE /account`, the user types their email; `409` while any job of
  theirs is queued or running; `services/account_service.py`): every series, episode, and
  narration project of the user is deleted with its files, every session ends, every designed
  voice is released, the key retires, and the user becomes `deleting` (sign-in refused). The
  voice sweep then deletes the voices on Google with their key, destroys the key, and removes
  every remaining row of the user (jobs, costs, voice replacements, designed voice records,
  acknowledgements) and the user (`finish_account_deletions`). A voice Google keeps refusing to
  delete leaves the user `deleting` for manual cleanup.
- **Fairness and quotas (M23, built in M38).** `entitlements(user)`
  (`services/entitlements.py`) is the one place limits come from: an admin's per-user value
  (`users.job_concurrency`, `video_concurrency`, `storage_quota_bytes`), else
  `USER_JOB_CONCURRENCY` (2), `USER_VIDEO_CONCURRENCY` (2), `USER_STORAGE_QUOTA_BYTES`
  (10 GB).
  - **Claiming** (`claim_next_job`): one transaction-level advisory lock serialises claims;
    among queued ready jobs of **active** users under their job limit, the job of the user
    with the fewest running jobs, then the oldest (`created_at`, `run_after`). A disabled or
    deleting user's queued jobs stay queued and never start.
  - **Video operations:** a clip also waits (`JobWait`) while its owner has their
    `video_concurrency` operations starting or running; `VIDEO_CONCURRENCY` and the per-engine
    RunPod limits stay global caps.
  - **Storage** (`services/storage_usage.py`, `user_storage_usage`): the count is every file
    under the user's projects, series (the library too), and `users/{id}`, each inode once.
    Uploads (scene images, clips, photos, music, locations, style images) lock the usage row,
    are `409 storage_quota_exceeded` (`details`: `used_bytes`, `limit_bytes`) when the user is
    already at or over the quota, and add their size in the same transaction, so two uploads
    at once pass it by at most one file. A state-changing request carries the usage in its
    `GenerationAccess`, and queueing a job that writes files (every job but the text calls and
    checks, `FILE_FREE_JOBS`) is refused the same way. A finished file-writing job and every
    delete mark the count stale; `StorageSweeper` (with the runner) recounts stale users every
    minute and everyone every 6 hours. A user found over the quota with a stale count, or one
    older than a minute, is recounted before anything is refused. `GET /account/storage`.
  - **Cleanup of old versions** (user-initiated, the one exception to "nothing is
    overwritten"): §5 "Deletion and Free up space".
- **Room for a subscription (later).** Nothing about payment is stored on `users`. A later
  `subscriptions` table (user, provider, external ids, status, period end) and one function,
  `entitlements(user)`, which every quota and feature check already calls, add it without
  changing existing tables or endpoints.

### Admin panel and closed beta (M38)

The M38 plan in `plans/`, decisions `plans/milestones/M38/M38-decisions.md`, report `plans/milestones/M38/M38-report.md`.
- **Its own origin and sessions.** The admin app (`admin-fe/`) is served on
  `ADMIN_PUBLIC_BASE_URL` (port 3001 in development; `https://admin.example.com` in
  production, M39). `sessions.scope` (`app` / `admin`):
  the admin app has its own cookies (`admin_session`, `admin_csrf`; `__Host-` in
  production), because cookies ignore ports. App routes accept only app sessions, admin
  routes only admin sessions. An admin session lasts at most `ADMIN_SESSION_MAX_AGE_HOURS`
  (12) and ends after `ADMIN_SESSION_IDLE_MINUTES` (60) without use.
- **Sign-in (M40, `services/admin_auth_service.py`, `plans/milestones/M40/M40-decisions.md`):** an email
  and a password, then a 6-digit authenticator code once TOTP is on; no Google (the panel's
  Google route and redirect URI are gone; the one callback signs in to the studio only).
  `POST /auth/admin/login` (`email`, `password`) answers a session or `{"totp_required":
  true, "challenge"}`; `POST /auth/admin/login/totp` (`challenge`, `code`) a session. Only an
  existing, active admin with a password passes (the allowlist does not apply).
  - **Passwords:** 12–128 characters, stdlib scrypt (`scrypt$32768$8$1$salt$key`,
    `security/passwords.py`), never logged or returned, registered for redaction. The first
    one (or a recovery) is set on the server: `uv run python -m scripts.set_admin_password
    --email …` (`--reset-totp`); in development an admin who signed in by email may set one
    on the Security page without a current one.
  - **One answer:** every refusal of the password step is `401 invalid_credentials` after
    exactly one scrypt check (a dummy hash when there is none). Five wrong passwords or codes
    lock the admin for 15 minutes (the same answer, even for the right password); one client
    address (a keyed hash, `admin_sign_in_attempts`, shared by every API process) may try 20
    times in 15 minutes across both steps (`429 rate_limited`).
  - **TOTP** (`security/totp.py`, RFC 6238: SHA-1, 6 digits, 30 s, ±1 step): a 20-byte
    secret sealed with the envelope encryption (bound to the user; `409
    encryption_not_configured` without master keys); a code is accepted only for a step later
    than `totp_last_step`, so no code works twice. The challenge (signed with
    `SESSION_SECRET`, 5 minutes) carries `password_set_at` and `totp_last_step`, so it dies
    with the first good code or a password change (`401 challenge_expired`; a wrong code
    `401 invalid_code`).
  - **`ADMIN_REQUIRE_TOTP`** (empty: true in production, false in development; `false` is
    refused in production): an admin without TOTP gets `403 totp_required` from every
    `/admin/*` route and `must_set_up_totp` from `/auth/admin/me`; the panel shows only
    `/security` until it is on (the same session then works).
  - **Security page** (`GET /auth/admin/security`; `POST /auth/admin/password`,
    `/totp/setup`, `/totp/enable`, `/totp/disable` with the password and a code): a password
    change ends the admin's other admin sessions (app sessions stay); every change is audited
    (`admin.password_changed`, `admin.totp_enabled`, `admin.totp_disabled`, no secrets); a
    wrong current password counts towards the lockout.
  - `POST /auth/admin/dev-login` stays (development only): it skips the password and code,
    not a required TOTP. Anyone else is refused before any row is created. A user who loses
    the role or is disabled loses the admin session at the next request.
- **`/api/v1/admin/*`** (`require_admin`): **404** without a live admin session (an app
  session included), so the routes do not exist for anyone else. State changes need the
  admin origin and the admin CSRF token. Admin routes never call `acting_as`: they read
  across users with their own queries. Every change is written to `admin_audit_log` in the
  same transaction (`user.status`, `user.role`, `user.limits`, `user.sessions_ended`,
  `access.granted`, `access.revoked`, `waitlist.approved`, `waitlist.dismissed`,
  `job.cancelled`, `storage.reconciled`). An admin cannot disable or demote themselves
  (409). Disabling a user ends their sessions; their queued jobs wait.
- **Access:** sign-in allows `ALLOWED_EMAILS` (a bootstrap fallback) or an `access_grants`
  row. Removing a grant blocks later sign-ins only.
- **Waitlist** (`services/waitlist_service.py`): the landing page's form,
  `POST /public/waitlist` (no sign-in): 202 either way; a filled honeypot (`website`) stores
  nothing; at most `WAITLIST_MAX_PER_HOUR` (5) per client address (a keyed hash, 429
  `rate_limited`); a pending email is stored once; nothing is emailed. Approving a request
  creates an access grant. Behind a proxy the address needs uvicorn `--proxy-headers` (M24).
- **Admin app pages:** overview (users, videos rendered, platform spend, jobs, engines'
  status and last error), users (search, detail, disable, role, end sessions, limits and
  storage, "Reconcile now"), access (grants, waitlist), jobs (filters by state, type,
  provider, user; cancel a queued job with the M36 rules; a read-only project view), costs
  (filters, a daily SVG chart, CSV with formula-safe cells, per video), audit log. The studio
  shows an "Admin panel" link to `NEXT_PUBLIC_ADMIN_URL` for admins.
- **Public pages** (frontend): the landing page at `/` (M46: for everyone) (server
  rendered; example video slots `public/landing/examples/*.mp4|.jpg` show a placeholder until
  the files exist), `/terms`, `/privacy`, `/refunds`, `/acceptable-use`, `/contact` (en, az;
  approved by the owner 2026-11-24, no draft notice; contact `support@example.com`), `robots.txt` and `sitemap.xml` from
  `NEXT_PUBLIC_SITE_URL`. No pricing yet.

### Plans and credits (M42)

`plans/milestones/M42/M42-billing-foundation.md`, decisions `plans/milestones/M42/M42-decisions.md`,
report `plans/milestones/M42/M42-report.md`.
- **Catalog** (migration 0057): `plans` (`name` / `description` `{"en", "az"}`, `is_public`,
  `is_draft`, `sort`), `plan_prices` (`month` / `year`, `amount_usd`, `provider_price_ids`
  `{"fake", "paddle"}`), `credit_packs`, `plan_entitlements` (`EntitlementKey`:
  `monthly_credits`, `one_time_credits`, `storage_quota_bytes`, `job_concurrency`,
  `video_concurrency`, `max_render_resolution`, `end_card`, `priority`). Seeded Free,
  Starter, Creator, Pro and two packs, **all drafts** (the studio sells nothing until they are
  published; prices are the user's decision). `entitlements(user)` resolves: the admin's
  per-user override, `users.plan_id` (the subscription's plan while it gives access), Free,
  the server defaults; an admin without a subscription gets the top public plan without the
  end card. The claim orders by `priority`, then fewest running, then oldest; renders are
  capped at `max_render_resolution`.
- **Credits** (`services/credits.py`): one credit = `CREDIT_COST_USD` (0.004). Two buckets on
  the user, `credits_monthly` (the plan's, expire at the period's end) and `credits_lasting`
  (packs, the Free plan's one-time 250 `grant_once`, admin grants); every change is a
  `credit_entries` row written in the same transaction under the user's row lock; spending
  takes the monthly bucket first. A queued or running job **holds** its estimate (derived from
  `jobs.estimated_cost_usd`, never written; `+ VOICE_DESIGN_CREDITS` for `design_voice`);
  queueing checks the available credits under a per-user advisory lock: `409
  insufficient_credits` (`details: {needed, available}`, credits), a `BudgetExceededError`, so
  automatic work is skipped as past a series budget. A finished job is **settled** once
  (`jobs.credits_settled_at`): `ceil(actual / CREDIT_COST_USD)`, at most `ceil(held × 1.2)`,
  never below zero; the billing sweeper settles any it missed. **Admins are never checked or
  charged** (costs still recorded; "Unlimited"). `scripts/check_credit_balances.py` compares
  the cached balances with the ledger.
- **Subscriptions** (`subscriptions`, `billing_transactions`, `billing_checkout_sessions`,
  `billing_customers`, `billing_events` with `(provider, event_id)` unique): `set_subscription_status` (`trialing → active |
  past_due | canceled`, `active → past_due | paused | canceled`, `past_due → active |
  canceled | paused`, `paused → active | canceled`); `past_due` keeps the plan
  `BILLING_GRACE_DAYS` (7); upgrade now, downgrade at renewal, cancel at the period's end
  (resume clears it). Monthly credits are granted once per period start, the old monthly
  balance expiring first; a yearly subscription also gets them on the same day of every
  later month of its period (the billing sweep, `grant_yearly_months`; the month's last day
  when it is shorter), once per month, while it gives access (fix/yearly-credits).
- **`BillingProvider`** (`providers/billing.py`, built only by `create_billing_provider`):
  `fake` (development and tests; production refuses it: a checkout page with "Pay
  (succeeds)", "Card declined", "Needs verification", whose events are signed in Paddle's
  format and handled by the same webhook path, in process) or `paddle`
  (`providers/paddle_billing.py`, httpx; `Paddle-Signature: ts=…;h1=…`, HMAC-SHA256 of
  `ts:body`, 5-minute tolerance; checkout is Paddle.js v2's overlay loaded from Paddle's CDN,
  no package). Paddle's docs checked 2026-11-21; tests run against `tests/fakes/paddle_http.py`.
- **Shared quotas** (the platform's accounts): running jobs per provider group across all users,
  `GEMINI_GLOBAL_CONCURRENCY` (8), `ELEVENLABS_GLOBAL_CONCURRENCY` (4),
  `RUNPOD_GLOBAL_CONCURRENCY` (10) (0 = no cap); a provider 429 that survives the retries puts
  the job back with backoff (30 s … 480 s, at most 5 waits, not an attempt).
- **Studio** (H): the API keeps its USD fields (the `expected_cost_usd` handshake compares exact
  dollars); the studio shows every amount in credits (`toCredits`, rounded up like the server,
  the factor from `GET /billing/catalog`), with the credit icon (`CreditIcon`, `<Credits>`,
  `AmountText`; the word "credits" for screen readers only; mono inside primary buttons), and
  prices per second as credits per minute of clip. A test fails when a studio component names
  `formatUsd`. The series spending limit is typed in whole credits and stored in dollars. The
  top bar's credits chip (available, buckets, held, "≈ N min", plan, this month's use),
  `/account/billing` (M46: `/app/billing`) (plan, credits meter, plans with month / year, packs, payments, credit
  history, cancel / resume / portal), `/billing/checkout/{id}`, and the insufficient-credits
  dialog. The admin panel shows credits beside dollars (`credit_cost_usd` on the overview).
- **Paddle for real (M52, `plans/milestones/M52/M52-decisions.md`, run against the sandbox):**
  - `scripts/paddle_sync_catalog.py` creates Paddle's products and prices from the catalog,
    found again through `custom_data`. It is a dry run by default; `--apply` writes the
    `pri_…` ids, and `--live` is needed for production.
  - Applying the provider's state (webhooks, the read-back after an action, the admin's
    subscription actions and refunds) takes `lock_billing` first, an advisory lock per
    provider: a checkout's events arrive together.
  - After every action the subscription is read back (`subscription_snapshot`) and applied
    like a webhook; a failed read-back never fails the action.
  - A payment's status only moves forward: a declined card, then a paid one on the same
    transaction, completes the checkout. `subscription.created` links a payment stored
    before it.
  - "Keep this plan" undoes a downgrade Paddle already holds.
  - A refund never takes given credits (`deduct_lasting(keep_given=True)`: gifts, one-time,
    admin grants).
  - A subscription refund takes back the unused credits of the credit month its payment
    paid (`period_start`), while that month is still the user's latest:
    - its share of the month's grant, rounded down (`refunded_month_credits`);
    - only from the monthly bucket and only what is free (`credits.deduct_monthly`: never
      what active jobs hold, never below zero, never the lasting bucket);
    - a yearly refund covers the year's last months first, and a covered later month is
      granted only what was not refunded (a recorded grant, 0 when fully covered).
  - A refund is applied once per Paddle adjustment (`refund_adjustment_ids`).
  - When credits were removed (subscription or pack), the user gets one `credits_removed`
    notification (M51) and email (M50).
  - Coupons may be limited to intervals (`coupons.intervals`).
  - `PaddleError` is `502 billing_provider_error`.
  - A renewal's credits come with its payment: Paddle moves a subscription to its next
    period before it charges it, so `billing_transactions.period_start` (migration 0065)
    records the period a payment paid and that period's credits are granted only once one
    went through (in either event order); a failed renewal leaves the user past due without
    them.
  - Paddle.js gets the account's email and our `discountId`, and hides Paddle's own
    discount box. An Azerbaijani interface opens the checkout in English (no Paddle locale).

### Running the business (M43)

`plans/milestones/M43/M43-admin-expansion.md`, decisions `plans/milestones/M43/M43-decisions.md`,
report `plans/milestones/M43/M43-report.md`. Every new route is under `/admin/*`
(`require_admin`, 404 otherwise) and every change is audited.
- **Revenue and catalog** (`services/admin_business.py`): MRR, ARR, ARPU, churn, packs,
  refunds, and margin from our own tables; plan states `draft` / `public` / `hidden` /
  `archived`; a price is never changed in place (a new `plan_prices` row; the old one stays
  for its subscriptions); subscription actions go through the provider and come back
  through the webhook path; full and partial refunds (`partially_refunded`); credit grant,
  deduct (a reason each), bulk grant, and the ledger check; **coupons** (`POST
  /billing/checkout` `coupon_code`, `422 coupon_invalid`; the fake provider bills the
  discounted amount, Paddle needs the coupon's discount id; `uses` counted when the checkout
  completes).
- **Users:** profile (plan and money, credits, sign-ins, notes, tags, entitlement overrides
  that win over the plan, work), filters and CSV; `sign_in_events` (scope, user agent,
  country from `CF-IPCountry`; never an IP).
- **Product control** (`services/platform_controls.py`): **feature flags** (`FeatureKey`:
  `platform_engines`, `lip_sync`, `elevenlabs`, `music_generation`, `shorts`, `dubbing`,
  `publish_kit`, `apple_sign_in`, `email_sign_in`, `open_signups`; a user override, then a
  plan override, then the global value; `403 feature_disabled` with `details.feature`;
  `platform_engines` off is `403 engine_not_allowed`); **engine kill switches**
  (`gemini`, `elevenlabs`, `runpod`: `409 engine_disabled` with the admin's reason, queued
  work waits and starts when the engine is back); **maintenance** (`503 maintenance`,
  `Retry-After: 60`, for studio writes; the runner claims nothing; webhooks and the admin
  panel still work); **announcements** (`info` / `warning` / `maintenance`, a time window,
  everyone, a plan, or a tag). The studio reads `GET /status` and `GET /features`: banners
  under the top bar (announcements dismissible per viewer in the browser, maintenance not)
  and switched-off features hidden; the sign-in card reads the Apple and email flags from
  `/auth/config`.
- **Growth:** invite codes (`/sign-in?invite=` → `/auth/google/login?invite=`, the
  `invite_code` cookie, or the dev sign-in's `invite`; one use; `?error=invite_invalid`),
  the waitlist's utm source, medium, campaign, and referrer, "approve the oldest N".
- **Operations:** providers (status, throttles, spend against alerts), health (queue, worker
  heartbeats, recent errors, R2 objects under `runpod/`), analytics (funnel, retention),
  content review (latest images and renders, flag a user), and ⌘K search.

### The product site (M44)

`plans/milestones/M44/M44-landing.md` (with three plan changes), decisions
`plans/milestones/M44/M44-decisions.md`, report `plans/milestones/M44/M44-report.md`.
- **Landing** (`components/landing/`, `/`; M46: "Open studio" for a visitor with a session): sticky header; a hero with a live
  studio mockup (storyboard frames of four real Zoetale projects, labelled "Made with Zoetale";
  Zoe at "Render ready");
  "How it works"; six features; a "Try it" demo of four ideas (scripted, nothing is
  generated); use cases; pricing from `GET /public/catalog` (no sign-in; the public plans and
  packs); FAQ; request access with Zoe; footer. `/pricing` has month / year, minutes, packs,
  and the comparison table.
- **How it works** shows real screenshots of a demo project made with free features only
  (`public/landing/stages/{stage}-{en,az}-{dark,light}.webp`, 1232×720, ≤ 80 KB; how they
  were made: `public/landing/stages/README.md`). The language picks the file and CSS the
  theme (`.theme-dark-only` / `.theme-light-only`). The sticky, scroll-linked picture runs
  only where `animation-timeline: view()` is supported and motion is allowed; otherwise each
  step shows its own picture.
- **SEO:** `?lang=` URLs (`proxy.ts` sets the `locale` cookie), hreflang and canonicals,
  JSON-LD (`Organization`, `SoftwareApplication`, `FAQPage`), brand OG images (`next/og`),
  sitemap alternates. No example videos; `public/landing/examples/README.md` says how they
  can come back.

### Open sign-up and gifts (M47)

`plans/milestones/M47/M47-open-signup-and-gifts.md`, decisions
`plans/milestones/M47/M47-decisions.md`, report `plans/milestones/M47/M47-report.md`.
- **Open sign-up.** Migration 0060 turns M43's `open_signups` flag on: every verified Google
  account may sign in (off: the allowlist, grants, and invites as before). The Free plan's
  `one_time_credits` is 0, so a new account starts with no credits (an admin may raise it).
  `/auth/config` carries `is_signup_open`. A new account is `429 rate_limited` past
  `SIGNUP_MAX_PER_HOUR` (10) new accounts an hour from one client address (`users.signup_ip_hash`,
  M38's keyed hash; signing in to an existing account never counts); the Google callback goes
  to `/sign-in?error=rate_limited`.
- **Public site.** While sign-up is open every call to action is "Start free" (the sign-in
  card), the request form is hidden, the wording is the open beta's, Free starts now, and a
  paid plan keeps its price with "Coming soon" unless the catalog sells through Paddle and is
  published. Closed, every page is as before. The draft legal pages are unchanged (the report
  lists the sentences for the lawyer).
- **Gifts** (`services/gifts.py`): `credit_gifts` (`first_n`: the first N users; `code`: a code,
  optionally limited), claimed once per user and once per Google account (a claim keeps its
  `google_sub` after account deletion); a claim locks the gift row, checks it (active, in its
  window, a place left, not an admin), and writes the claim, a `credit_entries` row of kind
  `gift` (lasting bucket), `claims_count`, and the audit entry in one transaction. Places go on
  Accept: `GET /gifts/available` reserves nothing. Refusals: `422 gift_invalid`, `409
  gift_unavailable` with `details.reason` (`gift_paused`, `gift_expired`, `gift_all_taken`,
  `gift_already_claimed`, `gift_not_for_admins`). The seeded "Launch gift — first 50
  creators" (250 credits) is inactive until an admin turns it on.
- **Studio.** The pop-up (`components/gifts.tsx`, in the app shell; Accept / Later, Later held
  until the next sign-in by a hash of the session's CSRF token in `localStorage`), "Redeem a
  gift code" (Plan & billing, the credits panel, `/app?gift=CODE`), and an out-of-credits
  dialog that offers a gift code instead of checkout while nothing can be bought
  (`canBuyCredits`). The landing's gift band reads `GET /public/gift`.
- **Admin** (`/gifts`): create, edit (credits, kind, and code locked once claimed: `409
  gift_has_claims`), pause / resume, claims with CSV; every change and claim audited
  (`gift.created`, `gift.updated`, `gift.paused`, `gift.resumed`, `gift.claimed`).

### The end card (M45)

`plans/milestones/M45/M45-decisions.md`, report `plans/milestones/M45/M45-report.md`.
- `app/media/end_card.py`: the first 1.6 s of the dark logo sting
  (`app/media/assets/zoetale-end-card.mp4`), fitted into the frame on `#0E1011`, 30 fps,
  silent stereo PCM, joined like a scene after the last scene (or the outro card). The mix
  fades out over the 200 ms before it (`fade_out_filter`, after loudness pass 2).
- Decided when queued from the owner's `entitlements(...).end_card`
  (`owner_has_end_card` in `entitlements.py`) and recorded as `has_end_card` on
  `render_assets`, `compilation_render_assets`, and `shorts` (migration 0059); the job reads
  the row, so a plan change never touches queued or finished work. Admins never get it
  (unless overridden); the CLI's direct render has none.
- Compilations trim each episode's own card and append one at the end; shorts append it
  after the captioned cut.
- Studio: under such a video, "Zoetale end card ({plan} plan)" and "Upgrade to remove"
  (`components/end-card-note.tsx`; the plan from `GET /billing/me`).

### Zoe (M45)

`plans/brand/mascot/MASCOT.md`. `components/zoe.tsx` (`<Zoe pose size animated ground>`,
poses generated into `components/zoe/` by `scripts/generate-zoe.mjs`): both theme files
inlined, CSS shows the current one; ids and keyframes unique per instance; each pose its own
chunk; always `aria-hidden`. Placements: `idle` on empty states (`EmptyState hasZoe`);
`hello` on the sign-in card (in the tile's place) and Home's first-visit welcome (no
projects); `think` / `working` (`workPose(status)`) next to render, ZIP, compilation, and
generation progress; `happy` on a finished or approved render, a compilation ready for
review, and a completed checkout; `oops` on page-level `ErrorState`, not-found, and the
insufficient-credits dialog; the landing's hero, demo, and final call to action. Never in
the admin app, the header, invoices, checkout (except success), next to the logo, or inline
action errors; one per screen.

### Deletion and Free up space (M38)

- **Size freed** (`services/deletion_service.py`): the files that would really disappear,
  each inode once and only when no other hard link keeps it (dubs and "as is" library copies
  share files).
- **Bulk delete:** `POST /deletions/preview` and `POST /deletions` (`items: [{type, id}]`, at
  most 50; `project`, `series`, `character`, `short`, `compilation`, `music_track`,
  `location`, `thumbnails` and `publish_kit` (the project id), `voice_samples` (the user's
  id)). Each item runs its own single delete and rules in its own transaction, children
  before parents; a 404/409 goes to `skipped` with why and the rest go on. The preview gives
  each item's name, bytes, and the problem a delete would hit now. Every delete dialog shows
  the space it frees.
- New single deletes: `DELETE /projects/{id}/thumbnail` (409 while one is drawn),
  `DELETE /projects/{id}/publish-kit` (the row and its thumbnails; 409 while written),
  `DELETE /account/voice-samples` (made again on the next play).
- **Free up space** (`services/cleanup_service.py`, `GET`/`POST /account/cleanup`): a non-current
  version with a file may go unless (1) it is current, (2) it has the highest number of its
  slot (numbers are never reused: no cached `?v=` URL can show another file), (3) in work in
  progress (projects not `completed`; series work always) it is the newest earlier version
  of its slot, or its slot's current version is `generating` or `draft`, (4) any snapshot
  names it (`reference_snapshot`, `library_snapshot`) or a short was cut from it, (5) it is a
  compilation input or its project is in a compilation, (6) its project or series has a
  queued or running job. `POST` locks the user's series then projects, decides again, deletes
  the rows and then the files (thumbnail, subtitles, word timings, a clip's ambience and
  `v{n}/` folder too).

### Removal of edge-tts (M15)

edge-tts is gone: `TtsProviderName` has only `gemini`, and every voice is a Gemini voice ID. A
one-time Alembic data migration moves every row that used edge:
- narration projects and series with `tts_provider = edge`: `tts_provider` → `gemini`, the
  narrator's `voice_name` → `Kore`;
- characters of those series: a voice picked like `pick_character_voices` (a prebuilt voice
  nobody in the series uses yet, in a fixed order, so the migration is deterministic);
- each change is recorded in `voice_replacements` (reason `edge_tts_removed`);
- in-progress narration projects and episodes: the audio spoken with an edge voice (scene audio,
  line audio) `approved`/`pending_approval` → `draft`, the render → `draft`, and the stage moves
  back as §5 requires. Completed narration projects and completed episodes keep every asset,
  status, and their stage; only their voice fields change (recorded). Reopening an episode finds
  the changed voice through `voice_snapshot`.
The voice IDs are written into the migration itself (`Kore`, then the prebuilt voices in a fixed
order), never read from settings, so it gives the same result everywhere. It writes status
columns directly (the migration exception of "State machine rules").

---

## 6. Database schema

All tables have `id` (native `UUID`, PK), `created_at`, `updated_at`.

PostgreSQL types:
- IDs and UUID references: native `UUID`.
- Timestamps: `TIMESTAMPTZ`, `created_at` / `updated_at` default `now()`.
- `jobs.payload`, `jobs.result`: `JSONB`. Money: `NUMERIC(10, 4)` in US dollars (`_usd`).
- Status columns (`stage`, `format`, `script_status`, `status`, `job_type`, `tts_provider`, `view`,
  `video_resolution`) stay `TEXT` with a `CHECK` constraint
  listing the allowed values. **Do not use native Postgres `ENUM` types** — adding a value later is
  then a simple constraint change in a migration.

**projects** (narration projects and episodes)
| Column         | Type    | Notes                                  |
|----------------|---------|----------------------------------------|
| title          | text    | Required.                              |
| topic          | text    | User input (episode: its synopsis).    |
| format         | text    | `ProjectFormat`: `narration` (default) or `cartoon` (episode). |
| series_id      | fk      | Episodes only (`ON DELETE CASCADE`); `CHECK (series_id IS NOT NULL) = (format = 'cartoon')`. |
| language       | text    | BCP 47, e.g. `en-US`, `az-AZ`. Narration only (null for episodes). |
| voice_name     | text    | Narration only: the narrator's voice ID of `tts_provider`: Gemini `Kore` / `voice_...`. |
| tts_provider   | text    | Narration only: `TtsProviderName`, `gemini` (M15: `edge` removed) or `elevenlabs` (M28). Audio is always generated with it. |
| narration_style | text   | Narration only: delivery instruction for the voice (Gemini TTS); default `''`. |
| aspect_ratio   | text    | Narration only: `16:9` or `9:16`.      |
| style_prompt   | text    | Narration only: visual style applied to every image. |
| mouth_motion   | text    | Narration only (M17): `MouthMotion`, `closed` (default) or `talking`. |
| video_resolution | text  | Narration only (M17): `VideoResolution`, `720p` (default) or `1080p`. |
| target_duration_seconds | int | Guides script length. Episodes: null = the series default. |
| is_subtitles_enabled | bool | Episodes only: null = the series default. |
| stage          | text    | `ProjectStage`.                        |

A `CHECK` requires the narration-only columns to be set for `narration` and null for `cartoon`.
Episodes read them from their series (`effective_settings`, §5).

**series**
| Column          | Type | Notes                                                        |
|-----------------|------|--------------------------------------------------------------|
| title           | text | Required.                                                    |
| world_description | text | Setting of the show; script writer input. Default `''`.    |
| tone            | text | E.g. "warm, funny"; script writer input. Default `''`.       |
| target_audience | text | E.g. "children 4–7"; script writer input. Default `''`.      |
| language        | text | BCP 47. Fixed once a character design or episode scene exists. |
| aspect_ratio    | text | `16:9` or `9:16`. Fixed like `language`.                     |
| style_prompt    | text | Visual style of every character design and scene image.      |
| tts_provider    | text | `TtsProviderName`; every character voice and the narrator use it. |
| voice_name      | text | The narrator's voice ID of `tts_provider`.                   |
| narration_style | text | The narrator's delivery instruction; default `''`.           |
| video_resolution | text | M17: `VideoResolution`, `720p` (default) or `1080p`.        |
| mouth_motion    | text | M17: `MouthMotion`, `closed` (default since M27) or `talking`. |
| spending_limit_usd | numeric | M17: optional budget of the series; null = no limit.  |
| target_episode_duration_seconds | int | Default episode length.                  |
| is_subtitles_enabled | bool | Default of "Burn in subtitles" for its episodes.         |

**series_style_images**: `series_id` (fk, cascade), `position` (deferred unique per series),
`file_path`, `mime_type` (detected from the content). Uploaded by the user (PNG, JPEG, or WEBP, at most `SERIES_MAX_STYLE_IMAGES`
(3), at most `STYLE_IMAGE_MAX_BYTES` (10 MB) each); not versioned, not approved: adding or removing one
applies to generations started afterwards.

**scenes**
| Column          | Type | Notes                                       |
|-----------------|------|---------------------------------------------|
| project_id      | fk   | `ON DELETE CASCADE`.                        |
| position        | int  | 0-based order. Unique per project.          |
| narration       | text | Spoken text (narration); `''` in an episode. |
| image_prompt    | text | Visual description for this scene.          |
| motion_prompt   | text | M17: English motion description for the clip; default `''` (generated at the Animation stage, editable). |
| ambience_prompt | text | M27: the place's sounds in English, written with the motion prompt; default `''`. Not shown or sent yet (M31's generated ambience). |
| shot            | text | M32, episodes: the writer's framing (`SceneShot`: `close_up` / `medium_two_shot` / `wide`); null for narration and scenes added by hand. |
| has_dialogue_on_screen | bool | M32, episodes: a shown character speaks a line (lip-sync); null as `shot`. |
| script_status   | text | `ContentStatus`.                            |

**image_assets**, **audio_assets** (same shape)
| Column          | Type    | Notes                                     |
|-----------------|---------|-------------------------------------------|
| scene_id        | fk      | `ON DELETE CASCADE`.                      |
| version         | int     | Starts at 1, increments per regenerate.   |
| is_current      | bool    | Exactly one `true` per scene (partial unique index). |
| status          | text    | `ContentStatus`.                          |
| file_path       | text    | Relative to `STORAGE_ROOT`. Null until generated. |
| prompt_snapshot | text    | The exact prompt/text used for this version. |
| reference_snapshot | jsonb | Image only: the ids of the reference assets sent (scene 1 image, design views, style images), in order; `[]` for none. |
| character_regions | jsonb | Image only (M26): where each shown character is, `[{"character_id", "box", "source"}]` (§6 M26); null until found. |
| review          | jsonb   | Image only (M32): what the image check found, `{"issues": [{"code", "detail"}], "job_id"}`; null until checked (uploads never are). |
| duration_ms     | int     | Audio only. Filled via ffprobe.           |
| subtitle_path   | text    | Audio only. `.srt` built from the sentences and the duration (M28 ElevenLabs: from the word timings). |
| words_path      | text    | Audio only (M28): `v{n}.words.json`, `[{"word", "start_ms", "end_ms"}]` from ElevenLabs' alignment; null for other audio. |
| error_message   | text    | Set when `failed`.                        |

**render_assets**: `project_id`, `version`, `is_current`, `status`, `file_path`, `duration_ms`,
`error_message`; M18: `subtitle_path` (the merged SRT of the render, kept whether or not it was
burned in; null for older renders and when there are no subtitles).

**generation_costs** (M17): the ledger of paid generations. One row per provider call that has
a price (placeholders have none and write nothing). Never updated, never deleted with a job.
| Column       | Type    | Notes                                                        |
|--------------|---------|--------------------------------------------------------------|
| series_id    | fk      | Nullable, `ON DELETE CASCADE`: the series it was spent for.  |
| project_id   | fk      | Nullable, `ON DELETE SET NULL`: the episode or narration project. |
| job_id       | uuid    | The job that made the call.                                  |
| kind         | text    | `CostKind`: `text`, `image`, `tts`, `video`, `voice_design`. |
| provider, model | text | As called.                                                   |
| units        | jsonb   | What was billed: tokens (input / output; M32: `cached_tokens` when Gemini reports implicit cache hits, still priced as input), seconds, images. RunPod (M25): `segment`, `operation`, `delay_ms`, `execution_ms`, `gpu_seconds` (their sum), `output_seconds`, and `estimated: true` when RunPod no longer reported the times. |
| cost_usd     | numeric | Units × the pricing table at the time of the call. Nullable: null = the price is unknown (Voice Design), left out of "Spent" and named next to it. |

Deleting an episode keeps its costs in the series total (`project_id` → null).

**video_clip_assets** (M17): same versioning as `image_assets`, owned by `scene_id`. The clip is
video only (a sound of its own is kept apart as its ambience, M19), all segments joined, at the
provider's frame rate. M27 dropped its `tier` (Veo's; the `model` still names what made it).
| Column          | Type    | Notes                                     |
|-----------------|---------|-------------------------------------------|
| scene_id        | fk      | `ON DELETE CASCADE`.                      |
| version, is_current, status, file_path, error_message | | As `image_assets`. |
| prompt_snapshot | text    | The full motion prompt sent.              |
| reference_snapshot | jsonb | `[{"type": "scene_image", "id": ...}]`: the image it starts from. M25, lip-sync clips: plus one `{"type": "driving_audio", "id", ...}` entry per speech asset it follows (the voiceover; episodes: every line's audio with `speaker_id` and `speaks`). |
| provider        | text    | `VideoProviderName` (`gemini`, `placeholder`, `camera`, `upload`; M25: `runpod_wan`, `runpod_talking_head`). |
| model           | text    | The model ID used (e.g. `wan2.2-i2v-a14b-lightning`; old Veo clips `veo-3.1-lite-generate-preview`). |
| resolution      | text    | `VideoResolution`.                        |
| segment_seconds | jsonb   | The plan: clip length of each segment, e.g. `[8, 6]`. |
| target_duration_ms | int  | The scene length it was planned for (audio + padding). |
| estimated_cost_usd | numeric | From the pricing table when queued.   |
| duration_ms     | int     | Measured with ffprobe.                    |

**video_operations** (M17): one row per paid generation. Unique `(clip_asset_id, segment_index)`,
so a segment is never generated twice for the same clip version.
| Column          | Type | Notes                                                        |
|-----------------|------|--------------------------------------------------------------|
| clip_asset_id   | fk   | `ON DELETE CASCADE`.                                         |
| segment_index   | int  | 0-based.                                                     |
| job_id          | uuid | The `generate_clip` job that started it.                     |
| status          | text | `VideoOperationStatus`: `starting` → `running` → `succeeded` \| `failed`. |
| operation_name  | text | Unique, nullable. The provider's operation ID (RunPod `runpod:...`, M25; old Veo rows `models/.../operations/...`). Null only while `starting`. |
| duration_seconds | int | Requested segment length.                                    |
| file_path       | text | The downloaded segment, null until downloaded.               |
| started_at, finished_at | timestamptz |                                               |
| error_message   | text |                                                              |

Cartoon tables (empty for narration projects). Positions are 0-based, unique per owner (deferred
constraints, so reordering works in one transaction).

**characters**
| Column             | Type | Notes                                                    |
|--------------------|------|----------------------------------------------------------|
| series_id          | fk   | `ON DELETE CASCADE`.                                     |
| position           | int  | Order in the series. At most 12 characters per series.   |
| name               | text | Unique per series (ignoring case); never `narrator`.     |
| personality        | text | Default `''`. Used for writing, never invalidates anything. |
| visual_description | text | English; the look of its main design.                    |
| voice_name         | text | A voice ID of the series' `tts_provider`.                |
| voice_style        | text | Delivery instruction for all its lines (Gemini TTS); default `''`. |
| voice_design_prompt | text | The description its current designed voice was made from; null when it has none. |
| archived_at        | timestamptz | Set while archived: stays in its episodes, cannot join a cast. |

**character_design_assets**: same shape as `image_assets` (with `reference_snapshot`), owned by
`character_id`, plus `view` (`CharacterView`: `main`, `three_quarter`, `side`, `back`;
`TEXT` + `CHECK`). One `is_current` per `(character_id, view)` (partial unique index).

**episode_characters**: `project_id` (fk, cascade), `character_id` (fk, `RESTRICT`), `position`;
unique `(project_id, character_id)`. An episode's cast, 0–6 characters.

**scene_characters**: `scene_id` (fk, cascade), `character_id` (fk, `RESTRICT`), `position`; unique
`(scene_id, character_id)`. The characters shown in a scene's image, most important first.
M34: narration scenes use it too (cast members of the project's library cast).

**project_characters** (M34): `project_id` (fk, cascade), `character_id` (fk, `RESTRICT`,
indexed), `position` (deferred unique per project); unique `(project_id, character_id)`. A
narration project's library cast, 0–4 characters. M34b: `look` (`CastLook`, `TEXT` + `CHECK`,
`project_style` / `library`, server default `library`).

**dialogue_lines**
| Column       | Type | Notes                                                             |
|--------------|------|-------------------------------------------------------------------|
| scene_id     | fk   | `ON DELETE CASCADE`.                                              |
| position     | int  | Order in the scene. At most 8 lines per scene.                    |
| character_id | fk   | Nullable (null = narrator). `ON DELETE RESTRICT`.                 |
| text         | text | Spoken text in the series language.                               |
| style        | text | Emotion / delivery of this line; default `''`.                    |
| audio_tags   | jsonb | M28: 0–2 ElevenLabs tags (`AudioTag`: `whispers`, `laughs`, `sighs`, `exhales`, `sarcastic`, `curious`, `excited`, `crying`, `mischievously`); default `[]`. |

**line_audio_assets**: same shape as `audio_assets`, owned by `line_id`, plus `voice_snapshot` and
`style_snapshot`: the voice ID and style instruction this version was spoken with.

**voice_suggestions** (M16): `character_id` (fk, cascade), `job_id`, `voice_name`, `rank` (1–3),
`reason`, `sample_text`, `sample_path` (MP3, null until spoken), `status` (`open` → `used` \|
`discarded`). Not versioned; a discarded suggestion's sample file is deleted.

**voice_replacements** (M15): `series_id` (fk, cascade, nullable), `project_id` (fk, cascade,
nullable; exactly one of the two), `character_id` (fk, `SET NULL`, null = the narrator),
`character_name` (kept for display), `previous_voice`, `new_voice`, `reason`
(`VoiceReplacementReason`: `edge_tts_removed`; M22 `api_key_changed`; M28
`tts_provider_changed`), `dismissed_at`. Listed oldest first; rows of one
change share a timestamp, so the narrator comes first, then characters by name.

**compilations** (M18): `series_id` (fk, cascade), `title`, `has_title_cards` (bool, default true),
`title_card_seconds` (int, default 3).
**compilation_episodes**: `compilation_id` (fk, cascade), `project_id` (fk, cascade: deleting an
episode removes it from compilations), `position` (deferred unique); unique
`(compilation_id, project_id)`.
**compilation_render_assets**: as `render_assets`, owned by `compilation_id`, plus
`render_snapshot` (jsonb: the episode render asset ids used, in order).

**designed_voices** — every voice the app created with Voice Design. Rows are never deleted, so the
app always knows which Google voices are its own.
| Column          | Type | Notes                                                        |
|-----------------|------|--------------------------------------------------------------|
| voice_id        | text | Unique. The stored `voice_...` ID Google returned.           |
| status          | text | `DesignedVoiceStatus`: `candidate` → `in_use` / `released`; `in_use` → `released`; `released` → `deleted` (or `in_use` if its ID is used again before deletion). |
| series_id       | fk   | Nullable, `ON DELETE SET NULL`.                              |
| character_id    | fk   | The character it was designed for. Nullable, `ON DELETE SET NULL`. |
| prompt          | text | The description sent.                                        |
| job_id          | uuid | Unique. The `design_voice` job that created it (a rerun reuses the row, never a second voice). |
| sample_path     | text | The spoken sample (MP3), `series/{series_id}/voices/{id}.mp3`; null until saved. |
| released_at     | timestamptz | Set when released (discarded, expired, or unused); null otherwise. |
| deleted_at      | timestamptz | Set when Google confirmed the deletion (or answered 404). |
| delete_attempts | int  | Failed deletion attempts; default 0.                         |
| last_delete_attempt_at | timestamptz | The last failed attempt (backoff of the sweep).  |
| error_message   | text | The last deletion error.                                     |

**jobs**
| Column        | Type | Notes                                                          |
|---------------|------|----------------------------------------------------------------|
| job_type      | text | `generate_script`, `generate_image`, `generate_audio`, `render_video`, `generate_character_design`, `generate_line_audio`, `preview_voice`, `design_voice`; M16: `draft_character`, `suggest_voices`; M17: `generate_motion_prompts`, `generate_clip`; M18: `export_series_zip`, `render_compilation`; `rewrite_scene` (a scene rewrite suggestion, its `result`); `sample_voice` (a prebuilt voice's sample, an account job, migration 0025); M26: `detect_character_regions` (migration 0032); M29: `describe_character_photos`, `import_character_photo` (migration 0035); M31: `generate_ambience` (0036); M32: `review_scene_image` (0037); M33: `review_audio` (0041), `review_clip` (0042); M34b: `describe_character_design` (0046). |
| status        | text | `JobStatus`.                                                   |
| project_id    | fk   | Nullable (`ON DELETE CASCADE`); set for project and episode work. |
| series_id     | fk   | Nullable (`ON DELETE CASCADE`); set for character work. `CHECK`: at most one of `project_id`, `series_id` (neither for an account job, `sample_voice`; migration 0025). |
| target_id     | uuid | The asset the job produces (nullable); for `preview_voice` and `design_voice`, the character. |
| attempts      | int  | Incremented on each run.                                       |
| payload       | jsonb | Job inputs.                                                   |
| result        | jsonb | M16: nullable; small outputs that are not assets (a `CharacterDraft`). |
| error_message | text |                                                                |
| started_at, finished_at | timestamptz |                                               |
| run_after     | timestamptz | Not null, default `now()`. A queued job is not claimed before this time (retry backoff). |
| progress_percent | smallint | Nullable, `CHECK 0–100`. Render jobs report progress while running; reset to null on every claim. |
| wait_count    | int | M17: default 0. Times a `generate_clip` job went back to `queued` to poll later (never counted in `attempts`). |

M19 (built): `scenes.ambient_mode` (`AmbientMode`: `keep` / `drop`, nullable = the default),
`series.ambient_mode` (default `keep`), `projects.ambient_mode` (narration only, default `drop`;
part of the narration-only `CHECK`), `video_clip_assets.ambience_path` (nullable). `jobs.job_type`
gains `restore_ambience`.

M20 (built): **music_tracks**: `series_id` (fk, cascade), `role` (`MusicRole`: `intro` / `bed` /
`outro`), `title`, `source` (`MusicSource`: `upload` / `generated`), `status` (`ContentStatus`),
`file_path`, `mime_type` (detected), `duration_ms`, `size_bytes`, `prompt_snapshot` and `model`
(generated), `rights_confirmed_at` (uploads), `error_message`. `series.music_intro_track_id` /
`music_bed_track_id` / `music_outro_track_id` (fk `SET NULL`, never reached: deletion is `409`
while used) and `series.has_music_intro_outro` (bool, default true); `projects.music_mode`
(`MusicMode`: `series` / `off` / `custom`; `CHECK`: set for episodes; narration projects
null, `off`, or `custom` — migration 0023, which also adds `music_tracks.project_id`, a
narration project's own library, exactly one of `series_id` / `project_id`) and
`projects.music_intro_track_id` / `music_bed_track_id` / `music_outro_track_id` (an episode's own
picks); `render_assets.music_snapshot` (jsonb `[{"role", "id"}]`). `CostKind` gains `music`;
`jobs.job_type` gains `import_music` and `generate_music`.

M21 (built): **users** (`google_sub` unique, null until the first Google sign-in; `email`
unique, stored lower-case, null only for the unclaimed first admin; `display_name`,
`avatar_url`, `role` (`UserRole`), `status` (`UserStatus`), `last_login_at`); **sessions**
(`user_id` fk cascade, `token_hash` unique, `csrf_token_hash`, `expires_at`, `last_seen_at`,
`user_agent`); **user_acknowledgements** (`user_id` fk cascade, `kind`
(`AcknowledgementKind`: `age_18_plus`, `gemini_terms`), `version`, `acknowledged_at`; unique
per user, kind, and version); `owner_id` (fk users `RESTRICT`, not null, indexed, no default)
on `series`, `projects`, `jobs`, `generation_costs`, `designed_voices`, `voice_replacements`.

M22 (built): **user_api_keys** (`user_id` fk cascade, `provider` (`ApiKeyProvider`:
`gemini`), `status` (`ApiKeyStatus`: `active` / `retiring`), `ciphertext`, `nonce`,
`wrapped_data_key` (bytea), `master_key_id`, `last4`, `validated_at`, `retired_at`; at most one
`active` per user, a partial unique index); `api_key_id` (fk `user_api_keys`, `SET NULL`,
indexed) on `designed_voices` and `video_operations`; `VoiceReplacementReason` gains
`api_key_changed`; `UserStatus` gains `deleting`.

M37 (built, migrations 0050–0052; only additions, a down/up test in
`test_m37_migrations.py`): 0050 `video_clip_assets.generation` (jsonb `{"seed", "nag":
{"prompt", "scale", "tau", "alpha"} | null}`; null for camera moves, uploads, and older
clips); 0051 `jobs.job_type` gains `trim_clip`; 0052 `speech_pace` (`SpeechPace`: `slow` /
`normal` / `fast`, default `normal`) on `projects`, `series`, and `characters`, and
`characters.likeness` (`CharacterLikeness`: `stylised` / `realistic_3d` / `photoreal`, null
= realistic 3D).

M36 (built, migrations 0047–0049; only additions, a down/up test in
`test_m36_migrations.py`): 0047 `series.auto_start_clips` and `projects.auto_start_clips`
(bool, default false), `projects.auto_clips_remaining_usd` (numeric, null),
`video_operations.provider_status` and `execution_ms` (RunPod's state at the last poll);
0048 `ix_generation_costs_job_id`; 0049 `series.pronunciations` and
`projects.pronunciations` (jsonb `[{"word", "say"}]`, at most 50, default `[]`). No job type
was added.

M34b (built, migrations 0045–0046; only additions): 0045 adds `project_characters.look`
(existing cast members of a project with a style prompt get `project_style`, the others
`library`; images already made stay as they are); 0046 widens `jobs.job_type` with
`describe_character_design` (the downgrade deletes those jobs).

M34 (built, migration 0044, library characters in narration projects): **project_characters**
(above). Only an addition; the downgrade deletes the narration scenes' `scene_characters`
rows, then the table.

M33 (built, migrations 0039–0043, quality; only additions):
- 0039: `projects.recurring_subjects` (jsonb `[{"id", "name", "description"}]`, default `[]`)
  and `scenes.subject_ids` (jsonb, default `[]`); episodes keep both empty.
- 0040: `quality_mode` (`QualityMode`: `off` / `on`) and `image_candidates` (1 / 2) on
  `series` (defaults `off`, 1) and `projects` (nullable: set for narration, null for episodes).
- 0041: `audio_assets.review` and `line_audio_assets.review` (jsonb: `pitch`, `speech`,
  `redo_of`, `redo_job_id`, `take`); `jobs.job_type` gains `review_audio`.
- 0042: `video_clip_assets.review` (jsonb: `frames`, `issues` with `frame` and `seconds`);
  `jobs.job_type` gains `review_clip`.
- 0043: `scenes.end_frame` (`EndFrameMode`: `off` / `on`, default `off`), `scenes.end_state`
  (text), `image_assets.kind` (`ImageKind`: `scene` / `end_frame`, default `scene`); the
  one-current index becomes `(scene_id, kind)`.
`image_assets.review` (M32) gains `severity` per issue, `is_auto_fix`, `auto_fix_job_id`,
`auto_fix_skipped`, and `candidate`. A regenerate reason is no column: it is the job
payload's `regenerate_reason`.

M32 (built, migration 0037, shot plan and image check): `scenes.shot` (`SceneShot`, `TEXT`
+ `CHECK`, nullable), `scenes.has_dialogue_on_screen` (bool, nullable),
`image_assets.review` (jsonb, nullable); `jobs.job_type` gains `review_scene_image`. Only
nullable columns added and one `CHECK` widened; the downgrade deletes the check jobs.

M31 (built, migration 0036, clip sound): **ambience_operations** (`clip_asset_id` fk
cascade, indexed; `job_id` unique: one paid generation per job; `status`
(`VideoOperationStatus`), `provider` (`AmbienceProviderName`: `placeholder` /
`runpod_foley`), `model`, `operation_name` (unique, nullable), `prompt_snapshot`,
`duration_ms`, `file_path`, `started_at`, `finished_at`, `error_message`); `jobs.job_type`
gains `generate_ambience`; `CostKind` gains `ambience` (provider `runpod`, units as clips).
Only additions; the downgrade deletes the ambience jobs and costs.

M31b (built, migration 0038): `ambience_operations.provider` allows `elevenlabs_sfx` (a
`CHECK` widened); the downgrade deletes those operations and their jobs.

M29 (built, migration 0035, character library and photos): `series.is_library` (bool,
default false; partial unique index on `owner_id` where true); `characters.style_prompt`
(text, null: library characters only), `characters.source` (`CharacterSource`: `described` /
`photo`, default `described`), `characters.library_character_id` (fk characters, `SET NULL`,
indexed), `characters.library_snapshot` (jsonb, null), `characters.photo_rights_confirmed_at`
(timestamptz); **character_photos** (`character_id` fk cascade, `position`, `file_path`,
`mime_type`, `orientation`); `jobs.job_type` gains `describe_character_photos` and
`import_character_photo`. Only additions; nothing moved.

M28 (built, migration 0034, ElevenLabs): `tts_provider` of `series` and `projects` allows
`elevenlabs`; `voice_replacements.reason` allows `tts_provider_changed`;
`dialogue_lines.audio_tags` (jsonb, default `[]`); `audio_assets.words_path` and
`line_audio_assets.words_path` (nullable). Only columns added and `CHECK`s widened; nothing
moved.

M27 (built, migration 0033, Veo removed): `series.video_engine`, `projects.video_engine`,
`series.video_model_tier`, `projects.video_model_tier`, and `video_clip_assets.tier` are
dropped (with their `CHECK`s; the narration-only `CHECK` no longer names them);
`series.mouth_motion` defaults to `closed`, and every series still `talking` that never made a
clip (no clip version in any episode) became `closed`; `scenes.ambience_prompt` (text, default
`''`). Old Veo rows stay: clips keep `provider = gemini` (still allowed by the `CHECK`), their
`video_operations` (with `api_key_id`) and `generation_costs` rows are untouched. The downgrade
brings the columns back filled (`runpod_wan`; tier `lite`, or a clip's tier from its Veo model).

M26 (built, migration 0032): `image_assets.character_regions` (jsonb, nullable: not found
yet): one entry per character shown in an episode scene, `{"character_id", "box", "source"}`,
`box` `[ymin, xmin, ymax, xmax]` in 0–1000 of the image or null (not in the picture),
`source` `detected` / `edited`; `jobs.job_type` gains `detect_character_regions`
(`target_id` = the image version; payload `scene_id`, `character_ids`, `previous`).

M25 (built, migration 0031): `series.video_engine` and `projects.video_engine` (`VideoEngine`:
`veo` / `runpod_wan`; series default `veo`; narration projects only, part of the narration-only
`CHECK`; every existing row got `veo`, so nothing changed for it; dropped in M27); `scenes.clip_source` gains
`lip_sync` (`ClipSource`: `ai` / `lip_sync` / `camera`); `video_clip_assets.provider` gains
`runpod_wan` and `runpod_talking_head`. A RunPod job's `video_operations.operation_name` is
`runpod:{endpoint_id}:{job_id}:{token}` (the token names its objects in R2); cost rows use
provider `runpod`, kind `video`.

M38 (built, migrations 0053–0055; only additions): 0053 **waitlist_requests** (`name`,
`email` lower-case, `wants`, `company`, `locale`, `status` (`WaitlistStatus`: `pending` /
`approved` / `dismissed`), `ip_hash`); 0054 `sessions.scope` (`SessionScope`: `app` /
`admin`, default `app`), **access_grants** (`email` unique lower-case, `invited_by` → users
`SET NULL`, `note`), **admin_audit_log** (`actor_id` → users `SET NULL`, `action`,
`target_type`, `target_id` text, `before`, `after` jsonb); 0055 `users.job_concurrency`,
`users.video_concurrency` (int, null = default), `users.storage_quota_bytes` (bigint, null =
default), **user_storage_usage** (`user_id` pk → users cascade, `bytes` bigint, `is_stale`,
`reconciled_at`).

M40 (built, migration 0056; only additions, with a downgrade): on `users` `password_hash`,
`password_set_at`, `failed_login_count` (int, default 0), `locked_until`,
`totp_secret_ciphertext`, `totp_nonce`, `totp_wrapped_key` (bytea), `totp_master_key_id`,
`totp_enabled_at`, `totp_last_step` (bigint); **admin_sign_in_attempts** (`ip_hash`,
`created_at`; rows older than 15 minutes deleted when an attempt is recorded).

M42 (built, migration 0057; with a downgrade): **plans**, **plan_prices**, **credit_packs**,
**plan_entitlements**, **credit_entries** (user, `bucket` `monthly` / `lasting`, `delta`,
`kind` `grant_monthly` / `grant_once` / `purchase` / `admin_grant` / `admin_deduct` /
`charge` / `refund` / `expire`; `reservation` / `reservation_release` allowed but unused),
**subscriptions**, **billing_transactions**, **billing_checkout_sessions**,
**billing_customers**, **billing_events**; on `users` `plan_id`, `credits_monthly`,
`credits_lasting`; `voice_replacements.reason` gains `platform_key`; on `jobs` `reserved_credits`,
`credits_settled_at` (every job finished before it marked settled); the seeded draft
catalog, and 250 lasting credits to every existing user.

M43 (built, migration 0058; only additions, with a downgrade): **coupons**,
**feature_flags**, **engine_switches**, **announcements**, **platform_settings**
(maintenance, spend alerts), **invite_codes**, **admin_user_notes**, **sign_in_events**,
**provider_throttles**, **worker_heartbeats**; a checkout's `coupon_id` and discounted
`amount_usd`; `billing_transactions.refunded_usd`, `refund_requested_at`, and the status
`partially_refunded`; `plans.archived_at`; users' tags and entitlement overrides; the
waitlist's `source`.

M47 (built, migration 0060; with a downgrade): **credit_gifts** (`name` jsonb `{"en", "az"}`,
`credits`, `kind` (`GiftKind`: `first_n` / `code`), `max_claims`, `code` (unique, upper-case),
`starts_at`, `ends_at`, `is_active`, `claims_count`, `note`; CHECKs: a code exactly for `code`,
`max_claims` for `first_n`) and **credit_gift_claims** (`gift_id` `RESTRICT`, `user_id` `SET
NULL`, `google_sub`, `email`, `claimed_at`; unique per gift and user, and per gift and
`google_sub`); `credit_entries.kind` gains `gift`; `users.signup_ip_hash` (indexed with
`created_at`); the `open_signups` flag on, the Free plan's `one_time_credits` 0, and the
inactive launch gift seeded. The downgrade removes the gift entries from the balances.

M52 (migrations 0064–0066, with downgrades): `coupons.intervals` (jsonb `["month"]` /
`["year"]`, default `[]` = every interval); `billing_transactions.period_start` (the
subscription period a payment paid, Paddle's `billing_period.starts_at`; null for packs);
0066 `billing_transactions.refund_adjustment_ids` (jsonb, default `[]`: the Paddle
adjustments already applied) and `credits_removed` in the `email_messages.kind` and
`notifications.event` `CHECK`s.

Migrations: every schema change is an Alembic revision. Never edit a migration that has been applied.

---

## 7. API contract

Base: `/api/v1`. All errors return:
```json
{ "error": { "code": "invalid_transition", "message": "Human-readable text", "details": {} } }
```

M41 (`app/errors.py`, `app/api/request_id.py`): every response carries `X-Request-ID` (an
incoming id of 8–64 `[A-Za-z0-9._-]` is kept, otherwise 12 hex characters), every log line of
the request has it as `request_id`, and every error body repeats it as `details.request_id`.
An unexpected error is `500 internal_error` "Something went wrong on our side." (never the
exception's text). A database that cannot be reached, and every request after shutdown has
begun, is `503 unavailable` with `Retry-After: 5`; rate limits (`429 rate_limited`: the
waitlist, admin sign-in) send `Retry-After` too. With `APP_ENV=development` only,
`GET /dev/raise?status=500|503|429` fails on purpose so the apps' error states can be seen.

| Method | Path                                             | Purpose                                   | Returns |
|--------|--------------------------------------------------|-------------------------------------------|---------|
| GET    | `/projects`                                      | List narration projects                   | 200     |
| GET    | `/review-queue`                                  | Projects and episodes with something waiting for review (`review_count` > 0), latest first | 200 |
| POST   | `/projects`                                      | Create project                            | 201     |
| GET    | `/projects/{project_id}`                         | Project with scenes and current assets    | 200     |
| PATCH  | `/projects/{project_id}`                         | Update settings                           | 200 + invalidations |
| DELETE | `/projects/{project_id}`                         | Delete project and its files (409 while it has active jobs) | 204 |
| POST   | `/projects/{project_id}/advance`                 | "Continue": next stage if its gate is met | 200     |
| POST   | `/projects/{project_id}/script/generate`         | Queue script generation                   | 202 + job |
| POST   | `/projects/{project_id}/scenes`                  | Add a scene (cartoon: no narration, optional `character_ids`) | 201     |
| PATCH  | `/scenes/{scene_id}`                             | Edit narration / image_prompt / position / character_ids (cartoon; M34 narration: its library cast) / motion_prompt / ambient_mode (M19; explicit null = the default) / clip_source (`ai`, `camera`; M25: `lip_sync`) | 200 + invalidations |
| DELETE | `/scenes/{scene_id}`                             | Remove scene                              | 204     |
| POST   | `/scenes/{scene_id}/split`                       | Split in two at `at` (narration: character offset; episode: line index); the second part becomes a new scene after it | 200 + scene, new_scene, invalidations |
| POST   | `/scenes/{scene_id}/merge-next`                  | Join the next scene into this one and delete it with its media (409 for the last scene) | 200 + invalidations |
| POST   | `/scenes/{scene_id}/rewrite`                     | Queue a rewrite suggestion of the scene's script (`{"instruction"}`, ≤ 500; narration: new text; episode: one new text per line, same speakers); `GET /jobs/{id}` carries it as `scene_rewrite`; nothing changes until applied with the usual edits | 202 + job |
| POST   | `/scenes/{scene_id}/script/approve`              | Approve scene script                      | 200     |
| POST   | `/projects/{project_id}/script/approve`          | Approve all scene scripts at once         | 200     |
| POST   | `/projects/{project_id}/images/generate`         | Queue images for scenes lacking one (two steps, see below) | 202 + jobs |
| POST   | `/scenes/{scene_id}/image/regenerate`            | Queue a new image version; body `{"instruction"}` (optional, ≤ 500) makes it an edit of the current image | 202 + job |
| POST   | `/scenes/{scene_id}/image/approve`               | Approve current image                     | 200     |
| POST   | `/projects/{project_id}/images/approve`          | Approve every scene image waiting for review (409 if none) | 200 + project |
| GET    | `/scenes/{scene_id}/images`                      | Every image version, newest first         | 200     |
| POST   | `/scenes/{scene_id}/images/{asset_id}/restore`   | Make an older image version current again (→ `pending_approval`) | 200 + invalidations |
| POST   | `/scenes/{scene_id}/image/regions/detect`        | M26: queue finding the shown characters' boxes on the current image (small paid text call) | 202 + job |
| PATCH  | `/scenes/{scene_id}/image/regions`               | M26: the user's boxes (`regions`: `{character_id, box}`, null box: not in the picture) | 200 + invalidations |
| POST   | `/projects/{project_id}/audio/generate`          | Queue audio for scenes lacking one (`include_existing: true`: every scene) | 202 + jobs |
| POST   | `/scenes/{scene_id}/audio/regenerate`            | Queue a new audio version                 | 202 + job |
| POST   | `/scenes/{scene_id}/audio/approve`               | Approve current audio                     | 200     |
| POST   | `/projects/{project_id}/audio/approve`           | Approve every scene audio (episode: line audio) waiting for review, as the single approvals do (409 if none) | 200 + project |
| GET    | `/series/{series_id}/spending`                   | M17: "Spent", reserved, limit, remaining budget, and `unknown_price_kinds` of a series | 200 |
| GET    | `/projects/{project_id}/spending`                | M17: "Spent" and `unknown_price_kinds` of an episode or narration project | 200 |
| GET    | `/video-pricing`                                 | M27: `ai` (the server's AI clip engine: provider, model, `basis` `compute` \| `free`, estimated `price_per_second_usd`, `max_segment_seconds`, `is_platform`, `is_allowed`, `unavailable_reason`) and `lip_sync` (the talking head, same shape, or null); M31: `ambience` (the clip sound engine: provider, model, basis, price per second, `is_platform`, `is_allowed`, `unavailable_reason`, `is_automatic`; null when off; M31b: `basis` `per_second` for ElevenLabs, `is_commercial_use_allowed`, false for MMAudio) | 200 |
| GET    | `/projects/{project_id}/clips/estimate`          | M17: clip plan + estimated cost per scene and in total (`scope=missing\|all`), with the AI engine's `provider`, the `resolution`, and its price per second; M25: each scene's `provider` and `sources` (AI, lip-sync, camera: provider, cost, `problem`); M31: each scene's `ambience_cost_usd` (the sound that would follow, or null) and `ambience_total_usd` | 200 |
| POST   | `/projects/{project_id}/motion-prompts/generate` | M17: queue motion prompts for scenes with an empty one (`include_existing`; `scene_ids`: only those scenes, rewritten; 422 for another project's scene) | 202 + job |
| POST   | `/projects/{project_id}/clips/generate`          | M17: queue clips for scenes lacking one (`include_existing`, `expected_cost_usd`) | 202 + jobs |
| POST   | `/scenes/{scene_id}/clip/regenerate`             | M17: queue a new clip version (`expected_cost_usd`; M33: optional `reason`) | 202 + job |
| POST   | `/scenes/{scene_id}/end-frame/generate`          | M33: queue the scene's end frame, an edit of its approved image with `end_state` (reserved like an image; 409 without an approved image) | 202 + job |
| POST   | `/scenes/{scene_id}/end-frame/approve`           | M33: approve the current end frame | 200 |
| POST   | `/scenes/{scene_id}/clip/approve`                | M17: approve the current clip             | 200     |
| POST   | `/projects/{project_id}/clips/approve`           | Approve every scene clip waiting for review (409 if none) | 200 + project |
| GET    | `/scenes/{scene_id}/clips`                       | M17: every clip version, newest first     | 200     |
| POST   | `/scenes/{scene_id}/clips/{asset_id}/restore`    | M17: make an older clip version current again | 200 + invalidations |
| GET    | `/scenes/{scene_id}/clips/{asset_id}/continue`   | Whether a failed clip can keep its finished segments: counts, remaining seconds, `cost_usd`, `problem` | 200 |
| POST   | `/scenes/{scene_id}/clips/{asset_id}/continue`   | A new clip version keeping the finished segments, generating only the rest (`expected_cost_usd`) | 202 + job |
| POST   | `/scenes/{scene_id}/clips/{asset_id}/ambience/restore` | M19: queue a free job joining the segments' sound into the clip's ambience | 202 + job |
| GET    | `/scenes/{scene_id}/clips/{asset_id}/ambience`   | M31: a generated sound for this clip version: provider, `cost_usd`, `can_generate`, `problem` (M31b: also `no_prompt`), `has_ambience`, the latest sound job | 200 |
| POST   | `/scenes/{scene_id}/clips/{asset_id}/ambience/generate` | M31: queue the clip's sound (`expected_cost_usd`; paid on RunPod or, M31b, ElevenLabs) | 202 + job |
| GET    | `/audio-mix`                                     | M19: the ambience level, ducking, and ramp (for the preview) | 200 |
| GET    | `/series/{series_id}/music`                      | M20: the music library, the price of a generation, upload limits | 200 |
| POST   | `/series/{series_id}/music/upload`               | M20: upload a track (multipart: `file`, `role`, `title`, `rights_confirmed`) | 202 + job |
| POST   | `/series/{series_id}/music/generate`             | M20: generate an instrumental track (`role`, `title`, `prompt`, `expected_cost_usd`) | 202 + job |
| POST   | `/music-tracks/{track_id}/approve`               | M20: approve a track waiting for review | 200 |
| DELETE | `/music-tracks/{track_id}`                       | M20: delete a track and its file (409 while used or being made) | 204 |
| GET    | `/music-tracks/{track_id}/file`                  | M20: the track's audio (supports Range) | 200/206 |
| GET    | `/projects/{project_id}/music`                   | A narration project's own music library (422 for an episode) | 200 |
| POST   | `/projects/{project_id}/music/upload`            | Upload a track to a narration project's library (as the series upload) | 202 + job |
| POST   | `/projects/{project_id}/music/generate`          | Generate a track for a narration project (as the series generation) | 202 + job |
| GET    | `/series`                                        | List series                               | 200     |
| POST   | `/series`                                        | Create a series (standards)               | 201     |
| GET    | `/series/{series_id}`                            | Series with standards, style images, characters (current design views, readiness) | 200 |
| PATCH  | `/series/{series_id}`                            | Update standards                          | 200 + invalidations |
| DELETE | `/series/{series_id}`                            | Delete series, its episodes, characters, and files (409 while any job is active) | 204 |
| POST   | `/series/{series_id}/style-images`               | Upload a style reference image (multipart) | 201    |
| DELETE | `/series/{series_id}/style-images/{image_id}`    | Remove a style reference image            | 204     |
| GET    | `/series/{series_id}/style-images/{image_id}/file` | The style image file                    | 200     |
| POST   | `/series/{series_id}/locations`                  | Add a location from an uploaded image (multipart: `file`, `name`, `description`; PNG/JPEG/WEBP detected; at most 20 per series; names unique ignoring case) | 201 |
| POST   | `/series/{series_id}/locations/from-scene`       | Save an episode scene's approved image as a location (`scene_id`, `name`, `description`) | 201 |
| PATCH  | `/locations/{location_id}`                       | Rename / redescribe a location (applies to later generations) | 200 |
| DELETE | `/locations/{location_id}`                       | Delete a location and its image (409 while a scene is set in it) | 204 |
| GET    | `/locations/{location_id}/file`                  | The location image | 200 |
| GET    | `/series/{series_id}/episodes`                   | Episodes of a series                      | 200     |
| POST   | `/series/{series_id}/episodes`                   | Create an episode with its cast (`character_ids`) | 201 |
| POST   | `/projects/{project_id}/cast`                    | Episode: add a ready character to the cast (M34, narration: a library character, §5) | 200    |
| DELETE | `/projects/{project_id}/cast/{character_id}`     | Episode: remove a cast member (409 while it speaks or is shown; M34 also narration) | 204 |
| PATCH  | `/projects/{project_id}/cast/{character_id}`     | M34b, narration: a cast member's `look` (`project_style` \| `library`) | 200 + invalidations |
| POST   | `/projects/{project_id}/reopen`                  | Episode: reopen a completed episode (§5)  | 200 + invalidations |
| POST   | `/series/{series_id}/characters`                 | Add a character (omitted `voice_name`: an unused voice) | 201 |
| GET    | `/characters/{character_id}`                     | A character with its current design views, `has_approved_designs`, `is_ready` | 200 |
| PATCH  | `/characters/{character_id}`                     | Edit name / personality / look / voice / voice style | 200 + invalidations |
| DELETE | `/characters/{character_id}`                     | Remove a character (409 while in a cast)  | 204     |
| POST   | `/characters/{character_id}/archive`             | Archive: kept in its episodes, cannot join a cast | 200 |
| POST   | `/characters/{character_id}/unarchive`           | Unarchive                                 | 200     |
| GET    | `/library`                                       | M29: the user's character library (`series`, null until started) and `max_characters` | 200 |
| GET    | `/characters/{character_id}/usage`               | M34: a library character's series copies and the narration projects casting it (`series_copies`, `narration_projects` with stage) | 200 |
| POST   | `/library`                                       | M29: start the library (`{"language"}`; idempotent) | 200 |
| POST   | `/series/{series_id}/characters/from-library`    | M29: copy a library character (`library_character_id`, `look` `series_style` \| `library`, `name`) | 201 + character, jobs |
| POST   | `/characters/{character_id}/library/update`      | M29: take the library character's current views again (`look`) | 200 + character, jobs |
| POST   | `/characters/{character_id}/save-to-library`     | M29: copy a series character into the library (`name`) | 201 |
| POST   | `/series/{series_id}/characters/from-photos`     | M29: a character from 1–3 photos (multipart `name`, `files`, `likeness_consent` (M52)) | 201 + character, jobs |
| POST   | `/characters/{character_id}/photos`              | M29: add photos (multipart `files`, `likeness_consent` (M52)) | 201 + character, jobs |
| GET    | `/characters/{character_id}/photos/{photo_id}/file` | M29: a photo (metadata stripped)       | 200     |
| DELETE | `/characters/{character_id}/photos/{photo_id}`   | M29: delete a photo (409 while the main design generates) | 204 |
| POST   | `/characters/{character_id}/photos/describe`     | M29: queue a description from the photos (`GET /jobs/{id}` carries it as `character_draft`) | 202 + job |
| POST   | `/characters/{character_id}/designs/main/from-photo` | M29: the photo as it is as a new main version (`photo_id`; free) | 202 + job |
| POST   | `/characters/{character_id}/designs/{view}/regenerate` | Queue a new version of one view (`main` first; turnaround views need an approved `main`) | 202 + job |
| POST   | `/characters/{character_id}/turnaround/generate` | Queue every turnaround view lacking one (none, `draft`, `failed`) | 202 + jobs |
| POST   | `/characters/{character_id}/designs/{view}/approve` | Approve a view's current version        | 200     |
| GET    | `/characters/{character_id}/designs/{view}`      | Every version of one view, newest first   | 200     |
| POST   | `/characters/{character_id}/designs/{view}/{asset_id}/restore` | Make an older version of a view current again | 200 + invalidations |
| POST   | `/characters/{character_id}/voice/preview`       | Queue a sample of its voice (body `{"text": null}`) | 202 + job |
| GET    | `/characters/{character_id}/voice/previews/{job_id}/file` | The sample of a succeeded preview or design job | 200 |
| POST   | `/characters/{character_id}/voice/design`        | Queue a Voice Design candidate (body `{"prompt": null}`; Gemini series only) | 202 + job |
| GET    | `/characters/{character_id}/voice/candidates`    | Open candidates (sample URL, expiry) and the per-character limit | 200 |
| GET    | `/characters/{character_id}/voice/candidates/{candidate_id}/sample` | A candidate's sample (MP3) | 200 |
| POST   | `/characters/{character_id}/voice/candidates/{candidate_id}/use` | "Use this voice": the character's voice becomes it | 200 + invalidations |
| POST   | `/characters/{character_id}/voice/candidates/{candidate_id}/discard` | "Discard": released at once | 204 |
| POST   | `/series/{series_id}/characters/draft`           | M16: queue a `CharacterDraft` from a name or phrase (body `{"phrase"}`, 1–100 characters; `409` for a full series); when the job has succeeded, `GET /jobs/{job_id}` carries it as `character_draft` | 202 + job |
| POST   | `/characters/{character_id}/voice/suggest`       | M16: queue 3 voice suggestions with samples (body `{"include_designed_voice": false}`) | 202 + job(s) |
| GET    | `/characters/{character_id}/voice/suggestions`   | M16: open suggestions (reason, sample URL) | 200    |
| GET    | `/characters/{character_id}/voice/suggestions/{suggestion_id}/sample` | M16: a suggestion's sample (MP3) | 200 |
| POST   | `/characters/{character_id}/voice/suggestions/{suggestion_id}/use` | M16: the character's voice becomes it; the round's other suggestions and its designed candidate are discarded (separately designed candidates stay) | 200 + invalidations |
| GET    | `/voice-replacements?series_id=&project_id=`     | M15: undismissed voice replacement notices | 200    |
| POST   | `/voice-replacements/{replacement_id}/dismiss`   | M15: hide a notice                        | 204     |
| GET    | `/voice-design`                                  | Availability and stored voices vs. Google's limit ("Designed voices: N / 200") | 200 |
| GET    | `/series/{series_id}/jobs?status=active`         | Active series-level jobs (designs, previews, Voice Design) | 200 |
| POST   | `/scenes/{scene_id}/lines`                       | Cartoon: add a dialogue line (M28: optional `audio_tags`) | 201 + invalidations |
| PATCH  | `/lines/{line_id}`                               | Edit text / style / speaker / position / `audio_tags` (M28) | 200 + invalidations |
| DELETE | `/lines/{line_id}`                               | Remove a line                             | 204     |
| POST   | `/lines/{line_id}/audio/regenerate`              | Queue a new audio version of one line     | 202 + job |
| POST   | `/lines/{line_id}/audio/approve`                 | Approve a line's current audio            | 200     |
| GET    | `/lines/{line_id}/audio`                         | Every audio version of a line, newest first | 200   |
| POST   | `/scenes/{scene_id}/lines/audio/approve`         | Approve every line audio of a scene awaiting review | 200 |
| POST   | `/projects/{project_id}/render`                  | Queue final render (`burn_subtitles` omitted: the project's default) | 202 + job |
| POST   | `/projects/{project_id}/render/approve`          | Approve render → project `completed`      | 200     |
| POST   | `/series/{series_id}/exports/zip`                | M18: queue a ZIP of every completed episode's approved render | 202 + job |
| GET    | `/series/{series_id}/exports/{job_id}/file`      | M18: the ZIP of a succeeded export job (attachment) | 200 |
| GET    | `/series/{series_id}/compilations`               | M18: compilations of a series             | 200     |
| POST   | `/series/{series_id}/compilations`               | M18: create (`title`, `project_ids` in order, `has_title_cards`) | 201 |
| PATCH  | `/compilations/{compilation_id}`                 | M18: edit title, episodes, order, title cards | 200 + invalidations |
| DELETE | `/compilations/{compilation_id}`                 | M18: delete a compilation and its files   | 204     |
| POST   | `/compilations/{compilation_id}/render`          | M18: queue a compilation render (every episode `completed`) | 202 + job |
| POST   | `/compilations/{compilation_id}/render/approve`  | M18: approve the current compilation render | 200   |
| GET    | `/jobs/{job_id}`                                 | Job status (for polling)                  | 200     |
| POST   | `/jobs/{job_id}/cancel`                          | M36: cancel a queued job ("Cancelled", its asset failed, its reservation released); a clip or sound waiting on RunPod is cancelled there by the runner; `409 job_running` while a handler runs it | 200 + job |
| GET    | `/status`                                        | M43: `maintenance` (`is_on`, `message` en / az), `paused_engines` (engine, reason), current `announcements` | 200 |
| GET    | `/features`                                      | M43: `disabled`: the features switched off for the signed-in user | 200 |
| GET    | `/billing/catalog`                               | M42: public plans and packs (localized names, prices, entitlements, `is_available`), `provider`, `credit_cost_usd`, `credits_per_video_minute` | 200 |
| GET    | `/billing/me`                                    | M42: plan, entitlements, subscription, credits (`monthly`, `lasting`, `held`, `available`, `is_unlimited`), `has_portal` | 200 |
| POST   | `/billing/checkout`                              | M42: a checkout for `plan_price_id` or `credit_pack_id`: `redirect` (fake: the studio's checkout page) or `overlay` (Paddle.js: client token, price id, custom data) | 201 |
| GET    | `/billing/checkout/{checkout_id}`                | M42: the checkout's order and status (`open`, `completed`, `failed`) | 200 |
| POST   | `/billing/fake/sessions/{checkout_id}/complete`  | M42, fake provider only (404 otherwise): `{outcome}` `succeeds` \| `declined` \| `needs_verification` | 200 |
| POST   | `/billing/subscription/change`, `/cancel`, `/resume` | M42: upgrade now / downgrade at renewal, cancel at the period's end, resume | 200 |
| GET    | `/billing/portal`; `/billing/transactions`; `/billing/credits` | M42: the provider's customer portal URL; payments with invoice links; the credit history (M52: a provider's refusal is `502 billing_provider_error`) | 200 |
| GET    | `/billing/transactions/{transaction_id}/invoice` | M52: a fresh invoice link of one's own paid payment from the provider (another's: 404) | 303 |
| POST   | `/billing/webhooks/{provider}`                   | M42 (public): signed provider events, stored then processed once | 200 |
| PUT    | `/account/api-key`                               | M42: `410 gone` (the platform pays; `GET` and `DELETE` stay) | 410 |
| GET    | `/gifts/available`                               | M47: the `first_n` gift offered to this user (`{gift}` or `{gift: null}`; null for admins) | 200 |
| POST   | `/gifts/claim`                                   | M47: claim it (`{gift_id}`): `{credits, gift}`; `409 gift_unavailable` with `details.reason` | 200 |
| POST   | `/gifts/redeem`                                  | M47: redeem a code (`{code}`): `{credits, gift}`; `422 gift_invalid`, `409 gift_unavailable` | 200 |
| GET    | `/public/gift`                                   | M47 (public): the launch gift's name, credits, places, and what is left, or null | 200 |
| *      | `/admin/gifts`                                   | M47: list, create, `PATCH /{id}` (locked fields `409 gift_has_claims`), `/{id}/claims`, `/{id}/claims.csv` | 200 / 201 |
| GET    | `/projects/{project_id}/estimates`               | M36: each scene's image, end frame, and speech price, and what is still missing per stage (`storyboard_usd`, `voiceover_usd`, `animation_usd`) | 200 |
| GET    | `/series/{series_id}/estimates`                  | M36: the price of one design view | 200 |
| GET    | `/projects/{project_id}/clips/eta`               | M36: every active clip (`waiting_for_slot`, `in_queue`, `running`, seconds elapsed and left) and the project's ETA | 200 |
| PUT    | `/projects/{project_id}/auto-clips`              | M36, narration: start clips as soon as a scene is ready (`is_enabled`, `expected_cost_usd`: the total of the missing clips the user saw); 422 for an episode | 200 + jobs |
| GET    | `/scenes/{scene_id}/audio`                       | M36: every audio version of a narration scene, newest first | 200 |
| POST   | `/scenes/{scene_id}/audio/{asset_id}/restore`    | M36: make an older audio version current again | 200 + invalidations |
| POST   | `/lines/{line_id}/audio/{asset_id}/restore`      | M36: the same for a line | 200 + invalidations |
| GET    | `/projects/{project_id}/renders`                 | M36: every render version, newest first | 200 |
| POST   | `/projects/{project_id}/renders/{asset_id}/restore` | M36: make an older render current again (→ `pending_approval`) | 200 + invalidations |
| POST   | `/scenes/{scene_id}/image/reuse`, `/end-frame/reuse`, `/clip/reuse`, `/audio/reuse`; `/lines/{line_id}/audio/reuse` | M36: "Use this version again": a draft current version back to review when its inputs are unchanged (`409 inputs_changed`, `details.changed`) | 200 + invalidations |
| POST   | `/scenes/{scene_id}/clips/{asset_id}/use-clean-part` | M37: a free `trim_clip` job: a new clip version cut before the intruder (409 unless the check allows it) | 202 + job |
| POST   | `/projects/{project_id}/cast/{character_id}/replace` | M37, narration: another library character takes the member's place, look, scenes, and name in the image prompts (`with_character_id`) | 200 + invalidations |
| GET    | `/projects/{project_id}/script/outline`          | M33: the story outline of the latest succeeded script job, or null | 200 |
| GET    | `/account/regenerations`                         | M33: the user's regenerations counted by reason code (all time) | 200 |
| GET    | `/projects/{project_id}/jobs?status=active`      | Active jobs for a project                 | 200     |
| GET    | `/assets/{asset_type}/{asset_id}/file`           | Stream media file (supports Range); `?download=true` sends it as an attachment. Types: `images`, `audio`, `renders`, `character-designs`, `line-audio`, `clips` (M17), `compilation-renders` (M18); `?kind=subtitle` (audio, line audio, renders) or `?kind=ambience` (clips, M19) | 200/206 |
| GET    | `/voices?provider=gemini&language=az-AZ`         | Voices of one TTS provider (default: `TTS_PROVIDER`), cached; each with the user's stored `sample_url` in that language (null until made); M28 `provider=elevenlabs`: the platform account's voices (cached server-wide for an hour), `sample_url` = ElevenLabs' own free preview (an absolute https URL); 409 if unavailable | 200     |
| GET    | `/tts-providers`                                 | Every TTS provider: availability, reason, default; M28: `is_platform`, and ElevenLabs unavailable (the platform reason) to a role that may not use it | 200     |
| POST   | `/voice-samples`                                 | Hear a prebuilt voice before choosing it (`voice_name`, `language`): the stored sample (200) or a `sample_voice` job making it (202; ask again once it succeeded); 422 for a voice that is not prebuilt | 200 / 202 + job |
| GET    | `/voice-samples/{voice_name}/file?language=`     | The signed-in user's stored sample of a prebuilt voice (404 until made) | 200 |
| GET    | `/health`                                        | Liveness + ffmpeg availability + `can_burn_subtitles` | 200     |
| GET    | `/auth/config`                                   | M21 (public): Google sign-in configured, dev sign-in enabled | 200 |
| GET    | `/auth/google/login`                             | M21 (public): redirect to Google (PKCE, state, nonce) | 302 |
| GET    | `/auth/google/callback`                          | M21 (public): sign in, set the cookies, redirect to the app (or `/sign-in?error=`) | 303 |
| POST   | `/auth/dev-login`                                | M21 (development only, else 404): sign in by email (`{"email"}`) | 200 |
| GET    | `/auth/me`                                       | M21: the signed-in user, `is_age_confirmed` | 200 / 401 |
| POST   | `/auth/confirm-age`                              | M21: record "I am 18 or older" (CSRF) | 200 |
| POST   | `/auth/logout`                                   | M21: end this session (CSRF) | 204 |
| POST   | `/auth/logout-all`                               | M21: end every session of the user (CSRF) | 204 |
| GET    | `/account/gemini-terms`                          | M22: the current Gemini terms (Markdown), version, `is_acknowledged` | 200 |
| POST   | `/account/gemini-terms/acknowledge`              | M22: acknowledge the current version (`{"version"}`; 409 for an older one) | 200 |
| GET    | `/account/api-key`                               | M22: `has_key`, `last4`, `validated_at`, `can_store_keys` (never the key) | 200 |
| PUT    | `/account/api-key`                               | M22: save or replace the key (`{"api_key"}`): terms, a free check with Google, then encrypted; designed voices the new key cannot reach are replaced | 200 + `replaced_voice_count`, invalidations |
| DELETE | `/account/api-key`                               | M22: remove the key (409 while provider work runs); its designed voices are replaced | 200 + `replaced_voice_count`, invalidations |
| DELETE | `/account`                                       | M22: delete the account (`{"confirm_email"}`; 409 while any job runs) | 202 |
| GET    | `/account/storage`                               | M38: `used_bytes`, `limit_bytes`, `reconciled_at`, `is_stale` | 200 |
| GET    | `/account/cleanup`                               | M38: old versions "Free up space" may delete, grouped per project / series, with sizes | 200 |
| POST   | `/account/cleanup`                               | M38: delete chosen versions (`items: [{asset_type, asset_id}]`; protected ones skipped) | 200 + counts, `freed_bytes` |
| GET    | `/account/voice-samples`                         | M38: the size of the user's stored voice samples | 200 |
| DELETE | `/account/voice-samples`                         | M38: delete them (made again on the next play; 409 while one is made) | 204 |
| POST   | `/deletions/preview`                             | M38: each item's name, size freed, and the problem a delete would hit | 200 |
| POST   | `/deletions`                                     | M38: bulk delete (≤ 50 items, each its own single delete; 404/409 go to `skipped`) | 200 + `deleted`, `skipped`, `freed_bytes` |
| DELETE | `/projects/{project_id}/thumbnail`               | M38: every thumbnail of the project (409 while one is drawn) | 204 |
| DELETE | `/projects/{project_id}/publish-kit`             | M38: the publish kit and its thumbnails (409 while written) | 204 |
| POST   | `/public/waitlist`                               | M38 (public): request access (`name`, `email`, `wants`, `company`, `locale`, honeypot `website`; 429 `rate_limited`) | 202 |
| GET    | `/auth/admin/me`; POST `/auth/admin/dev-login`, `/auth/admin/logout` | M38: the admin session on the admin origin (admin-scope; `no_access` for anyone but an active admin); M40: `me` carries `must_set_up_totp`, the Google route is gone | 200 / 204 |
| POST   | `/auth/admin/login`                              | M40: email + password (admin origin; `401 invalid_credentials`, `429 rate_limited`): a session, or `totp_required` with a `challenge` | 200 |
| POST   | `/auth/admin/login/totp`                         | M40: the challenge and a 6-digit code: a session (`401 invalid_code` / `challenge_expired`) | 200 |
| GET    | `/auth/admin/security`                           | M40: password set and when, TOTP on / pending / required, `can_set_up_totp`, lockout | 200 |
| POST   | `/auth/admin/password`                           | M40: change (or, without one, set) the password; other admin sessions end | 200 |
| POST   | `/auth/admin/totp/setup`, `/totp/enable`, `/totp/disable` | M40: a pending secret (`secret`, `secret_groups`, `otpauth_uri`), turn it on with a code, turn it off with the password and a code | 200 |
| *      | `/admin/*`                                       | M38: the admin panel's API (§5 "Admin panel"): overview, users (+ limits, sessions, storage reconcile), access grants, waitlist, jobs (+ cancel), project view, costs (+ CSV, per video), audit log; 404 without an admin session | 200 / 404 |

Rules:
- Endpoints that start AI work return `202 Accepted` with the job object. They never wait for the result.
  The request validates (409 on invalid transitions), creates the new asset version as `generating`,
  and queues the job in one transaction; the job does the provider / ffmpeg work.
- Work for a stage needs the project to have reached it: images `storyboard` or later, audio
  `storyboard` or later too (audio depends only on the approved script, so it can be made while
  the storyboard is reviewed; `AUDIO_FROM_STAGE` in `voiceover_service.py`), render `render` or
  later (409 otherwise). Advancing keeps every gate: `storyboard` → `voiceover` still needs every
  image approved, `voiceover` → `animation` every audio. Character designs and voices are
  series work and need no stage.
- A completed episode is read-only: every change to it is `409` until `POST .../reopen`.
- `PATCH /projects/{project_id}`: `title`, `topic`, `tts_provider`, `voice_name`, `narration_style`,
  `style_prompt` can always change and apply to generations started afterwards. A change of
  `voice_name`, `narration_style`, or `tts_provider` makes the audio spoken with that voice `draft`
  (§5; `409` while any of it or the render is `generating`); the response is the project plus
  `invalidations`, and the UI offers "Regenerate all audio" (`include_existing: true`).
  `tts_provider` and `voice_name` are validated together: `422` unless the provider is available
  and the voice is one of its voice IDs (`is_valid_voice`: Gemini prebuilt names or
  `voice_...` / `voicekey_...`; M28 ElevenLabs: 20 letters and digits). `POST /projects`
  validates them the same way; an omitted `tts_provider` means `TTS_PROVIDER`. M28: a change
  of `tts_provider` gives the narrator the `voice_name` sent with it, or a default voice of the
  new provider (a visible replacement); choosing `elevenlabs` is `403 engine_not_allowed` for a
  role that may not use the platform engines. `language`, `aspect_ratio`,
  `target_duration_seconds` shaped the script: changing them once the project has scenes is `409`.
  `POST /projects` creates narration projects only: a `format` field is `422` with a message
  pointing to `POST /series/{series_id}/episodes`. A body-level validation error uses its own
  message as the error `message`.
- `PATCH /projects/{project_id}` on an episode accepts only `title`, `topic`,
  `target_duration_seconds` (`409` once it has scenes), and `is_subtitles_enabled`; an explicit
  null for the last two means the series default. Inherited standards are `422` there and change
  on the series. `is_subtitles_enabled` is `422` for a narration project (it chooses per render).
- `POST /series` and `PATCH /series/{series_id}` validate `tts_provider` + `voice_name` like a
  project (M28: `gemini` or `elevenlabs`; a provider change follows §5). Changes that invalidate episodes in progress are `409` while any affected
  asset or render is `generating`.
- `POST /series/{series_id}/episodes` (`title`, `topic`, `character_ids`, optional overrides):
  `422` for a character of another series, `409` for a character that is not
  ready or archived, more than 6 cast members is `409`.
- Style reference images: PNG, JPEG, or WEBP only, detected from the file content (magic bytes),
  never from the file name or the declared content type (`422` otherwise, also for an empty file);
  at most `STYLE_IMAGE_MAX_BYTES` (10 MB, `413` beyond), at most `SERIES_MAX_STYLE_IMAGES` (3) per
  series (`409`). The stored extension comes from the detected type.
- `POST /projects/{project_id}/script/generate` is allowed when the project has no scenes, or when no
  scene script is approved and no scene has an image or audio version (episode: no line audio
  either); the job then replaces every scene. An episode's script job never creates characters. Otherwise `409` (edit scenes instead). Also `409` while a script job is queued or running;
  during that time adding, editing, deleting, and approving scenes is `409` too.
- `POST /projects/{project_id}/images/generate` (body `{"skip_reference": false}`): while scene 1 has
  no approved current image, only scene 1 is queued and the response has `is_awaiting_reference: true`.
  After the user approves scene 1, calling it again queues every other scene lacking an image (none,
  `draft`, or `failed`); they get scene 1 as the reference. Approving scene 1 never queues anything
  by itself. `skip_reference: true` queues every scene at once, without a reference. Nothing to queue
  is `409`. Audio generation queues every scene lacking audio the same way. The Storyboard page
  offers a per-viewer opt-in ("start the remaining scenes as soon as I approve scene 1", kept in
  the browser): the client then sends this same request right after the approval succeeds; the
  approval itself still queues nothing. An episode has no
  two-step flow: every scene lacking an image is queued at once, with its characters' design views
  (§8); `409` if a character it shows is not ready.
- `POST /projects/{project_id}/audio/generate` (body `{"include_existing": false}`): with
  `include_existing: true` every scene gets a new audio version in one transaction (e.g. after a
  voice or narration style change); the previous versions are invalidated as on regenerate. `409`
  if any scene's audio or the render is `generating` (nothing is queued then). In a cartoon the same
  endpoint queues one `generate_line_audio` job per line; scene-level audio endpoints are `409`.
- Episode: adding, editing, or deleting lines and cast members is `409` for narration projects,
  while a script job is queued or running, and while the render is `generating`. `422` for a
  speaker or scene character outside the cast, or `narration` on an episode scene. A scene has at
  most 8 lines (`409` beyond). `PATCH /lines/{line_id}` tells an explicit `"character_id": null`
  (narrator) from an omitted field.
- Characters: `422` for a taken or reserved (`narrator`) name or a voice the series' provider
  lacks; at most 12 per series (`409` beyond; M29: `LIBRARY_MAX_CHARACTERS` in the library;
  `style_prompt` is `422` outside it). A character change that would invalidate an episode
  in progress follows §5 (`409` while an affected asset is `generating`).
- `POST /characters/{character_id}/voice/design`: `409` unless the series' `tts_provider` is
  `gemini` and Voice Design is available (the user's key, M22), while a design job of the character is
  queued or running, when the character has 3 open candidates, and when the app has
  `VOICE_DESIGN_MAX_STORED_VOICES` voices stored. An omitted prompt is built from the character's
  name, personality, and visual description. It never changes the character's voice. M31b:
  without the user's key it is `409 api_key_required` (like every missing-key error).
- "Use this voice" is `409` for a candidate that is no longer one (used, discarded, expired) or
  has no sample yet, and while any of the character's line audio in an episode in progress is
  `generating` (§5); a candidate of another character is `404`.
- Audio generation and regeneration use the **project's own** `tts_provider` (episode: its
  series'), never the default.
  `409` (with the reason in `details`) when that provider is not available, e.g. a real Gemini
  engine without the user's key (M22). A queued job whose provider became unavailable fails with
  the reason.
- While the current render is `generating`, image, audio, and clip (re)generation is `409` too.
- Clips (M17) need the project at `animation` or later and the scene's image and audio approved
  (`409` otherwise). Every paid clip request carries `expected_cost_usd`, the estimate the UI
  showed; the server recomputes it and answers `409` (`cost_changed`, new estimate in `details`)
  when it differs, so nothing paid starts without the user having seen its price. A scene whose
  plan needs more than `VIDEO_MAX_SEGMENTS_PER_SCENE` segments is `409` (`scene_too_long`: split
  it). While a scene's clip is `generating`, editing its `image_prompt` or `motion_prompt`,
  regenerating or restoring its image, and deleting it are `409`.
- Video engines (M25, M27): the AI clip engine is the server's `VIDEO_PROVIDER` (`placeholder`
  or `runpod_wan`; `gemini` is refused at start: "Veo was removed (M27)"); series and projects
  have no `video_engine` or `video_model_tier` any more (sent ones are ignored). Setting a
  scene's `clip_source` to `lip_sync`, and queueing an AI or lip-sync clip on RunPod, are `403
  engine_not_allowed` for a role that may not use the platform engines (§5); keeping a source
  someone else chose is not checked. Queueing a clip with an engine this server cannot call is `409
  engine_not_configured`. `lip_sync` is `409 lip_sync_not_possible` (`details.reason`:
  `no_character_shown`, `too_many_characters` (more than 4 shown), `no_speaker_shown`, and
  M26 `regions_missing` (a speaking character shown without a box) for an episode scene;
  `audio_not_approved` for any scene). Choosing `lip_sync` does not check the boxes (they
  may still be detected); queueing the clip does. The UI therefore lets the user choose
  lip-sync when `regions_missing` is its only problem (the card then shows the detection
  and "Generate clip" waits for the boxes), and shows the boxes on every episode scene
  with several characters and an approved image, whatever its source, unless lip-sync is
  impossible there for another reason.
- Character regions (M26): `POST /scenes/{scene_id}/image/regions/detect` queues a
  `detect_character_regions` job (a small paid text call: reserved, `budget_exceeded`,
  `api_key_required` as any text job; `409` while one runs for the image, while the scene's
  lip-sync clip or the render generates, for a narration scene, without characters shown or a
  finished image). `PATCH /scenes/{scene_id}/image/regions` (`regions`: 1–6 `{character_id,
  box}`; `box` null: not in the picture) stores the user's boxes (`edited`); characters not
  sent keep theirs; `422` for a character not shown or a bad box; `409` as for detect. Both
  answer the scene with `invalidations`. Approving the image of a lip-sync scene with several
  characters (single or all) queues a detection by itself when it has no boxes (best effort:
  skipped without a key or past the budget; the approval never fails for it). M32: a running
  image check (`review_scene_image`) counts as a detection (it brings the boxes): detect,
  edit, and the approval's own detection wait for it (`409` / nothing queued).
  `expected_cost_usd`, `cost_changed`, and `budget_exceeded` apply to RunPod clips (their
  estimate is GPU time, §8).
- Series settings and the narration project form show the AI engine as a label ("Wan 2.2,
  ≈ $x/s (GPU time)", "Test mode" for the placeholder, or why it cannot be used: "AI video is
  not available for your account" / "not set up on this server"; M27), the resolution (the
  final video's size), the mouths, and the clip sound; the Animation page shows the engine,
  the cost per scene, and the total before "Generate all clips", and every regenerate button
  shows its cost. Each clip card offers AI video, lip-sync, and camera move with their engine
  and cost, or why one is disabled (a source that cannot be used blocks "Generate clip");
  lip-sync clips preview at 1.0x.
- `PATCH /scenes/{scene_id}` (and every other change listed with "+ invalidations") returns the
  changed item plus `invalidations`: every item that became stale (`item_type`, `item_id`,
  `reason`, `project_id` of the episode it belongs to, `details`; the last two always present,
  null when not set), so the UI can show what changed and why. Voice replacements carry
  `details` (§5).
- Asset `file_url` / `subtitle_url` are relative to the API base URL.
- M46: the API stays under `/api/v1`; only the studio's pages moved, to `/app/*`. URLs the
  backend builds into the studio go through `app/studio_urls.py` (`studio_url`): the Google
  callback lands on a safe `next` (sent to `GET /auth/google/login?next=`, kept in the
  short-lived `sign_in_next` cookie) or on `/app`; checkouts return to
  `/app/billing/checkout/{id}` (fake page and Paddle's success URL). The studio's old
  addresses (`/projects/...`, `/series/...`, `/account/billing`, ...) answer 308 to the same
  page under `/app`, query kept (`LEGACY_REDIRECTS`, `next.config.ts`).
- M31b: the status reads that show why something is unavailable (`/voice-design`,
  `/tts-providers`, a music library's `generation`) carry `unavailable_code` next to
  `unavailable_reason`: `no_api_key` or `engine_not_allowed` for the reasons the interface
  translates (`unavailableText` in `lib/error-message.ts`), null otherwise. The interface
  also translates the errors `api_key_required`, `budget_exceeded` (from its `details`),
  and `engine_not_allowed` by their code; any other server text stays English.
- M33: `PATCH /projects/{project_id}` takes `recurring_subjects` (narration only; the whole
  list, at most 4, names unique ignoring case; entries with an `id` keep it), `quality_mode`,
  and `image_candidates` (narration projects; a series sets them on `PATCH /series`).
  `PATCH /scenes/{scene_id}` takes `subject_ids` (narration; `422` for an unknown id),
  `end_frame`, and `end_state`. The image, scene audio, line audio, and clip regenerate
  bodies take an optional `reason` (`code`, `note` ≤ 200): images `hands` / `face` / `other`;
  speech `voice` / `pronunciation` / `other`; clips `hands` / `face` / `wrong_motion` /
  `other` (`422` for a code of another kind). `/video-pricing` carries `quality` (the worst
  case per scene: `scene_usd`, `extra_usd`, `extra_with_candidates_usd`, percents,
  `is_free`). `POST .../motion-prompts/generate` takes `fix_issues` (the clip check's issues
  as problems to avoid). A clip check's frame is served by the clip's media route with
  `?kind=review_frame&frame=k`. An AI clip of a scene with `end_frame` on and no approved
  end frame is `409 end_frame_missing`; the clip estimate gives each such scene
  `end_frame_cost_usd`. Speech and clip versions carry their `review`.
- M34: `POST /projects` takes `character_ids` (0–4 library characters, the cast rules of §5);
  `ProjectRead.library_cast` lists them (`LibraryCastMemberRead`: id, library `series_id`,
  name, personality, look, current `designs`, `has_approved_main`, `is_archived`; empty for
  episodes). A Gemini HTTP 402 (empty prepaid balance) is `gemini_billing`.
- M36: `POST /scenes/{id}/image/regenerate` takes `source_scene_id` with an `instruction`:
  an edit of an earlier scene's approved image ("Start from scene N's image";
  `reference_snapshot` `{"type": "image"}` + `{"type": "source_scene"}`; `422` for this or a
  later scene or another project's, or without an instruction; `409` without an approved
  image). `PATCH /projects/{id}` and `PATCH /series/{id}` take `pronunciations` (the whole
  list; `422` on an episode) and `auto_start_clips` (series; narration projects use
  `PUT .../auto-clips`). The media route takes `size=thumb` for images and design views
  (the 320 px JPEG, or the full file when there is none). `GET /account/events` carries
  `is_unresolved` on failed jobs, and the Home "Failed" count only what is still failed.
- M34b: `POST /projects/{id}/cast` takes an optional `look` (narration; `422` for an
  episode), and `LibraryCastMemberRead` carries it.
- M32: a scene carries `shot` and `has_dialogue_on_screen` (episode scripts; null
  otherwise), an image version its `review` (`{issues: [{code, detail}]}`, null until
  checked).
- Approve endpoints validate via the state machine and return `409` on invalid transitions.
- Project responses (and everything the UI polls) carry only **current** assets. Loading a project
  loads only `is_current` rows (view-only `current_*` relationships; the full version lists are
  `lazy="raise"`). Version history is served only by the versions endpoint.
- Media URLs include the asset version (`?v=3`) so the browser never shows a cached old file.
- `?download=true` adds `Content-Disposition: attachment`. A render is named after the project
  title (`download_file_name` in `media_service.py`): control characters (CR, LF, ...), quotes,
  backslashes, and other unsafe characters are removed, the title part is at most 80 characters,
  and `video-v{n}.mp4` is the fallback when nothing usable remains.
- M15: the UI has no TTS provider selector (Gemini is the only one; the placeholder engine is a
  server setting). M28: the selector is back wherever a narrator voice is chosen (new series,
  new project, series settings, a narration project's Voiceover page) when more than one
  provider is available; a switch asks for confirmation first. ElevenLabs voices show their
  names; Voice Design is offered only to a Gemini series; an ElevenLabs episode's Script page
  has tag chips under each line (at most two). When Gemini TTS is not available the Voiceover page says why and disables
  generation. After a voice or narration style change the Voiceover page shows what went back to
  draft and offers "Regenerate all audio" (only when some audio exists). Voice replacements are
  shown on the series Characters page and on the Voiceover page of every affected project.
- UI pages (milestone 13): series list, series settings, character studio (main design →
  turnaround → voice), episodes of a series, and the episode's Script / Storyboard / Voiceover /
  Render pages. The home page lists narration projects and series. A new series shows a setup
  checklist (Settings → Characters → Episodes); "New episode" is disabled until a character is
  ready. A completed episode shows "Reopen" behind a confirmation that explains what it does.
- `/health` reports `can_burn_subtitles` (the ffmpeg build has the `subtitles` filter); the UI
  shows the "Burn in subtitles" option as unavailable when it is `false`.
- Frontend types in `src/types/api.ts` are generated from FastAPI's OpenAPI schema
  (`openapi-typescript`). Never hand-write API types.

---

## 8. Pipeline stages in detail

### All Gemini calls

- Go through `create_interaction()` in `providers/gemini_client.py`. It always sends
  **`store=False`**: we need no server-side history, and user prompts must not be kept on Google's side.
- **The one exception is Voice Design** (`providers/gemini_voice_design.py`): a prompted voice can
  only be created with `store=True`, so Google keeps the voice and its description (up to 1 year,
  at most 200 stored voices per Google project). The app limits this by recording every voice it
  creates (`designed_voices`) and deleting it on Google once no character uses it (see
  "Voice Design" below). No other call stores anything on Google's side.
- Every call has an explicit timeout. The SDK's own retries are disabled; `call_with_retry` retries
  only transient errors (timeouts, connection errors, 408, 429, 5xx) with exponential backoff.
  Exception: a 429 whose message reports a zero quota (`limit: 0`, e.g. Free Tier) is permanent —
  the model is not offered on this API tier — and raises `ProviderPermanentError`
  ("Model not available on this API tier; enable billing.").
  M34: HTTP 402 (prepaid credits depleted) is `GeminiBillingError` (code `gemini_billing`,
  never retried); its message starts "Gemini billing (HTTP 402, gemini_billing):" so a
  stored job error can be recognised (`isBillingDepleted`, `LimitHint`).
  Everything else maps to `ProviderPermanentError` / `ProviderValidationError` (`app/errors.py`).
- Text calls send `generation_config={"thinking_level": GEMINI_TEXT_THINKING_LEVEL}` (`low`, `medium`,
  `high`; `minimal` is not supported on `gemini-3.8-flash`). Do **not** send `temperature`, `top_k`,
  or `top_p`: Gemini 3 models ignore them.
- Never log the API key. Full prompts are logged at `DEBUG` only; `INFO` logs model, sizes, timings.
- Structured output accepts only a subset of JSON Schema: the schema sent is `response_schema(model)`
  (`providers/gemini_text.py`), which drops `default`, `minLength`, `maxLength`, `pattern`, and the
  `maxItems` of an array nested in another array's items (a cartoon scene's `lines`: HTTP 400,
  verified 2026-09-29). The prompt states those limits; Pydantic enforces all of them on the answer.

### Stage 1 — Script

- The text provider comes from `create_text_provider(settings)` in `providers/factory.py`, and only
  from there. `TEXT_PROVIDER=placeholder` (default) returns a deterministic `GeneratedScript` offline:
  title = topic, the requested scene count, one template narration sentence per scene in the
  project language (`en`, `az`, `ru`, `tr` by primary subtag; otherwise English), and an English
  `image_prompt`. A scene count outside 3–20 raises `ProviderValidationError`.
  `TEXT_PROVIDER=gemini` uses the Gemini call below.
- Call Gemini with `response_format={"type": "text", "mime_type": "application/json", "schema": ...}`,
  the schema derived from this Pydantic model:
  ```python
  class GeneratedScene(BaseModel):
      narration: str = Field(description="Spoken text for this scene, 1–3 sentences.")
      image_prompt: str = Field(description="Concrete visual description, no text in image.")

  class GeneratedScript(BaseModel):
      title: str
      scenes: list[GeneratedScene] = Field(min_length=3, max_length=20)
  ```
- Validate the response with `GeneratedScript.model_validate_json(...)`. On validation failure, retry once, then fail the job.
- Narration language = `project.language`. `image_prompt` is **always English** (better image quality).
- **Own words** (`ScriptGenerate` body, `services/script_source.py`): `keep_wording` with
  `source_text` (narration projects only) keeps the user's script word for word: one scene
  per paragraph when it has 3–20, otherwise sentences grouped into ~15-word scenes (never a
  sentence split; 422 below 3 scenes); the text model writes only the image prompts
  (`write_image_prompts`, `image_prompts.md`, exactly one per scene). Without it,
  `source_text` (≤ 20 000 characters) or `source_url` is source material the writer bases the
  script on (fenced in the prompt, its instructions ignored). A URL is read when the job runs
  by `providers/web_page.py` (`HttpUrlFetcher`): http(s) on default ports only, no user info,
  every resolved address global (`is_public_address`), the request sent to the checked
  address with the original Host and TLS server name (no DNS rebinding), redirects checked
  again (at most 3), HTML or plain text only, at most 2 MB, 10 s timeout, text extracted
  without scripts or navigation.
- **Measured speech pace (M32, `services/speech_rate.py`).** The words per scene the writer
  is told come from the voices' real pace: words in the text of the owner's approved current
  audio over its `duration_ms` (narration: the narrator's voice in the project language;
  episode: the cast's and the narrator's voices by `voice_snapshot`, in the series language;
  `[tags]` not counted), the latest 40 clips, filtered by `owner_id` (the job runs outside a
  request); below 8 clips or 30 s the default 2.5, clamped to 1.5–4.0. The script job's
  `result` records `words_per_second` and `samples`. The scene count is unchanged.
- **Review pass (M32, `SCRIPT_REVIEW_PASS`, default on since M33).** One more text call
  (`script_review.md`: the hook, speech per scene against the pace, natural language, each
  character's voice, names in image prompts, the shot plan) returns the whole script
  corrected, the same scene count and cast rules (validated, retried once). Best effort: a
  failed review keeps the draft (logged). Its estimate doubles the script job's. The user's
  own words (`keep_wording`) are never reviewed. M33: it also checks the video-model rules,
  the recurring subjects, and the structured image prompts.
- **Outline first (M33, `script_outline.md`).** Before every narration or episode script
  (never for `keep_wording`) a `write_outline` text call returns a `StoryOutline` in English:
  `hook`, `landing`, 2–4 `beats`, and exactly one line per scene (its one visible action and
  how it ends). The script request gets it as "Story outline (follow it: one scene per line,
  in order)". Best effort: a failed outline leaves the script without one (logged). Kept in
  the job's `result.outline`, shown read-only on the Script page
  (`GET /projects/{id}/script/outline`). The placeholder builds one from the topic.
- **Thinking (M33).** The outline, the script, and its review use
  `GEMINI_SCRIPT_THINKING_LEVEL` (default `high`); every other text call
  `GEMINI_TEXT_THINKING_LEVEL`. Estimates count 1 000 / 3 000 / 6 000 thinking tokens for
  low / medium / high (Google publishes no budget; the ledger records `thought_tokens`).
- **Write for the video model (M33).** The script, episode, outline, rewrite, and review
  prompts ask for one main visible action per scene with how it ends; no crowds, fast
  fights, fine hand work, readable text, mirrors, or many small objects; motion that keeps
  the subject in frame. M35a: at natural real-time speed, two or three consecutive beats,
  never slow motion (no slowly / gently / slightly unless the story needs it); the review
  pass rewrites an action written as slow motion.
- **Recurring subjects (M33, narration, `services/recurring_subjects.py`).** The writer
  (and the `keep_wording` image prompt writer) returns 0–4 `recurring_subjects` (`name` in
  the script language ≤ 40 characters, an English `description` of a fixed look) and each
  scene's `subject_names` (validated: unique names, every scene name listed; retried once).
  Stored on the project and as each scene's `subject_ids`; every image prompt of a scene
  that shows one gets "Recurring subject (draw it exactly as described, the same in every
  scene): Name: description" word for word. Editable on the Script page (§5 rows). The
  placeholder writes one subject, "Guide", in every scene. M34: a subject named like a
  character shown in the scene is skipped at prompt time (the cast block carries it).
- **English image prompts (M34b, `services/english_prompts.py`).** Every written image
  prompt (narration and episode scripts after their review, the user's own words' image
  prompts, a scene rewrite) and every recurring subject's description is checked with the
  pure `non_english_words` (`prompt_language.py`: a letter English never uses, such as
  ə ğ ı ş ç ö ü or Cyrillic, outside double quotes and the cast's and subjects' names).
  The flagged texts go once to `english_image_texts` (`english_image_texts.md`: every
  non-English word into English, the rest word for word); a failed or wrong-count answer
  keeps them (logged), never failing the job. The writing prompts say so too ("köhnə taxta
  skamya" becomes "an old wooden bench"). The extra call is not in the script estimate
  (rare and small; its cost is recorded).
- **Structured image prompts (M33).** The writers fill `image`: `shot` (with the lens),
  `subject` (and action), `setting`, `light`, `mood`, joined in that order into the one
  editable `image_prompt` ("Shot. Subject. Setting: … Light: … Mood: …"); a plain
  `image_prompt` string is still accepted as the subject part.
- Scene count is derived from `target_duration_seconds` (~5 seconds per scene since M36).
  The request also states the speech time per scene (`scene_speech_budget` in
  `gemini_text.py`): the target spread over the scenes, never more than
  `MAX_SCENE_SPEECH_SECONDS` (5 since M36: shorter clips are faster and steadier), even if
  the script ends up shorter.
- The writing prompts (script, episode, own script's image prompts, rewrite, translation)
  share the rules that matter downstream: spoken text written natively in the language and
  for a text-to-speech voice (numbers, dates, units in words; no symbols); a hook in scene 1
  and a landing (takeaway or call to action) in the last; image prompts of 40–80 words that
  start with the shot, place each subject in the frame caught mid-action (so it can be
  animated), describe recurring things with the same words, and never name an art style
  (the style prompt is added separately) or ask for text.
- System prompt lives in `app/prompts/script_system.md`, not inline in code.
- Created scenes start as `pending_approval`.

**Episode scripts** (`TextProvider.generate_episode_script`, prompt `episode_script_system.md`)
get the series standards (`world_description`, `tone`, `target_audience`, language) and the
episode's cast (name, personality, visual description of each) and use their own schema,
`GeneratedEpisodeScript` in `providers/base.py`: `title` and `scenes` (3–20: English `image_prompt`
naming the characters shown, `character_names` in the image, most important first, and 1–8 `lines`
of `speaker` (a cast name or `narrator`), `text` in the series language, and `style`). The writer
**never creates characters**: a validator (with the cast as context) rejects any speaker or scene
character that is not in the cast (ignoring case); like any validation failure, that is retried
once, then the job fails. Scene count uses ~7 seconds per scene of the effective target duration
(`CARTOON_SECONDS_PER_SCENE`, M17), so each scene fits one 8 s video segment; the writer
is told usually one to three lines per scene and the same speech budget per scene.
The writer also gets the series' earlier episodes (`previous_episodes` in `script_service.py`:
number by creation, title, and synopsis, oldest first, the last 10), so the story continues
them without retelling them.
**Shot plan (M32).** Each episode scene also has `shot` (`close_up` | `medium_two_shot` |
`wide`) and `has_dialogue_on_screen` (a shown character speaks). Validated with the script
(`check_shot_plan`: dialogue on screen is never `wide` and shows at most two of its
speakers, `MAX_ON_SCREEN_SPEAKERS`; a scene marked so whose speakers are all off screen is
corrected to false). Saved on the scene, shown as a label on the episode Script page (not
editable). The save picks each scene's `clip_source` (`clip_source_for`): dialogue on screen
→ `lip_sync` when the server has the talking head and the owner may use the platform engines
(otherwise `ai`), `wide` → `camera`, else `ai`; the user can change it. An image prompt of a
scene with dialogue on screen gets "The speaking characters face the camera; their faces and
mouths are clearly visible." M36-0: so does every lip-sync scene (narration too), and the
line asks for chest-up framing, hands resting inside the frame or out of it, and no empty
foreground below the speakers (an empty lower frame brought a stray hand into a lip-sync
clip); the episode writer's rule says the same. The placeholder writes scene 1 `wide`, the others
`medium_two_shot` with dialogue on screen.
The placeholder provider writes template lines in `en`/`az`/`ru`/`tr` for the given cast; scene 1
opens with a narrator line.

### Series characters

- **Main design** (`view = main`): `style_prompt` + name + `visual_description` + the rules in
  `character_image.md` (front view, full body, neutral pose, plain background, no text), in the series' aspect
  ratio, with the series' style reference images and no character reference. M29: a library
  character's own `style_prompt` replaces the style; a character with photos sends them (upright)
  as references with `character_photo_reference.md`; a copy drawn in the series' style sends the
  library views of its `library_snapshot` with `character_library_reference.md`
  (`load_design_references`).
- **A missing look** (M34b): `describe_character_design` writes it from the approved main
  design (§5 "A missing look").
- **Turnaround** (`three_quarter`, `side`, `back`): one `generate_character_design` job per
  view, each with the approved current `main` design as reference (read when the job starts; the
  job fails if it is no longer approved) + the style images + `character_turnaround.md` (same
  character, same outfit and proportions, the requested angle, plain background, no text).
- Every view is versioned, regenerated, restored, and approved like a scene image; `reference_snapshot`
  records the main design version a view was made from.
- Voice preview: a `preview_voice` job speaks a sample (the given text, or a greeting in the series
  language) with the character's voice and style **as they were when queued** (payload). The MP3 is
  not a versioned asset; it lives at `series/{series_id}/characters/{character_id}/previews/{job_id}.mp3`.
- A new character gets a default voice of the series' provider (`pick_character_voices`: a voice
  nobody in the series uses yet, the narrator included). When the provider has too few voices a
  voice is shared; that is allowed, and every character response carries the warning
  `shares_voice_with` (`"Narrator"` first, then character names; empty for a voice of its own).
- Characters use any Gemini voice: prebuilt voices, `voice_...` / `voicekey_...` IDs, or a voice
  designed for it.
- **From a name (M16)**: `draft_character` (text provider, `character_from_name.md`, structured
  output `CharacterDraft`, validated like a script: retry once, then fail). Inputs: the phrase,
  the series standards, and the existing characters' names and looks (to stay distinct). The
  name keeps the user's words when they are already a name ("Quzu"); a descriptive phrase
  ("qara quzu") becomes a fitting name. The placeholder text provider returns a deterministic
  draft from the phrase.
- **Voice suggestions (M16)** (`services/character_drafting.py`): `suggest_voices` (text provider, `voice_ranking.md`, structured
  output: `suggestions` of exactly 3 distinct prebuilt voice names with a one-line `reason` in the
  series language, and one `sample_text` of at most `VOICE_SAMPLE_MAX_CHARS` (160) in the series
  language, in character). Unknown voice names are a validation error (retry once). Then each
  voice speaks the sample with the character's `voice_style` (TTS engine as configured); a failed
  sample fails the job and discards that batch. The placeholder text provider ranks
  deterministically (voices not used in the series, in list order). The voice ranker gets
  every prebuilt voice with its description, our traits, and whether the narrator or another
  character already speaks with it. Samples are saved only once all are spoken; suggestion
  IDs are derived from the job and rank (`uuid5`), so a rerun writes the same files and never
  saves a batch twice. With `include_designed_voice` the job itself queues the `design_voice`
  job (same line) when saving, after checking the Voice Design limits again; if they no longer
  allow it, `jobs.result.designed_voice_skipped` says why (else `design_job_id`).
- **Picking a voice (M16)**: "Use this voice" on a suggestion or a candidate makes it the
  character's voice (the usual invalidations) and closes the open suggestion round
  (`close_suggestion_round` in `voice_design_service.py`): its other suggestions are discarded
  (their samples deleted after the commit) and the round's candidate (the `design_voice` job
  named in the round job's `result.design_job_id`) is released unless it was picked. The round
  job's `result` gets `is_closed_by_pick`; a round candidate that is still being designed is
  released as soon as it is recorded. Candidates designed separately stay open. A new
  suggestion request discards the open suggestions first (its round's candidate stays open);
  one suggestion job per character at a time (`409`).

### Voice Design

- `VoiceDesigner` protocol (`providers/base.py`), built only by `create_voice_designer(settings)`;
  Gemini implementation `providers/gemini_voice_design.py`:
  `client.aio.voices.create(voice={"type": "prompted", "prompted": {"input": prompt}}, store=True)`
  and `client.aio.voices.delete(voice_id)`: the **bare** ID. The SDK builds `/voices/{id}` itself;
  its docstring's `voices/{id}` requests `/voices/voices/{id}`, which answers 404 and would count as
  deleted while the voice stays on Google (verified 2026-09-30, google-genai 2.25.0). Explicit
  timeout (`GEMINI_VOICE_DESIGN_TIMEOUT_SECONDS`) and `call_with_retry`, but **create is retried only
  on 429**: a timeout or 5xx may already have created a voice we would lose track of. Without
  `GEMINI_API_KEY` it is an unavailable designer (every call raises `ProviderPermanentError`).
- Designing makes a **candidate**, never an assignment. A `design_voice` job (`target_id` = the
  character; payload: prompt, sample text) creates the voice and **immediately** records it in
  `designed_voices` (status `candidate`, `job_id`) in its own short transaction, before anything
  else, so a crash never loses track of a voice on Google; a rerun reuses that row. It then speaks
  the sample with Gemini TTS and saves it (`sample_path`). A failed sample releases the voice and
  fails the job; a character deleted meanwhile releases it too. The UI plays the sample.
- "Use this voice" sets the character's `voice_name` and `voice_design_prompt` (invalidations as
  any voice change, §5) and the candidate becomes `in_use`. "Discard" releases it at once.
- At most 3 open candidates per character (`MAX_OPEN_CANDIDATES`); unused candidates older than
  `VOICE_CANDIDATE_MAX_AGE_DAYS` (7) are released by the sweep. `VOICE_DESIGN_MAX_STORED_VOICES`
  (200, Google's per-project limit) caps voices stored at once (candidates, in use, released not
  deleted); the series settings show "Designed voices: N / 200".
- **Release** (`services/designed_voices.py`, `sync_designed_voices`): after every change of a
  character's `voice_name` (manual switch, "Use this voice"), a character or
  series deletion (their open candidates are released too), a narrator voice change (series or
  narration project), and a project deletion, every `in_use` voice that no character and no
  narrator uses any more is released (same transaction as the change). A released or candidate
  voice whose ID is used again becomes `in_use`. A voice picked by hand clears `voice_design_prompt`.
- **Deletion on Google** runs in the background, never in a request: `workers/voice_sweeper.py`,
  started with the job runner, every `VOICE_DELETION_INTERVAL_SECONDS` releases expired candidates,
  then deletes released voices, one short transaction per voice after the call. A 404 counts as
  deleted. Other errors set `error_message`, increment `delete_attempts`, and are retried on later
  sweeps with exponential backoff from the interval (at most `VOICE_DELETION_MAX_ATTEMPTS`, then
  left for manual cleanup, logged at `WARNING`).
- **Only voices in `designed_voices` are ever deleted.** Voice IDs the app did not create (typed
  by the user, prebuilt voices) are never deleted, even when unused.

### Stage 2 — Storyboard

- Final prompt = `style_prompt` (episode: the series') + `scene.image_prompt` + aspect-ratio instruction + "no text, no captions, no watermarks".
- **Character consistency:** scene 1's current image is the reference for every other scene. It is
  passed **only if it is `approved` at the moment the generation starts**; otherwise no reference is
  sent (never an unapproved or older version). Scene 1 itself never gets a reference.
  "Scene 1" is **the scene at position 0 at the moment the job starts** (not when it was queued):
  reordering before the job runs changes which image is the reference, and a queued scene moved to
  position 0 gets no reference. In the UI flow, "Generate all images" first queues only scene 1; the
  user approves it and presses the button again to queue the rest (see §7). When generating
  a whole storyboard, generate scene 1 first, approve it, then generate the remaining scenes in
  parallel; scenes generated together with scene 1 get no reference.
- Generate scenes concurrently, limited by `IMAGE_CONCURRENCY` (default 3) using `asyncio.Semaphore`.
- The image provider comes from `create_image_provider(settings)` in `providers/factory.py`, and only
  from there. `IMAGE_PROVIDER=placeholder` (default) draws a PNG locally with ffmpeg: a gradient
  (solid colour if the build lacks `gradients`) at the render resolution (1920×1080 / 1080×1920) with
  "Scene N" and a short prompt excerpt. If the ffmpeg build lacks `drawtext`, or drawing text fails,
  it returns the background only instead of failing. `IMAGE_PROVIDER=gemini` uses Gemini with
  `GEMINI_IMAGE_SIZE` (default `1K`). Services pass `scene_number` (1-based); Gemini ignores it.
- **Edit with an instruction** (`instruction` on regenerate): the new version sends the scene's
  current finished image (its id in the job payload, `edit_of`) as the only reference, with the
  prompt `image_edit.md` ("Edit the reference image: …; change only what this asks, keep
  everything else") plus the frame and no-text rules; `reference_snapshot` records the edited
  version. The image prompt of the scene does not change. `409` while the scene has no
  finished image; the job fails for good if the edited version or its file is gone.
- Save the image in the format the provider returns (Gemini returns JPEG); **no conversion**.
  The file extension comes from the mime type (`image/jpeg` → `jpg`, `image/png` → `png`).
  Store the full prompt in `prompt_snapshot`.
- The reference image is passed with its own mime type (`GeneratedImage(data, mime_type)`).
- **Episode scenes** get no scene-1 reference and no two-step flow. Instead they get the approved
  current **design views** of the characters shown (`scene_characters`, in order), read when
  the generation starts, chosen by `select_reference_views` (`services/reference_selection.py`,
  pure) within `IMAGE_MAX_CHARACTER_REFERENCES` (default 4). The limit counts **images**, not
  characters: Nano Banana 2 takes "up to 4 images of characters to maintain character
  consistency" and up to 10 object images, 14 reference images in all (Gemini image docs,
  verified 2026-09-29).
  - with `n` characters shown and a budget of `B`: if `n ≥ B`, the first `B` characters get one
    view each and the rest none (warning logged, UI warns on the scene card); otherwise each gets
    `B // n` views and the first `B % n` characters one more;
  - a character's views are taken in the order `main`, `three_quarter`, `side`, `back`.
  - Examples with `B = 4`: 1 character → all 4 views; 2 → 2 + 2 (main, three-quarter);
    3 → 2 + 1 + 1; 4 → 1 each (main).
  The series' style reference images (at most 3) are sent too, after the character views, as
  object images (they do not count against `B`). The prompt adds a
  cast block (`cartoon_scene_characters.md`): each shown character's name, look, and which
  reference images show it. `reference_snapshot` stores the ids of every reference sent.
- **Narration scenes with characters (M34).** A narration scene that shows library
  characters sends their approved views first (`select_reference_views`, the same budget;
  a library character may have only its `main`), then, for any scene but the first, scene
  1's approved image as a style reference, with a note in `prompt_snapshot` that it is the
  video's first scene, for its look. At most 5 images. The cast block is
  `narration_scene_characters.md` (keep each one's identity; M34b: each line says to draw
  it in this video's style, quoted, or as its references show it, by the member's `look`).
  Every shown character needs an approved `main` (`409`: "approve it in your library
  first"). A scene without characters is sent exactly as before. The image check, its
  identity references (the characters' mains), and the motion prompt writer use the
  shown characters; boxes and lip-sync stay episode-only.
- **Continuity (M32).** An episode scene set in the same location as the scene before it
  also sends that scene's **approved** current image, after the location image and before
  the style images (decided when the job starts; `reference_snapshot` entry
  `{"type": "previous_scene", "id"}`), and the prompt gets a "Continuity: …" note, appended to
  `prompt_snapshot` when the job starts. A later change of that image invalidates nothing.
- **Image check (M32, `services/image_review.py`, `IMAGE_REVIEW_ENABLED`, default on).** The
  image job queues a `review_scene_image` job for every version it makes (not uploads), in
  the same transaction, when a text engine is usable: reserved like other text work, skipped
  past the series budget. One multimodal call (`image_review.md`) returns `issues` (`code`:
  `character_count`, `faces_hidden`, `text_in_image`, `style_mismatch`, `other`, with one
  English sentence) and, for every listed character, its box (as `DetectedRegions`). The
  issues are stored on `image_assets.review` and shown on the image card while it waits for
  review ("Check before approving"); approval never depends on them. For an episode scene
  with several characters the boxes become the version's `character_regions` with M26's
  rules (`save_found_regions`: never over an edit, not while the lip-sync clip generates,
  `regions_changed`). The placeholder finds no issues and gives equal strips.
  M33: four more codes, `anatomy` (hands, fingers, limbs), `physics` (impossible objects),
  `identity` (a recurring subject or character unlike its reference), and `composition`
  (no room for the action, subject cut at the edge); every issue has a `severity`, `minor`
  or `major` (stored reviews without one read as `minor`), and the card lists majors first.
  At most two identity references go with the check (narration: scene 1's approved image
  for another scene showing a recurring subject; episodes: the approved `main` view of the
  first two characters shown), the subjects' descriptions in the text.
- **Automatic fix (M33, quality mode only).** A check of a generated version that finds a
  `major` issue, while the version is current and waiting for review, queues **one** edit
  of it through the edit-with-instruction path, its instruction built from the major
  issues; reserved like any image, skipped (recorded on the review as `auto_fix_skipped`)
  past the budget or when scenes cannot change. The fixed version records
  `auto_fix_job_id` in the same transaction; the edit's check carries `is_auto_fix` and
  never fixes again. The card says "Fixed automatically"; the first version stays in the
  history.
- **Two candidates (M33, `image_candidates = 2`, quality mode only).** The image job calls
  the image model twice with the same prompt and references: the first image is the job's
  version (current), the second a new non-current `draft` version with its file. Both are
  checked; when the second check finishes, the one with the lower score (a major counts 3,
  a minor 1; the first wins a tie) becomes current through the restore path, unless the
  user acted meanwhile. The automatic fix is decided on the chosen version only. The job's
  estimate is doubled.
- **Regenerate reasons (M33).** A reason on an image regenerate adds "Correction: the
  previous version had …; avoid it." to the prompt; on a clip, a positive line ("Hands keep
  their shape and five fingers throughout."). Speech keeps it only.

**Own media.** `POST /scenes/{id}/image/upload` (PNG/JPEG/WEBP detected, ≤ 10 MB; M52:
`likeness_consent=true`, the same consent as photos, `422` without it, its time stored as
`image_assets.likeness_consent_at`) makes the
user's image the scene's new image version, `pending_approval`, with the usual invalidations
of a new version (no job: no processing). `POST /scenes/{id}/clip/upload` streams a video to
disk (≤ `CLIP_UPLOAD_MAX_BYTES`, 200 MB) and creates a clip version of provider `upload`
(cost 0, the scene's current image in `reference_snapshot`); a free `import_clip` job
(migration 0027) checks it with ffprobe (it must play and `covers_duration` with its whole
seconds), fits it into the clip size (black bars), video only, and keeps its sound as the
clip's ambience (at the reference loudness, like a generated sound); otherwise the job fails for good with the reason (`JobFailed`).

### Stage 3 — Voiceover

- Gemini TTS was the only real TTS provider from M15 (edge-tts and its dependency are
  removed) until M28 added ElevenLabs (below). `TtsProviderName`: `gemini`, `elevenlabs`. `TtsProviders`
  (`services/voice_service.py`) keeps the provider-per-name shape, so another provider can be
  added later without touching services. The **engine** behind `gemini` is chosen by
  `TTS_PROVIDER` in `create_tts_provider(name, settings)` (`providers/factory.py`, the only place
  providers are built): `placeholder` (default) or `gemini` (needs `GEMINI_API_KEY` and
  `GEMINI_TTS_MODEL`; without them it is an `UnavailableTtsProvider` whose every call raises
  `ProviderPermanentError` with the reason). The UI has no provider selector.
- **Placeholder TTS** (`providers/placeholder_tts.py`, M15): for development and tests only.
  Accepts the same voice IDs as Gemini (`is_gemini_voice_id`), ignores voice and style, and makes
  a silent MP3 (ffmpeg `anullsrc`) whose duration comes from the text:
  `max(PLACEHOLDER_TTS_MIN_MS, non_space_chars / PLACEHOLDER_TTS_CHARS_PER_SECOND)`, rounded to
  whole milliseconds, plus `build_proportional_srt`. Deterministic: the same text gives the same
  duration. It lists the Gemini prebuilt voices, so voice pickers work offline.
- `TtsProvider.synthesize(text=, voice=, style=)`: the voice ID and a style instruction are per
  call. Narration passes the project's `voice_name` and `narration_style`. An episode line uses its
  character's `voice_name` (the narrator: the series'), and its style is the character's
  `voice_style` (the narrator: `narration_style`) and the line's own `style`, joined with `; `.
  The text, voice, and style are snapshotted on the line audio version when it is queued.
  `is_valid_voice(voice)` checks the ID's shape (no network).
- Every engine returns MP3 + SRT (`SynthesizedAudio`); storage and render do not know which
  engine made the audio. Measure duration with ffprobe and store `duration_ms`.
- **Gemini TTS** (`providers/gemini_tts.py`): through `create_interaction()` like every Gemini
  call (`store=False`, timeout `GEMINI_TTS_TIMEOUT_SECONDS`, `call_with_retry`). Request:
  `input=[{"type": "user_input", "content": [{"type": "text", "text": narration,
  "annotations": [{"type": "speech_metadata", "style": style}]}]}]` (annotation only when a style
  is set), `response_format={"type": "audio"}`,
  `generation_config={"speech_config": [{"voice": voice_id}]}`. No language is sent: the model
  detects it. The answer is WAV (24 kHz, mono, 16-bit) in `output_audio`; headerless
  `audio/l16` is wrapped as WAV. It is converted to MP3 with ffmpeg (`build_wav_to_mp3_arguments`,
  stdin → stdout). A text answer instead of audio (a known model issue) is
  `ProviderTransientError` and retried; so is HTTP 500.
- Gemini returns no timing data: `build_proportional_srt(text, duration_ms)` (`media/subtitles.py`,
  pure) splits the narration into sentences and shares the WAV duration in proportion to each
  sentence's non-space length; cues touch and the last ends at the duration.
- **ElevenLabs (M28)** (`providers/elevenlabs_tts.py`, built by the factory from
  `ELEVENLABS_ENGINE`: `off` (default: not offered), `placeholder` (free stand-in), or
  `elevenlabs` (needs `ELEVENLABS_API_KEY`; otherwise unavailable with the reason)). A
  **platform engine** like the RunPod ones: paid with the platform's key (registered for
  redaction; the masker also knows the `sk_...` shape), no Gemini key needed for its speech,
  `403 engine_not_allowed` for a role outside `PLATFORM_ENGINES_ALLOWED_ROLES` when choosing
  it or queueing its audio, and its jobs carry `payload.platform_engine = true` (the runner
  checks the role again).
  - Request: `POST /v1/text-to-speech/{voice_id}/with-timestamps?output_format=mp3_44100_128`,
    header `xi-api-key`, body `{text, model_id}` (`ELEVENLABS_TTS_MODEL`, `eleven_v3`); no
    `language_code`, `voice_settings`, or `enable_logging`. Timeout
    `ELEVENLABS_TIMEOUT_SECONDS`. Retried only on 429 and connect errors (a read timeout or a
    5xx may already have billed); other 4xx are permanent with ElevenLabs' message, redacted.
  - The MP3 is stored as is. The words come from the response's character `alignment`
    (`words_from_alignment`, tags dropped): the SRT is exact (`build_timed_srt`: each sentence
    from its first word's start) and the words are stored as `v{n}.words.json`
    (`words_path`). If the aligned words do not match the text, the proportional SRT is used.
  - **Audio tags.** v3 takes no free-text style. The style string becomes at most two tags
    (`providers/audio_tags.py`, pure): a line's `audio_tags` first (`[whispers] [excited]`,
    put before the style by `voice_for`), then a small keyword table over the free text
    (narration style, voice style, line style); the text is sent as `"[tag] [tag] " + text`.
    Gemini never sees tags. The episode script writer may fill a line's `audio_tags` (empty
    for most lines).
  - Voices: the platform account's voices (`GET /v2/voices`, pages of 100, at most 10),
    cached server-wide for an hour; `short_name` = the voice ID (20 letters and digits,
    `is_valid_voice` checks the shape only), `friendly_name` = its name, description from its
    labels; voices verified for the requested language first. Previews: ElevenLabs' own
    `preview_url` (free), served as `sample_url`; `POST /voice-samples` stays Gemini-only.
  - Cost: `characters / 1000 × ELEVENLABS_PRICE_USD_PER_1K_CHARS` (tags included), recorded
    as kind `tts`, provider `elevenlabs`, units `{"characters"}`; estimates and series budget
    reservations use the same formula. The placeholder records nothing.
  - Voice suggestions rank the series provider's voices (ElevenLabs: by ID, from their
    labels) and speak the samples with it; the ranking still needs the user's Gemini key.
    Voice Design stays Gemini-only (`include_designed_voice` and "Use this voice" on a
    candidate are `409` for an ElevenLabs series).
- Gemini voices: the 30 prebuilt voices (name + one-word description, multilingual, static list).
  M16 adds our own `gender` (`female` / `male`) and `tone` (a few words, e.g. "low, warm") per
  voice (`VOICE_TRAITS` in `providers/gemini_voices.py`), used only to rank voice suggestions
  (never shown as facts in the UI or `/voices`). Google does not publish these: the table is
  ours, every entry `is_verified=False` until the user has listened to the voice.
  Extended voice library IDs are passed through `synthesize` unchanged, but project voice
  validation accepts only prebuilt names and `voice_...` / `voicekey_...` until their ID format is
  documented.
- **Voice samples** (`services/voice_sample_service.py`): every voice picker (new project,
  new series, a project's or series' narrator, a character) is a gallery where each prebuilt
  voice has a play button. A voice without a stored sample gets one from a `sample_voice` job
  (an account job: no project, no series; a short paid TTS call with the owner's key, `409
  api_key_required` without one): the voice speaks a fixed sentence in the picker's language
  (`SAMPLE_TEXTS` by primary subtag, `en`/`az`/`ru`/`tr`, otherwise English), no style. The
  file is kept per user, engine, and language (`users/{user_id}/voice-samples/{engine}/{lang}/
  {voice}.mp3`; engine = `placeholder` or the TTS model, so a placeholder's silence is never
  served as Gemini's) and reused; a second request while one is queued gets the same job. A
  sample changes nothing; account deletion removes the user's folder.
- **Speech checks (M33, `services/audio_review.py`, `AUDIO_REVIEW_ENABLED`, default on).**
  Every generated speech file (scene audio, line audio) is checked twice; neither blocks
  approval:
  - **Voice consistency** (free: ffmpeg and numpy, `media/pitch.py`). The audio job measures
    the new file's median pitch (YIN on 16 kHz mono, 60–500 Hz, octave errors dropped)
    before taking its lock and compares it with the project's other approved current speech
    in the same voice (narration: the other scenes; episodes: lines with the same
    `voice_snapshot`). Flagged above `VOICE_PITCH_THRESHOLD_PERCENT` (20: at 15 two approved
    takes of Bulaq were flagged). No result without a reference or with too few voiced
    frames (placeholder silence). The median is always stored (`review.pitch.median_hz`).
  - **Pronunciation and completeness.** A `review_audio` job (queued by the audio job in the
    same transaction like the image check: best effort, reserved, skipped past the budget or
    without a usable text engine) sends the MP3 and the language (`speech_check.md`) and gets
    a transcript only (the expected text is not sent, so it cannot bias it). The comparison
    (`media/speech_check.py`, pure: normalised words, audio tags dropped, difflib) gives
    `skipped`, `extra`, `misread`, and `is_cut_off` (the last two or more words missing);
    flagged when cut off or when the differing words reach `max(2, 10 %)` of the text. The
    placeholder returns the expected text.
  - **Automatic redo (quality mode only).** A version whose checks are complete (pitch
    measured, the speech check finished or not running) and flagged, current, waiting for
    review, and not a redo itself gets **one** regeneration (payload `redo_of`; the version
    records `redo_job_id`), reserved, skipped past the budget. When the redo's checks
    complete, the lower score wins (the pitch difference in units of the threshold, plus the
    differing words, plus 5 for a cut ending; the redo wins a tie); if the original wins it
    is restored and the redo stays in the history.
  The audio input of a check is priced at the model's `input_audio` price (32 tokens a
  second), or its text input price when `GEMINI_PRICES` has none.

### Stage 4 — Animation (M17)

Every scene becomes a short video clip that starts from its approved storyboard image. Since
M27 (Veo removed) an AI clip (`clip_source = ai`) is made by the server's one AI engine,
`VIDEO_PROVIDER`: `runpod_wan` (Wan 2.2 I2V on the platform's RunPod endpoint, §8 "Platform
engines on RunPod") or the free `placeholder` (development and tests). A scene may instead be
lip-synced (`lip_sync`, InfiniteTalk), a camera move (`camera`, free), or the user's own
uploaded clip (§8 "Own media"). The stored clip is video only (`-an` when the segments are
joined) and the render never reads a clip file's audio (a test renders a clip with a
full-scale audio track and checks that it is not heard). A clip's own sound (uploaded clips;
old Veo clips) is kept apart as its **ambience** (M19) and mixed under the voices when the
scene keeps it (§5 "Sound: ambience and music"). Wan and lip-sync clips are silent.

**Old Veo clips (M17–M26) stay readable.** `gemini` stays a `VideoProviderName` (and in the
`video_clip_assets.provider` `CHECK`); no code path creates one. Such clips play, preview,
render (trimmed or slowed to their scene like any fixed-length clip), show in version history
("Veo"), and can be approved, restored, and have their ambience restored. Their
`video_operations` and `generation_costs` rows are kept and still count in "Spent". "Continue"
on a failed Veo clip answers `provider_changed`; a Veo `generate_clip` job still queued fails
("The clip was queued for the gemini video provider, which this server no longer has;
regenerate it."). `VIDEO_PROVIDER=gemini` is refused at start.

**Motion prompts.** `scene.motion_prompt` (English) is written for Wan 2.2 I2V
(`motion_prompt.md`, M27): one paragraph of 40–80 words, in this order: the subject's action
(concrete verbs, one main action per ~4 s, starting from the pose in the image), secondary
motion (hair, clothes, leaves, light) in one sentence, and one simple camera move or a still
camera; everything fits the clip length, phrased positively. The video model does not know the
characters' names, so the writer never uses them: each character is identified by what the
image shows (clothing, hair, colours, place in the frame); age words are banned too. With
`talking` mouths the writer gets who speaks when (`scene_speech`: each line's time in the scene
from its measured audio and the render's gaps, and whether the speaker is in the picture; the
narrator and characters not shown are off screen) and writes lips moving for the speaker in the
picture only, one at a time in line order, everyone else's mouth closed, and nobody's during an
off-screen line. Mouths follow the `mouth_motion` setting (series; narration projects: their
own row): `closed` (the default for both since M27: Wan never moves lips in sync with our
voices) keeps every mouth closed; `talking` lets the speaker move their lips (not lip-synced);
for dialogue the user chooses lip-sync on the scene, and its motion prompt gets the `lip_sync`
rule (never describe a mouth, keep the speaking face in view, camera nearly still; M36-0: head
and eye beats only, the hands stated as still where the image shows them). The video
prompt ends with the matching fixed instruction (`MOUTH_INSTRUCTIONS`, or
`LIP_SYNC_INSTRUCTION`), the style, and the format; it has no sound line, and the negative
prompt (text, captions, subtitles, speech bubbles, watermark, logo) goes to Wan's own
`negative_prompt` input. The shot is silent: the writer never uses words of speech, sound, or
hearing, and the clip card warns when a motion prompt still describes speech (it may move lips
out of time with the voices; use lip-sync). The same job writes `scenes.ambience_prompt` (one
English sentence of the place's quiet sounds, no voices or music), kept for M31's generated
ambience; it is not shown in the UI or sent to the video model yet. Each clip card has "Rewrite"
for its own prompt (asking first when the scene's clip is finished, since a new prompt sends it
to draft and a new clip is paid); "Rewrite every motion prompt" warns about the same. A
`generate_motion_prompts` job (text provider, structured output) writes them for every scene
with an empty one from: the scene's narration (episode: its lines with speakers),
`image_prompt`, the characters shown (name + look), the series tone, the planned clip length,
the mouth rule, and the approved image itself (multimodal input), so the motion fits what is
actually drawn. Changing the setting invalidates nothing (it applies to motion prompts and clips
started afterwards). The user can edit the motion prompt; editing makes the current clip
`draft`. The placeholder text provider writes a template motion prompt and ambience prompt.

**Wan motion prompts (M33).** `motion_prompt.md` asks for one action with its end state
stated ("reaches the spring and stops beside it"), one named camera move (static, slow
push-in, slow pan, slow tilt), and nothing leaving the frame. Wan clips get the default
negative prompt `WAN_NEGATIVE_PROMPT` (deformed hands, extra fingers and limbs, face
morphing, identity change, flicker, jitter, plus text, captions, subtitles, speech bubbles,
watermark, logo) through the existing `negative_prompt` input; the talking head keeps its
own.

**Livelier motion (M35a, `plans/milestones/M35/M35a-decisions.md`).** The template now asks for natural
real-time speed: two or three consecutive beats filling the shot ("lowers her hand, picks
up the mug, takes a sip"), the last reaching its end state as the shot ends, never slowly /
gently / slightly / softly unless the story needs it, and steady (not slow) camera moves; the
lip-sync rule is unchanged. `WAN_NEGATIVE_PROMPT` adds slow motion, sluggish, frozen; at the
Lightning workflow's cfg 1 ComfyUI skips the negative pass, so a negative prompt takes
effect only in the tuning's `base_steps` pass. The clip check's `motion_mismatch` also
covers a clip too slow for its asked actions.

**Clip check (M33, `services/clip_review.py`, `CLIP_REVIEW_ENABLED`, default on).** The clip
job queues a `review_clip` job in the transaction that sends a generated clip (Wan, talking
head, placeholder; not camera moves or uploads) to review, when the owner can use a text
engine; reserved, skipped past the budget. It extracts 6 frames spread over the clip
(`media/clip_frames.py`, JPEG, 512 px wide, `clips/{scene_id}/v{n}/review/frame-{k}.jpg`,
no lock held) and sends them with their times, the scene image, and the motion prompt
(`clip_review.md`). Issues: `face_morph`, `identity_drift`, `anatomy`, `object_vanishes`,
`motion_mismatch`, `frozen`, `flicker`, `other`, each with a severity, a frame, and its time;
stored on `video_clip_assets.review`, shown on the clip card and the Notes tab with the frame.
**A check never regenerates a clip**: the card offers "Regenerate" at its price, or "Fix the
motion prompt" (the motion prompt job with `fix_issues`, which sends the clip to draft after
the usual confirmation).

**End frame (M33, `services/end_frame_service.py`).** A scene's `end_frame` (`off` by
default) makes its AI clip end on a second image. With it on, the motion prompt job also
writes `end_state` (one English sentence, editable on the clip card). The end frame is an
edit of the approved scene image with that sentence: an `image_assets` row with `kind =
end_frame` (sharing the scene's version numbers, one current per `(scene_id, kind)`;
`Scene.current_image` reads only `kind = scene`), generated at the image price, checked like
an image (no boxes, no automatic fix, no second candidate), and approved on the clip card.
The Wan job sends it as `last_image_url` on the last segment only; the placeholder ignores
it. An AI clip with `end_frame` on needs an approved end frame (`409 end_frame_missing`);
the clip records it (`reference_snapshot` entry `{"type": "end_frame"}`). Reopening does
not compare end frames, dubbing does not copy them, and there is no restore route ("Make it
again").

**Clip planning** (`services/clip_planning.py`, pure). The scene length is
`needed_ms = audio duration + SCENE_PADDING_MS (300)`, as in the render. Wan, the talking head,
and the placeholder are `exact_length` providers (`plan_exact_clip`, M25): the clip is the scene
itself, the fewest equal segments of at most `max_seconds` (8 s for Wan and the placeholder,
30 s for the talking head), each rounded up to whole frames (Wan and the placeholder 16 fps);
`segment_seconds` records each one rounded up to whole seconds (a 5.3 s scene is `[6]`, a
13.3 s one `[7, 7]` of 6.69 s each). Nothing is trimmed, and only an AI clip whose scene
later grew is slowed down (`setpts`, within `VIDEO_MAX_SLOWDOWN`); a lip-sync clip always plays
at 1.0x. The fixed-length planner (`plan_clip`: allowed lengths such as Veo's 4, 6, 8 s, the
shortest that covers the rest, a slow-down of at most `VIDEO_MAX_SLOWDOWN` (1.15) instead of an
extra segment) stays for providers without exact length; no current one uses it.
- Several segments are generated **one after the other**: segment `k + 1` starts from the last
  frame of segment `k` (extracted with ffmpeg), with the same motion prompt plus a continuation
  note, and the segments are joined with a hard cut on that shared frame.
- more than `VIDEO_MAX_SEGMENTS_PER_SCENE` (3) segments: `409 scene_too_long`; the user splits the
  scene.
A clip covers a later audio duration (`covers_duration`) when
`needed_ms ≤ sum × VIDEO_MAX_SLOWDOWN`; the plan is kept on the clip (`segment_seconds`).
New scripts aim at scenes that fit one segment: ~5 s per scene (M36:
`MAX_SCENE_SPEECH_SECONDS` 5; the script assistant flags a scene whose speech is longer than
6 s, and the clip card offers "Split into two shots" for a planned clip over 6 s).

**Cost.** Every AI and lip-sync clip is billed by GPU time (RunPod) or free (placeholder,
camera, upload); the per-second Veo price table is gone (M27). `VideoPricing`
(`services/video_pricing.py`, pure): estimated GPU seconds = output seconds ×
`RUNPOD_ESTIMATE_GPU_SECONDS_PER_OUTPUT_SECOND[engine]`, × `RUNPOD_GPU_PRICE_USD_PER_SECOND`
(§8 "Platform engines on RunPod"). The resolution no longer changes a clip's price (Wan makes
720p, the talking head 480p); it only sets the render size. `GET .../clips/estimate` returns the
cost per scene and in total, before anything is queued; the clip version stores its
`estimated_cost_usd`. Regenerating costs the full price again, and the UI says so.

**Spending (M17).** Every paid generation records its **actual** cost in `generation_costs` when
the provider call returns: RunPod clips from the GPU time RunPod reports (billed even when the
clip is later rejected), Gemini text, image, and TTS from the usage tokens in the response ×
`GEMINI_PRICES` (config, per model: input / output token prices, image output price). Only a
generation the provider reports as made (or as having used GPU time) is recorded.
Voice Design has no published price: its calls are recorded with their units and **`cost_usd`
null (price unknown)**, never as $0; the spending endpoints list such kinds in
`unknown_price_kinds`, and the UI shows "Spent: $X (+ Voice Design, price unknown)". Providers
return usage with their result; services write the row (providers never touch the database).
The UI shows "Spent: $X" per series (every row of the series: characters, voices, episodes) and
per episode / narration project. A series may have `spending_limit_usd`: before any paid work of
the series is queued (character designs, voice previews and Voice Design, episode scripts,
images, audio, clips, motion prompts), the service checks
`spent + reserved + estimate ≤ limit`; otherwise `409 budget_exceeded` with `details:
{"remaining_usd", "estimate_usd"}`.
- **Reservation.** The new jobs' estimates are their reservation (`jobs.estimated_cost_usd`),
  stored in the **same transaction** as the check, which holds the series' budget lock
  (`lock_budget`: a transaction-level advisory lock per series, so it cannot deadlock with the
  project or series row locks; the limit is read again under it). Parallel requests ("Generate
  all clips" on several episodes at once) are therefore checked one after the other, each
  seeing the others' reservations.
- `reserved` = for every queued or running paid job of the series, its estimate less the actual
  costs it has already recorded (never below 0): a finished segment's actual cost replaces that
  part of the reservation. A job that ends releases the rest (succeeded: its actual costs are in
  `spent`; failed: only what was actually billed is).
The estimate uses the pricing tables (text and TTS from the text length, images per image, video
from the plan and the GPU-time factor). `expected_cost_usd` is still checked for clips.
Narration projects have no limit (the placeholder providers cost nothing).

**VideoProvider** (`providers/base.py`): built only by the factory (`create_video_provider`
for the AI engine, M27: from `VIDEO_PROVIDER`; the talking head from its own settings).
```python
class VideoProvider(Protocol):
    name: VideoProviderName
    def capabilities(self, resolution: VideoResolution) -> VideoCapabilities
        # model ID, segment lengths (or exact length + max_seconds), fps
    async def start(self, request: VideoRequest) -> str          # the operation name
    async def poll(self, operation_name: str) -> VideoPollResult  # pending | done | failed(reason)
    async def download(self, operation_name: str) -> GeneratedVideo  # MP4 bytes + mime type
    async def cancel(self, operation_name: str) -> ComputeUsage | None  # M25: stop billing
```
`VideoRequest`: first frame (bytes + mime type), prompt, negative prompt, duration seconds, aspect
ratio, resolution; M25: `exact_duration_ms` (exact-length providers) and `driving_audio`
(lip-sync); M26: `speakers` (several characters). `VideoCapabilities` M25: `exact_length`,
`supports_audio_driven`, `max_seconds`. M27 removed the model tier (`capabilities(tier, ...)`,
`VideoRequest.tier`), character reference images (Veo Fast / Standard took them; Wan takes only
the first frame), and `VideoPollResult.is_blocked` (Veo's safety block). The configured providers
sit in `VideoProviders` (`services/video_providers.py`: `VideoProviders(ai, talking_head=...)`,
built by the factory). Services see only this protocol and `VideoCapabilities`; another adapter
(a fal.ai queue: `request_id`, status, result URL) fits the same calls and needs no service
change. An AI engine this server cannot call (no endpoint, key, or object storage) is an
`UnavailableVideoProvider` that plans like Wan, so estimates still work and queueing is `409
engine_not_configured`.

**Placeholder video** (`providers/placeholder_video.py`): draws the clip from the first frame with
ffmpeg (a slow zoom, the old zoompan filter), planned like Wan (M27: exact length, 16 fps, at
most 8 s per segment), with a quiet deterministic brown noise as its sound (so ambience works
offline); `start` returns a fake operation name and `poll` is done at once. Development and
tests only (budget mode's camera clips are a separate, chosen product feature): with it
configured the Animation page says it is in test mode (`/video-pricing` `ai.provider`
`placeholder`, and to set `VIDEO_PROVIDER=runpod_wan`), and every clip it made is labelled a
test clip. While a `generate_motion_prompts` job is active the page shows it ("Writing motion
prompts…").

**The `generate_clip` job** (one per clip version, `target_id` = the clip asset) never starts a
second paid generation for the same segment:
1. For the next segment without a `succeeded` operation: if a `video_operations` row exists, poll
   it; otherwise insert the row as `starting` and **commit**, call `start`, then store
   `operation_name` and `running` in its own short transaction. A `starting` row found on a resume
   (crash between the two) is `failed`, never started again, with a message saying it is unknown
   whether the job started, that **it may have been charged (check the RunPod billing)**, and
   that a regeneration is a new generation at a new price. A `start` that failed with a timeout
   (incl. 408), a 5xx, or an error without a status says the same. A `start` answered with any
   other **4xx** was rejected: nothing was generated or charged, so the version fails with the
   provider's message ("RunPod rejected the request: ...") and "Nothing was generated or
   charged", no billing warning, no cost; the job fails, which releases its budget reservation.
   An upload to R2 that fails before `/run` started nothing either (§8 "Platform engines").
2. While an operation is pending the job does not hold a worker slot: it goes back to `queued`
   with `run_after = now + VIDEO_POLL_INTERVAL_SECONDS` (`wait_count` + 1; `attempts` unchanged).
   An operation running longer than `VIDEO_OPERATION_TIMEOUT_SECONDS` fails (and is cancelled).
3. When it is done: download the segment into `clips/{scene_id}/v{n}/segment-{k}.mp4` (atomic
   write), mark the operation `succeeded`, extract its last frame for the next segment.
   A download that still fails on a network error after object storage's own retries (every
   R2 call: 5 attempts, about 30 s) records the cost and `finished_at` at once, keeps the
   operation `running`, and is tried again on later polls while the MP4 is in R2 (waits up
   to 5 minutes, at most `DOWNLOAD_RETRY_SECONDS`, a day); meanwhile it takes no slot and is
   never cancelled or costed again (fix/r2-network-retries).
4. When every segment is done: join the segments (video only, `-an`), measure the duration, and
   the clip becomes `pending_approval`.
At most `VIDEO_CONCURRENCY` (5 since M35a) operations are `starting`/`running` at once, and
(M35a) at most `RUNPOD_MAX_PARALLEL_WAN` / `RUNPOD_MAX_PARALLEL_TALKING_HEAD` (5 each) of one
engine, counted under the same advisory lock (set each to its endpoint's Max workers, so no
operation waits in RunPod's queue while our operation timeout runs); a job that would
exceed either waits (`queued` again) before starting. A failed operation fails the job and the clip;
the user regenerates (a new version, a new price), or **continues** it. Clips need no Gemini key
(M27); a platform engine needs an allowed role (§5).

**Continue** (`GET`/`POST /scenes/{id}/clips/{asset_id}/continue`, `clip_continuation` and
`queue_clip_continuation` in `animation_service.py`): a failed current clip whose first
segments finished keeps them. A new clip version with the same prompt, plan, model, and
resolution gets those segments' files (hard links) and `video_operations` rows already
`succeeded` (no operation name, no new cost: they were paid by the earlier version's job),
so the job generates only the remaining segments, from the last kept frame. Its
`estimated_cost_usd` and the `expected_cost_usd` the user saw are the price of the remaining
seconds (`cost_changed`, `budget_exceeded` as for any paid clip). No segment is started twice
for one clip version; a segment that failed is generated again only in the new version, after
the user saw its price. `409` (`problem`) when the clip is not the scene's failed current
clip (`not_failed`), nothing finished (`nothing_finished`), the scene's image is no longer the
one the clip starts from (`image_changed`), or another video provider is configured
(`provider_changed`, also every old Veo clip). The failed clip card shows "Parts finished and
kept: 1 of 2. Continue makes only the rest, for $0.30" with the button; an overloaded model
("high demand", 503) is explained as temporary (`LimitHint`).

**Existing projects.** The M17 migration moves every project at stage `render` back to
`animation` (no clips yet) and makes its current render `draft`; completed projects and episodes
keep their stage and render until they change (a reopened episode then needs clips). M27
(migration 0033) changes no clip, stage, or status (§6).

**UI.** The Animation page lists every scene: image, clip player, motion prompt (editable),
plan ("6 s", "7 s + 7 s"), cost, status, regenerate / approve, version history; the header
shows "N of M approved", the engine with its price ("Wan 2.2 · 720p · ≈ $0.0037/s (GPU time)"),
the total estimate, and "Generate all clips (≈ $X.XX)", with a note that the estimate is GPU
time and the recorded cost can differ. The stage stepper has "Animation" between Voiceover and
Render.
**Preview with voiceover** (default when the scene's audio is approved; "Clip only" switches it
off): the clip (muted) and the scene's approved audio play together in the browser, client-side
only (no ffmpeg, no files), timed as the render will cut them: the scene lasts the audio plus
300 ms in whole frames, a shorter clip is slowed down to fill it (`playbackRate`), a longer one is
cut at the scene's end, and an episode's lines follow with the render's gaps. One play / pause
button and one slider drive both; the clip is the clock and audio drifting more than 120 ms is
moved back (`PreviewSync`, `lib/clip-preview.ts`, pure and tested); one preview plays at a
time. The card says that the clip's own sound is not used there.

### Platform engines on RunPod (M25)

Two engines run on our own RunPod Serverless endpoints, from one worker image
(`runpod-worker/`, deployed by hand: `docs/runpod.md`), paid with the platform's
`RUNPOD_API_KEY` and allowed by role (§5 "Accounts and ownership"):

| Provider | Endpoint (`WORKER_ENGINE`) | Used for | Model (what runs) | Clip |
|---|---|---|---|---|
| `runpod_wan` | `RUNPOD_ENDPOINT_WAN_I2V` (`wan_i2v`) | `clip_source = ai` when `VIDEO_PROVIDER=runpod_wan` (M27: the only AI engine) | Wan 2.2 I2V A14B fp8 + 4-step Lightning LoRAs (ComfyUI native) | 1280×720 / 720×1280, 16 fps, `4n + 1` frames, at most 8 s per segment |
| `runpod_talking_head` | `RUNPOD_ENDPOINT_TALKING_HEAD` (`talking_head`) | `clip_source = lip_sync` (whatever `VIDEO_PROVIDER` is) | InfiniteTalk on Wan 2.1 I2V 14B 480p, GGUF Q8 (ComfyUI-WanVideoWrapper): single speaker; M26, 2–4 characters shown: multi with per-speaker masks | 832×480 / 480×832, 25 fps, as long as the driving audio (at most 30 s, one segment) |

A 1080p project gets 720p (Wan) or 480p (talking head) clips; the render scales every clip to
the render size. Neither engine makes sound: their clips have no ambience.

**Exact length.** Both are `exact_length` providers: a clip is the scene itself, the fewest equal
segments of at most `max_seconds`, each rounded up to whole frames (`plan_exact_clip`,
`clip_planning.py`); nothing is trimmed or slowed down. A lip-sync clip plays at 1.0x in the
render and in the preview (`is_speed_fixed`).

**Lip-sync.** The clip follows the scene's **driving audio**, built by the job from the very
audio versions recorded when it was queued (`driving_audio` entries in `reference_snapshot`;
`media/driving_audio.py`, pure): the scene's speech on the render's own timeline (audio + the
300 ms padding), 16 kHz mono WAV. Narration: the approved voiceover from the start (the UI says
it suits an image with one speaking face). Episode: the dialogue laid out with the render's
gaps, keeping only the lines of the one character shown who speaks; every other line (the
narrator, characters off screen) is silence of the same length, so the lips move only while
that character speaks. An episode scene needs a speaking character in its image and every
line's audio approved (`lip_sync_problem`; `409 lip_sync_not_possible`).

**Several characters (M26).** With 2–4 characters shown (`MAX_LIP_SYNC_SPEAKERS`), each one
with a box on the image gets its **own** driving audio (only its lines, silence elsewhere, so
a character who does not speak keeps its mouth closed) and a **mask**: a grayscale PNG at the
image's size, white inside its box grown by 10 % (at least 20/1000) (`media/speaker_masks.py`),
plus a background mask (white outside every box). The boxes come from the current image's
`character_regions`: found by the text model from the image and the shown characters' looks
(`character_regions.md`, structured output `DetectedRegions`, validated against the shown
names: retry once, then fail; the placeholder text provider returns equal vertical strips),
or drawn by the user on the clip card. A character without a box (not in the picture) is part
of the background; a speaking one without a box is `regions_missing`. The clip records the
boxes it used (`reference_snapshot` entry `{"type": "speaker_regions", "image_id",
"speakers": [{"character_id", "box"}]}`), so other boxes later send it to draft
(`regions_changed`). The worker then runs the multi InfiniteTalk weights
(`Wan2_1-InfiniteTalk_Multi_Q8.gguf`, on the network volume) with `audio_1..n` (`para`) and
`ref_target_masks`; one shown character keeps the single workflow unchanged. The detection is
a `detect_character_regions` job (text engine, cost recorded and reserved like other text
calls); it never overwrites boxes the user edited while it ran. The video
prompt gets `LIP_SYNC_INSTRUCTION` instead of the mouth instruction and no sound line, and the
motion prompt writer gets the mouth rule `lip_sync`: never describe a mouth or lips, keep the
speaking face in view, camera nearly still. M36-0: `LIP_SYNC_INSTRUCTION` keeps the hands and
arms still where the image shows them, lets nothing new enter the frame, and keeps the camera
nearly still; the worker's `TALK_NEGATIVE_PROMPT` adds stray hands, arms, limbs, and people
(at the sampler's cfg 1 WanVideoWrapper skips the negative pass, so it has no effect today);
the clip card suggests a closer, chest-up image when the check finds a stray hand in a
lip-sync clip (`needsCloserFraming`). The driving audio is kept next to the clip's
segments (`clips/{scene_id}/v{n}/driving/`).

**The request.** `start` uploads the first frame (and the driving audio) to R2 under
`runpod/{token}/`, signs GET URLs for them and a PUT URL for `runpod/{token}/clip.mp4`
(`OBJECT_STORAGE_PRESIGN_TTL_SECONDS`), then calls `POST /v2/{endpoint_id}/run` once with
`{"input", "policy"}` (`build_job_input`, `execution_policy`, `run_body`: pure, also printed by
`scripts/try_video.py`; `--speaker AUDIO:BOX` for several characters). Worker input: `image_url`, `prompt`, `width`, `height`,
`output_put_url`, `output_content_type` (the PUT must send exactly it), plus `negative_prompt`,
`num_frames`, `fps` (Wan) or `audio_url` (talking head). The worker answers `{"ok": true,
"frames", "seconds"}` or `{"ok": false, "error"}` (the runpod SDK moves `error` into the job's
error: the job is `FAILED`; both shapes fail the clip). `policy.executionTimeout` = 3 × the
estimated GPU time + 240 s (model loading), at least 60 s, at most
`VIDEO_OPERATION_TIMEOUT_SECONDS`; `policy.ttl` = `VIDEO_OPERATION_TIMEOUT_SECONDS`.

**Paid work is started once.** `/run` is retried only on 429 (a timeout or 5xx may already
have queued a job); `/status` and `/cancel` are retried on every transient error. The
`generate_clip` job records the operation before and after `start` (§8 "The `generate_clip`
job"). An upload that fails before `/run` started nothing
(`nothing_started`). When the app gives an operation up (our timeout, a failed poll, crash
recovery or the last attempt, `cancel_abandoned_operations`) it calls `/cancel` and records
what the job used; nothing is ever queued again for that segment.

**Results.** `poll` maps `IN_QUEUE`/`IN_PROGRESS` to pending, `COMPLETED` with `ok` to done,
anything else to failed (the objects are deleted). `download` reads the MP4 from R2 and deletes
the job's objects (a 1-day lifecycle rule on `runpod/` removes leftovers). RunPod keeps a `/run`
result for 30 minutes: an unknown job (`404`) whose MP4 is in R2 is accepted with its estimated
cost (`estimated: true`); without the MP4 the clip fails with "may have been charged, check the
RunPod billing" and is never restarted.

**Cost.** RunPod bills GPU time. Each job's cost is `delayTime + executionTime` (milliseconds,
queue + cold start + run) × `RUNPOD_GPU_PRICE_USD_PER_SECOND`, recorded per segment in
`generation_costs` (provider `runpod`, units in §6), also for a job that failed or was
cancelled after it ran. The ledger can be below the RunPod invoice: idle time after the last
job (endpoint idle timeout ~5 s) is billed but not reported. Estimates (shown before each clip,
`expected_cost_usd`, budget checks and reservations) use `estimated GPU seconds = output seconds
× RUNPOD_ESTIMATE_GPU_SECONDS_PER_OUTPUT_SECOND[engine]` (`VideoPricing`,
`services/video_pricing.py`), calibrated by hand from the ledger (`docs/runpod.md` §7).

**Speed tuning (M30, `plans/milestones/M30/M30-decisions.md`).** A job may carry an optional `tuning`
object; every key left out keeps the setting from before M30, so without it the worker
builds exactly the old workflows. Talking head: `model_format` (`gguf_q8` | `fp8_scaled`:
Kijai's fp8 e4m3fn scaled base and InfiniteTalk files, always changed together;
`fp8_scaled_fast`, fp8 matmul, is refused by the app and the worker: with the LoRA merged
ComfyUI did not start), `attention` (`sdpa` |
`sageattn`: sageattention 1.0.6 in the image), `block_swap` (0–40, default 20; 0 drops the
block swap node), `steps` (4 | 6), `torch_compile`; Wan: `torch_compile` (core
`TorchCompileModel` on both experts). The worker refuses unknown keys or values before
downloading anything and checks a non-default format's files on the volume first. The
backend sends `RUNPOD_TUNING` (JSON by engine, validated at start: a typo stops the server;
`{}` sends nothing); `torch_compile` adds 300 s to `policy.executionTimeout`; the "RunPod
job queued" log line names the tuning. `scripts/try_video.py --tuning` replaces it for one
run and prints `delayTime`, `executionTime`, GPU s per output s, the cost, and a row for
`plans/milestones/M30/M30-benchmarks.md`. Choosing the defaults (and the model label, GPU, and GPU-time
factor) is a manual step after paid runs (`docs/runpod.md` §8): chosen 2026-11-18,
`fp8_scaled` + `sageattn` + `block_swap` 10 on the RTX 4090 (about 25.5 GPU s per output s
warm, 37–47 cold, instead of 47), set in the `.env` (§8.3).
M35a (`docs/runpod.md` §8.4): two more Wan keys against the 4-step Lightning LoRAs' slow
motion, both off by default: `high_noise_lora_strength` (0.25–1.0, node 3's LoRA; same
cost) and `base_steps` (0 | 2: three passes over 6 steps, the high-noise expert without the
LoRA at cfg 3.5 for steps 0–2, then the two Lightning passes; about twice the sampling).
Without them the workflow is the pinned one. The measured A/B: `plans/milestones/M35/M35a-report.md`.

**Finishing and sound (M31, `plans/milestones/M31/M31-decisions.md`).** A job may also carry `finish`
(`RUNPOD_FINISH` by engine, validated at start; `{}` sends nothing and the worker builds the
workflows before M31): `interpolate` (RIFE ×2, `rife49.pth`: Wan 16 → 32 fps, the talking
head 25 → 50 fps) and, for the talking head, `upscale` (Real-ESRGAN ×2, 832×480 →
1664×960, upscaled before interpolating; dropped by the backend for a clip over 11.96 s and
refused by the worker over 300 frames). The last frame is appended once more, so a clip
lasts exactly as before; with finishing the job gets 120 s more `executionTimeout`; the
render's `fps=30` only drops frames. The foley endpoint (`WORKER_ENGINE=foley`,
`RUNPOD_ENDPOINT_FOLEY`, label `RUNPOD_MODEL_FOLEY`) reads the uploaded clip at 25 fps
(shorter side 384), cuts it into the fewest equal chunks of at most 8 s, runs MMAudio
(large 44k v2 fp16, 25 steps, cfg 4.5) on each, joins them, and PUTs a FLAC
(`runpod/{token}/ambience.flac`). Every checkpoint is checked on the volume before a job
runs (nothing downloads at run time). The `generate_ambience` job follows the clip job's
rules: the operation is recorded as `starting` and committed before `/run`, never started
twice, cancelled with its GPU time recorded when given up (the runner's
`_cancel_operations` covers it), recorded as kind `ambience`. `docs/runpod.md` §9 lists the
files, sha256s, the endpoint, and the licence warning.

**End frame (M33).** A Wan job may carry `last_image_url` (only the last segment of a clip
whose scene has an approved end frame). The worker then loads it (a second `LoadImage`, node
17) and swaps `WanImageToVideo` for the core `WanFirstLastFrameToVideo` (same inputs and
outputs plus `end_image`; ComfyUI 0.34.0), with the same model files and Lightning LoRAs.
Without it every workflow is byte-identical (a test pins the old Wan workflow). Verified
2026-11-19: the node is in core, and Comfy-Org's Wan 2.2 14B first-and-last-frame template
uses exactly our files; how closely the 4-step LoRAs reach the end frame, and the VRAM at
720p above 81 frames, wait for a paid clip.

**Verified (with dates).** RunPod docs, 2026-11-16: `/run` body ≤ 10 MB (`/runsync` 20 MB);
`/status` fields `status`, `delayTime`, `executionTime` (ms), `output`, `error`; statuses
`IN_QUEUE`, `IN_PROGRESS`, `COMPLETED`, `FAILED`, `CANCELLED`, `TIMED_OUT`; results kept 30 min
(`/runsync` 1 min); `policy.executionTimeout` 5 s–7 days and `policy.ttl` 10 s–7 days, in ms;
billing per second of a worker's life including cold start and idle timeout; RTX 4090 flex
$0.00037/s. That an expired job answers `404` is our assumption (not documented). R2 docs,
2026-11-16: GET/HEAD/PUT/DELETE presignable, 1 s–7 days, region `auto`, a signed Content-Type
must be sent exactly, lifecycle rules by prefix. 2026-11-17: network volumes mount at
`/runpod-volume` in Serverless workers and tie an endpoint to their data center;
`runpod/worker-comfyui:5.10.0-base` (ComfyUI 0.34.0, torch 2.11, CUDA 12.8) is the newest base
image; the workflows' nodes and settings and every model file (`runpod-worker/workflows.py`,
`docs/runpod.md`). Not yet proven (first build and real clips): the pinned custom nodes on
ComfyUI 0.34.0, Wan 720p on a 24 GB GPU (L40S fallback), and the GPU-time factors.

### Stage 5 — Render

- Per scene (M17): the approved current clip, scaled to the render size, converted to 30 fps, and
  cut to exactly `needed_ms` (audio duration + 300 ms padding, rounded to whole frames): trimmed
  when longer, slowed with `setpts` when shorter (within `VIDEO_MAX_SLOWDOWN`). The clip file's
  own audio is never used; its kept ambience (M19) is mixed under the speech (§5 "Sound:
  ambience and music"). Until M17 the clip is still the zoompan still below.
- Zoompan (before M17 only; afterwards the placeholder video provider uses it): scale the image up
  4× (`ZOOM_UPSCALE_FACTOR`) before `zoompan`, so crop positions move in quarter-pixel steps;
  `zoompan` outputs the render size directly (zooming at 4× output size and scaling down
  afterwards looks the same but is ~30× slower).
- **Each clip carries its own audio:** the scene audio is muxed into its clip and padded with `apad` /
  trimmed with `atrim` to exactly the clip length. Never concatenate audio separately: the 300 ms
  padding would make audio drift further from video with every scene. Clip audio stays PCM
  (`.mkv` intermediates) and is encoded to AAC once, in the final step, to avoid AAC priming at each joint.
- **Stereo from mono speech:** TTS audio is mono. Each scene's audio becomes stereo with
  `pan=stereo|c0=c0|c1=c0` (`SPEECH_TO_STEREO` in `media/ffmpeg.py`): the voice on both channels
  at full level. Never `aformat=channel_layouts=stereo` / `-ac 2`: that upmix goes through the
  centre channel at -3 dB. A cartoon scene's assembled dialogue stays mono until then.
- **Loudness:** the final mix is normalized with ffmpeg `loudnorm` in two passes
  (`media/loudness.py`, pure builders and parser): pass 1 measures the joined scene audio
  (`build_concat_loudness_arguments`, JSON report on stderr), pass 2 applies one linear gain
  from that measurement in the final step (`linear=true`, then `aresample=48000`). Targets come
  from config: `LOUDNESS_TARGET_LUFS` (-16 LUFS integrated), `LOUDNESS_TRUE_PEAK_DBTP`
  (-1.5 dBTP), `LOUDNESS_RANGE_LU` (11). Silence (measured below -70 LUFS) is only resampled.
  Renders made before this change keep their level: completed episodes are never re-rendered
  automatically.
- **Cartoon scene audio** is assembled at render time into `tmp/` (no scene audio asset, no extra
  approval): the approved line audio in order, each trimmed to its measured `duration_ms` and
  followed by silence (`build_dialogue_audio_arguments`): `DIALOGUE_LINE_GAP_MS` (350) when the
  next line has the same speaker, `DIALOGUE_SPEAKER_CHANGE_GAP_MS` (550) when it changes (the
  narrator counts as a speaker), none after the last. The planned length (`media/dialogue.py`) is
  the scene's audio duration; the clip is built from it as above.
- Concatenate the finished clips (concat demuxer; video stream-copied unless subtitles are burned in).
- Subtitles (optional): per-scene SRTs are shifted by each clip's start and merged. If the ffmpeg build
  has no `subtitles` filter, log a warning and render without subtitles. A cartoon scene's SRT is
  merged from its lines' SRTs, shifted by each line's offset, with every cue prefixed `Name: `
  (narrator lines have no prefix).
- Output: H.264 video (`libx264`, `yuv420p`, `-crf 20`, `-preset medium`), AAC audio 192k 48 kHz stereo, `-movflags +faststart`.
- Resolution: 1920×1080 for `16:9`, 1080×1920 for `9:16`, 30 fps. From M17 the render size follows
  the `video_resolution` (720p: 1280×720 / 720×1280; 1080p: as before), so clips are never
  upscaled.
- Build commands as argument lists (`subprocess` with `shell=False`). Never build shell strings.
- ffmpeg never reads stdin: every call gets `stdin` from `/dev/null` (or the bytes it pipes in),
  and progress runs add `-nostdin`. A timed-out **or cancelled** call kills the process and
  waits for it; no ffmpeg outlives the coroutine that started it.
- Write to a temp file, then atomically rename into place.

### Captions and Shorts

- **Word-by-word captions** (`media/captions.py`, pure): `POST /projects/{id}/render` takes
  `caption_style` (`plain` / `highlight`). With subtitles burned in and `highlight`, the
  merged cues become short phrases (≤ 4 words, ≤ 26 characters, never across cues, ending at
  punctuation) in an ASS file at the video size; each cue's time is shared among its words in
  proportion to their length, and the words turn amber as they are spoken (`\k` karaoke
  tags). The render keeps its plain SRT either way. M28: when the audio has word timings
  (ElevenLabs, `words_path`), the render shifts them like the SRT and a cue whose words match
  uses them instead of the estimate (an episode cue's `Name:` label lights with its first
  word); Shorts keep the estimate.
- **Scene timeline**: every render records where each scene sits in the finished video
  (`render_assets.scene_timeline`, `[{"scene_id", "start_ms", "end_ms"}]`, after the intro
  card; migration 0028); older renders have none.
- **Shorts** (`services/short_service.py`): `POST /projects/{id}/shorts` (`scene_ids`,
  `framing` `blur` / `crop`, `has_captions`) cuts the chosen scenes (in render order) of the
  current finished render into a 9:16 MP4 at the video resolution (720×1280 or 1080×1920),
  the whole frame over a blurred copy or cropped to the centre, with word-by-word captions
  from the render's SRT moved to the short's timeline, by a free `render_short` job. `409`
  without a finished render or with one made before the timeline existed (render again).
  A short (`shorts` table) is not versioned and changes nothing; its status goes through
  `set_short_status` (`generating` → `pending_approval` = ready, or `failed`); it can be
  listed, served (`GET /shorts/{id}/file`, `?download=true`), and deleted (`409` while it is
  being made). Storage: `projects/{project_id}/shorts/{short_id}.mp4`.

### Publish kit

`services/publish_service.py`, one `publish_kits` row per project (migration 0029):
- `POST /projects/{id}/publish-kit/generate` queues `write_publish_kit` (text engine, a small
  paid call; reserved like other paid work): the text model (`publish_kit.md`) writes a title
  (≤ 70 characters), a description (no timestamps), 8–15 tags, and 3–6 chapters as first
  scenes, from what each scene says, in the project language. Chapter times come from the
  current render's `scene_timeline` (`chapters_from`, pure): the first moved to 0:00, one under
  10 s merged into the one before (the last too), fewer than 3 left means none (YouTube's
  rules). `PATCH /projects/{id}/publish-kit` edits title, description, tags, chapters;
  `GET` returns it (empty strings until written).
- `POST /projects/{id}/thumbnail/generate` queues `generate_thumbnail` (image engine): the
  image model gets the first scene's approved image as reference and a prompt that, unlike
  scene images, asks for the title as large readable text (`thumbnail_prompt`); each
  thumbnail is a new file (`projects/{project_id}/thumbnails/{job_id}.{ext}`), served by
  `GET /projects/{id}/thumbnail/file`. One job of each kind per project at a time (`409`).
- The Render page shows the kit under the finished video: edit, save, copy the title, the
  description with "m:ss Title" chapter lines, and the tags; draw or redraw the thumbnail.

### Dubbing

`POST /projects/{id}/dub` (`language`, optional `title`; `services/dubbing_service.py`)
makes a copy of a narration project in another language: every setting but the language,
at the Script stage, filled by a `dub_project` job on the copy (text engine, migration 0030):
the text model translates every scene's narration one for one (`translate_texts`,
`translate.md`, the count validated), and the source's current images and approved clips (with
their ambience) are shared with the copy as version 1 waiting for review (hard links, since
published files are never overwritten; a copy across file systems). The audio is made again;
a clip the new audio no longer fits goes back to draft when that audio is approved. `422` for
an episode (its language belongs to the series) or the same language, `409` unless every
scene's image is approved. While the job runs, the copy's scenes cannot change (like a script
job). The Render page of a narration project offers it under the finished video.

### Export (M18)

- **Series ZIP**: an `export_series_zip` job (series job) writes
  `series/{series_id}/exports/{job_id}.zip` with the approved current render of every `completed`
  episode, in creation order, named `{NN} - {title}.mp4` (`NN`: the episode's number among all
  the series' episodes by creation; the title made safe by `safe_file_stem`), and its
  subtitles next to it as `{NN} - {title}.srt` (the render's `subtitle_path`; an older render
  without one gets its SRT rebuilt from its scenes' current subtitles), stored
  without compression (MP4 is already compressed; `ZIP_STORED`), written to a temp file and
  renamed. `409` when no episode is completed. A new export deletes the older ZIPs of the series;
  the sweep deletes ZIPs older than `EXPORT_MAX_AGE_HOURS` (24).
- **Compilations**: chosen `completed` episodes in the user's order, optionally with a title card
  before each (`title_card_seconds`, silent audio). The card text is in the series language:
  "{Episode word} {n}: {title}" ("Epizod 3: Quzu və canavar"), the word from a small table by
  primary subtag (`en` Episode, `az` Epizod, `ru` Эпизод, `tr` Bölüm; otherwise English), `n` the
  episode's number in the series (its place among all the series' episodes by creation, the
  same number as in the ZIP), not its position in the compilation. Background: the series' first style image, scaled to cover the
  render size and blurred (`boxblur`), darkened for contrast; a plain dark colour when the series
  has no style image. Drawn with ffmpeg only (`drawtext`, a font that has the language's
  letters); no paid generation. A build without `drawtext` gives the background only and logs a
  warning. A `render_compilation` job re-encodes every part to one format (render size of
  the series, 30 fps, 48 kHz stereo) and joins them with the concat filter; output settings and
  progress reporting as the render. The render is a versioned `compilation_render_assets` row,
  approved like a render; `render_snapshot` records the episode renders used. Rendering is `409`
  while an included episode is not `completed`. Episodes keep their own subtitles (burned in or
  not, as rendered). The compilation's final mix is normalized like an episode render (two-pass
  `loudnorm` to the same targets: pass 1 `build_compilation_loudness_arguments`, pass 2 the
  audio filter of `build_compilation_arguments`), so older, un-normalized episodes join at the
  same level too. A long title is wrapped (`title_card_lines`, about 28 characters per line);
  each line reaches `drawtext` through a file of its own (`textfile=`, `expansion=none`, so
  titles need no escaping) and has its own `drawtext`, centred with `x=(w-text_w)/2`, the block
  of lines centred vertically (`y_align=font`, a fixed line height).
- Only completed episodes can be added to a compilation (`409`); an episode already in it that
  is reopened stays, and its render must be completed again (or the episode removed) before the
  next render. Reopening or deleting an included episode, and every change to a compilation, is
  `409` while its render is `generating`; deleting an episode is `409` while a ZIP export or a
  compilation render of its series is queued or running (they read its render). Compilation
  changes take the series lock (series → episode order, §`project_loading`).

### Polish (M36)

`plans/milestones/M36/M36-polish.md`, decisions `plans/milestones/M36/M36-decisions.md`, report `plans/milestones/M36/M36-report.md`.
- **Clips started early** (`services/auto_clips.py`, opt-in `auto_start_clips`): a scene
  whose image and speech are approved gets its clip queued in the same transaction (first
  its motion prompt, with `start_clip: true`, when empty), never twice per image and speech;
  reserved like any clip, skipped past the series budget; a narration project spends at
  most the total the user saw when switching it on (`auto_clips_remaining_usd`). Jobs carry
  `is_automatic: true`.
- **Queue order and ETA** (`services/clip_eta.py`): clip jobs of one request start in scene
  order (`run_after` + the scene's index in ms; the claim orders by `created_at, run_after`);
  each poll stores RunPod's `provider_status` and `execution_ms`, and the ETA simulates the
  per-engine slots.
- **Estimates by length:** `RUNPOD_ESTIMATE_GPU_SECONDS_BY_LENGTH` (`{"base",
  "per_second"}` by engine, fitted on the ledger) wins over the flat factor: GPU s per
  output s = base + per_second × the segment's seconds.
- **Cancel** (`services/job_cancel.py`): a queued job fails at once with "Cancelled"; a
  clip or sound waiting on RunPod is marked `cancel_requested` and made due, its handler
  fails it for good (`check_not_cancelled`), and the runner cancels its operation through
  `/cancel` with the GPU time recorded. The row is locked `NOWAIT` (`409` when locked).
- **Pronunciation list** (`media/pronunciation.py`): whole-word, case-insensitive
  replacements applied only to the text sent to TTS (both providers, the same code path);
  subtitles and word timings keep the original words (`with_original_text`); the speech
  check undoes the respellings and ignores apostrophes, case, and words split or joined.
- **Thumbnails** (`media/thumbnails.py`): image and design jobs write `v{n}.thumb.jpg`
  (320 px, ffmpeg before the lock, best effort); `scripts/make_thumbnails.py` fills older
  ones.
- **"Use this version again"** (`services/version_reuse.py`): the image's prompt, design
  views, and reference images; an end frame's image and end state; a clip's image, motion
  prompt, end frame, speech, boxes, and length; speech's text, voice, style, and respelled
  text (recorded in the job payload from M36) must be unchanged.
- **Images:** every image prompt of a scene with characters ends with "Only the listed
  characters appear; nobody else is in the frame."; the writers avoid over-the-shoulder,
  two-shot, and crowd framing with one character and put every named prop in the image
  prompt; the image check gets the scene's words, flags extra people as a `major`
  `character_count`, and reports `missing_prop` (always `minor`). In quality mode the one
  automatic fix also redraws project-style cast members whose image came out in another
  style ("Redraw {name} in this style: …"), offered on the card as "Draw {name} in this
  video's style" otherwise.
- **Invalidations** are logged at INFO (item, reason, project); the scene character and
  subject chips ask before sending an approved or waiting image to draft.

### No strangers in the frame (M37)

`plans/milestones/M37/M37-no-intruders.md`, decisions `plans/milestones/M37/M37-decisions.md`, report `plans/milestones/M37/M37-report.md`.
- **NAG and seeds.** At cfg 1 the negative prompt does nothing, so the worker applies
  Normalized Attention Guidance when a job sends `use_nag` (`nag_prompt`, `nag_scale`,
  `nag_tau`, `nag_alpha`; Wan: KJNodes 1.5.0 `WanVideoNAG` on every model a sampler uses;
  talking head: the wrapper's `WanVideoApplyNAG`). Without `use_nag` every workflow is
  byte-identical to before (pinned by tests), so an older backend keeps working; a missing
  node makes the clip without NAG (`"nag": false` in the output). An optional `seed`
  replaces the random one. The backend sends NAG for each engine whose setting is on
  (`RUNPOD_WAN_NAG`, `RUNPOD_TALKING_HEAD_NAG`, default true; texts `WAN_NAG_PROMPT`,
  `TALKING_HEAD_NAG_PROMPT` in code), a new seed per clip version (segment k: seed + k;
  "Continue" keeps it), and records both in `video_clip_assets.generation`. Estimates,
  reservations, and timeouts count NAG as ×1.10 GPU time (`NAG_GPU_FACTOR`) until measured
  (`docs/runpod.md` §10). `try_video.py --nag on|off --seed N`.
- **Images.** A scene showing at most one character (or none) ends its image prompt with
  "No one else anywhere in the picture; any doors are closed." (stripped before "Use this
  version again" compares); the writers frame one-character scenes without open floor,
  doorways, or deep rooms at an edge; the image check reports `open_edge` (minor), which
  quality mode's one automatic fix also reframes.
- **Clip check.** Frames every 0.5 s from 0 to the cut point (`min(clip, needed_ms)`, at
  most 17), issues after the cut dropped; the model counts people (and loose hands or arms)
  per frame (`people_counts`), and the first frame above frame 0's count is an `intruder`
  (always major) unless the motion asked for an entrance; the review keeps `cut_ms`,
  `intruder_seconds`, `clean_ms`, `can_use_clean_part` (`needed_ms ≤ clean_ms ×
  VIDEO_MAX_SLOWDOWN`).
- **Repair** (`services/clip_repair.py`). "Use the clean part" is a free `trim_clip` job (a
  new clip version of the first `clean_ms`, its ambience cut too). In quality mode alone an
  intruder whose clean part is too short queues **one** new clip version with a new seed
  (`repair_of`; the checked version records `auto_repair_job_id`; reserved, skipped and
  recorded past the budget; the repair's own check never repairs, it records `fallback:
  "camera"`). The card otherwise offers the clean part, camera move, regenerate with a new
  seed, and "End on a clean frame", each with its price.
- **Speech pace** (`media/speech_pace.py`): Gemini gets a fixed sentence in its style
  (part of the style snapshot); ElevenLabs v3 has no speed, so its MP3 is stretched with
  `atempo` (0.9 / 1.1, pitch kept) and its word timings scaled.
- **Speech check names:** a word that differs where a cast or recurring subject name is
  expected (prefix match) is listed in `misheard_names` and not counted; the pronunciation
  editor of a Gemini project or series notes that a hard K or G may come out soft.
- **Likeness:** a main design from photos adds the `likeness` line (realistic 3D by default).
- **Network:** a transient R2 upload failure before `/run` deletes the `starting` row and
  waits 30, 60, 120 s (`payload.upload_retries`) before failing (`/run` still at most once);
  the script prompts use `GEMINI_SCRIPT_TIMEOUT_SECONDS`; a Gemini network failure reads
  "Network problem: could not reach Gemini (…)" (`is_network` in details); Home folds two or
  more network failures within a minute into one banner.

## 9. Background jobs

- Jobs are rows in the `jobs` table (DB-backed queue) so they survive a server restart.
- `workers/runner.py` starts with the FastAPI lifespan, polls for `queued` jobs whose `run_after` has
  passed (every `JOB_POLL_INTERVAL_SECONDS`), and runs handlers with bounded concurrency
  (`JOB_CONCURRENCY`; image jobs also share `IMAGE_CONCURRENCY`). Each job gets its own DB session.
- Job types: `generate_script`, `generate_image`, `generate_audio`, `render_video`, and for series
  and episodes `generate_character_design`, `generate_line_audio` (their `target_id` is the asset
  version, like the others), `preview_voice` and `design_voice` (`target_id` is the character; they
  produce no versioned asset, and do nothing if the character is gone). Character jobs have
  `series_id` set instead of `project_id` and lock the series row instead of a project.
- M16: `draft_character` (series job, no target; its output is `jobs.result`) and
  `suggest_voices` (`target_id` = the character; writes `voice_suggestions`).
  M17: `generate_motion_prompts` (project job, no target; writes `scenes.motion_prompt` only where
  it is still empty or `include_existing` was asked, skipping scenes edited meanwhile) and
  `generate_clip` (`target_id` = the clip version). M18: `export_series_zip` (series job) and
  `render_compilation` (series job, `target_id` = the compilation render version). M19:
  `restore_ambience` (project job, `target_id` = the clip version; free). M20: `import_music`
  (series job, `target_id` = the track; free) and `generate_music` (series job, `target_id` =
  the track; paid, reserved like a clip). A failed music job fails its track with the reason.
- M31: `generate_ambience` (project job, `target_id` = the clip version, not in
  `TARGET_MODELS`: a failed sound never fails the clip; payload `provider`, `prompt`,
  `is_automatic`, `platform_engine` for RunPod): a clip's sound, started at most once
  (`ambience_operations`), waiting in the queue while it runs (`JobWait`), reserved like a
  clip.
- M29: `describe_character_photos` (series job, `target_id` = the character; paid text call
  with the photos, reserved like other text work; its `CharacterDraft` is `jobs.result`) and
  `import_character_photo` (series job, `target_id` = the main version; free, ffmpeg only;
  payload `character_id`, `photo_id`; a photo gone or a version no longer generating fails it
  for good, `JobFailed`).
- `sample_voice` (account job: no project, no series, no target; payload `voice`,
  `language`, `engine`, `text`): speaks a prebuilt voice's sample into the owner's folder
  unless it is already there; its `result` is the `sample_url`. Its cost is recorded without a
  series or project.
- `review_scene_image` (M32; project job, `target_id` = the image version, not in
  `TARGET_MODELS`: a failed check never touches the image; payload `scene_id`,
  `character_ids`, `previous`): the image check (§8 "Stage 2"); its `result` has
  `issue_count` and whether the boxes were saved. M33: with quality mode on it may queue the
  one automatic fix or, with two candidates, choose the current version (§8 "Stage 2").
- `review_audio` (M33; project job, `target_id` = the audio or line audio version, not in
  `TARGET_MODELS`: a failed check never touches the audio): the transcript check (§8
  "Stage 3"); with quality mode on it may queue the one redo or choose between the takes.
- `review_clip` (M33; project job, `target_id` = the clip version, not in `TARGET_MODELS`):
  the six-frame clip check (§8 "Stage 4"); it never queues a clip.
- `describe_character_design` (M34b; series job, `target_id` = the character, payload
  `character_id`, `design_id`): a missing look from the approved main design (§5); its
  `result` is the `visual_description` written (null when nothing was). `claim_job` and
  `JobRunner.run_job` let `scripts/fill_character_descriptions.py` run only its own jobs.
- `detect_character_regions` (M26; project job, `target_id` = the image version): the text
  provider finds the shown characters' boxes on the image (§8 "Several characters"); skipped
  when the image is no longer current, its boxes changed since it was queued, or the scene's
  lip-sync clip is generating.
- `rewrite_scene` (project job, `target_id` = the scene, payload `instruction`): the text
  provider rewrites the scene (narration, or each episode line's text with the same speakers,
  plus the image prompt) from it and its neighbours (`scene_rewrite.md`, validated: a
  narration rewrite has narration; an episode rewrite has exactly one text per line); the
  suggestion is the job's `result`, nothing is changed. `409` for a scene without text, while
  a script job runs, and while the scene already has a rewrite queued or running.
- **Long-running operations (M17).** A `generate_clip` job that is waiting on a provider
  operation returns `waiting`: the runner puts it back to `queued` with
  `run_after = now + VIDEO_POLL_INTERVAL_SECONDS`, increments `wait_count`, and does not count an
  attempt (`running → queued`, the existing transition). The paid operation itself is recorded in
  `video_operations` before and after `start` (§8 "Stage 4"), so a restart resumes polling it and
  never starts a second generation for the same clip version and segment. A crash-recovered
  `generate_clip` job follows the normal crash rule; when `JOB_MAX_ATTEMPTS` is used up the clip
  fails even though an operation may still finish (logged at `WARNING` with the operation name).
  M25: a RunPod operation of such a job is cancelled first and its GPU time recorded
  (`cancel_abandoned_operations`), so it stops being billed.
- Voice deletion is not a job: the runner sweeps released `designed_voices` every
  `VOICE_DELETION_INTERVAL_SECONDS` (§8 "Voice Design"), each with the key that made it, then
  destroys retiring keys with no voices left and removes deleted accounts whose voices and keys
  are gone (M22). A voice whose row is gone from a deleted series is still deleted, because
  the row outlives the series (`SET NULL`).
- **The owner's key (M22).** Before a provider job runs, the runner builds its providers with
  the job owner's key (`bind_owner_key`); a job without a key fails for good (`JobFailed`).
- Handlers never hold a row lock during a provider or ffmpeg call: they read, end the transaction, do
  the slow call, then reload the project with `SELECT ... FOR UPDATE` and save. The runner commits
  the saved result and the job's `succeeded` status in one transaction.
- On shutdown the runner stops claiming, gives running jobs a few seconds, then cancels them; they
  stay `running` and are recovered on the next start.
- Workers claim jobs with `SELECT ... FOR UPDATE SKIP LOCKED` inside a transaction, then mark them
  `running`, so two workers never pick up the same job.
- On startup, any job left in `running` is reset to `queued` (crash recovery), or `failed` (with its
  target asset) if it already used `JOB_MAX_ATTEMPTS`.
- Retries happen in **one place per failure type**, never both:
  - External-service errors are retried **inside the provider** (`call_with_retry`, up to
    `PROVIDER_MAX_ATTEMPTS`, exponential backoff, transient errors only — see §8).
  - A `JobFailed` (M19) is a failure no rerun can fix (e.g. a clip's segments have no sound):
    the runner fails the job at once, like a `ProviderError`.
  - The job runner **never retries a `ProviderError`** (transient, permanent, or validation). When a
    handler raises one, the provider has already used its retries: the job and its target asset go
    straight to `failed` with `error_message` set. The user can regenerate.
  - `JOB_MAX_ATTEMPTS` (default 3) applies only to crashes (a job found `running` on startup) and
    unexpected errors (any exception that is not a `ProviderError`), with exponential backoff
    (2 s, 4 s, 8 s, ... capped at 60 s, via `run_after`). The target asset stays `generating`
    between attempts and becomes `failed` with the job.
- A handler updates both the job and the target asset status through `state_machine.py`.
- Handlers are idempotent: running the same job twice must not create two current versions. A handler
  whose target asset is no longer `generating` does nothing. A rerun after a crash deletes a file
  left at **exactly** the expected path of that asset version (only when its row has no `file_path`,
  and only inside `STORAGE_ROOT`) before writing.
- Render progress: ffmpeg runs with `-progress pipe:1`; `run_ffmpeg_with_progress` reads stdout
  and stderr concurrently (reading only one can block ffmpeg on a full pipe) and keeps only the
  tail of stderr. Work is counted in frames (clips, plus the final join when it re-encodes);
  running percent stays below 100. The handler writes `jobs.progress_percent` through
  `ProgressThrottle` (at most once per second, only when it grows) in short transactions of its
  own, never holding a lock; the job ends at 100 when the render is saved.
- Frontend polls `GET /jobs/{job_id}` (or the project's active jobs) every 2 s while anything is
  `queued`/`running`, and stops when nothing is active.

---

## 10. Configuration

Each repository has its own `.env` at its root (gitignored) and a `.env.example` next to it.

`be/.env.example`:
```dotenv
# development | production (production refuses to start with DEV_LOGIN_ENABLED, ALLOW_ALL_EMAILS, without SESSION_SECRET, or without https)
APP_ENV=development
# Google sign-in (OAuth client of type "Web application"; redirect URI: PUBLIC_BASE_URL + /api/v1/auth/google/callback)
GOOGLE_OAUTH_CLIENT_ID=
GOOGLE_OAUTH_CLIENT_SECRET=
# Where the browser reaches the app (the API is served under /api on the same origin); production: https://example.com
PUBLIC_BASE_URL=http://localhost:3000
# Signs the short-lived OAuth state cookie (random, at least 32 characters; required in production)
SESSION_SECRET=
# Who may sign in (comma-separated emails) besides M38's access grants; empty means nobody but
# INITIAL_ADMIN_EMAIL and the grants, never everyone
ALLOWED_EMAILS=
# Development only: let every verified Google account sign in (production refuses to start with it)
ALLOW_ALL_EMAILS=false
# Who owns the data made before accounts (the first sign-in with it claims it);
# required by the ownership migration when the database already has data
INITIAL_ADMIN_EMAIL=
# Development only: sign in by email without Google
DEV_LOGIN_ENABLED=false
# Sessions: longest life and longest time without use (days)
SESSION_MAX_AGE_DAYS=30
SESSION_IDLE_DAYS=7
# Development only: the server's key, used for users without their own (production refuses to start with it)
GEMINI_API_KEY=
# Envelope encryption of users' Gemini keys: id:base64-of-32-random-bytes pairs, comma-separated, and the id new keys use.
# Required in production (from the host's secret manager); a new key: python -c "import base64,os;print(base64.b64encode(os.urandom(32)).decode())"
ENCRYPTION_MASTER_KEYS=
ENCRYPTION_ACTIVE_KEY_ID=
# Seconds the free check of a user's key may take (the user waits for it)
GEMINI_KEY_VALIDATION_TIMEOUT_SECONDS=10
GEMINI_TEXT_MODEL=gemini-3.8-flash
GEMINI_IMAGE_MODEL=gemini-3.1-flash-image
# Gemini TTS model; gemini-3.8-flash-lite-tts is the cheaper option
GEMINI_TTS_MODEL=gemini-3.8-flash-tts
# Voice Design (series characters); needs GEMINI_API_KEY and billing
GEMINI_VOICE_DESIGN_TIMEOUT_SECONDS=60
# Thinking level for text calls: low | medium | high
GEMINI_TEXT_THINKING_LEVEL=low
# M33: thinking level of the story outline, the script, and its review pass: low | medium | high
GEMINI_SCRIPT_THINKING_LEVEL=high
# Gemini image size: 512 | 1K | 2K | 4K
GEMINI_IMAGE_SIZE=1K
GEMINI_TEXT_TIMEOUT_SECONDS=60
GEMINI_IMAGE_TIMEOUT_SECONDS=120
GEMINI_TTS_TIMEOUT_SECONDS=90
# M37: the outline, the script, its review, and own words' image prompts (long thinking)
GEMINI_SCRIPT_TIMEOUT_SECONDS=180
# Text provider: placeholder (free, offline templates) | gemini (needs billing)
TEXT_PROVIDER=placeholder
# Image provider: placeholder (free, local ffmpeg) | gemini (needs billing)
IMAGE_PROVIDER=placeholder
# TTS engine for Gemini voices: placeholder (free, silent audio) | gemini (needs GEMINI_API_KEY and billing)
TTS_PROVIDER=placeholder
# ElevenLabs voices (M28), paid by the platform: off (not offered) | placeholder (free, silent audio, test voices) | elevenlabs
ELEVENLABS_ENGINE=off
# The platform's ElevenLabs key (from the host's secret manager)
ELEVENLABS_API_KEY=
ELEVENLABS_TTS_MODEL=eleven_v3
ELEVENLABS_TIMEOUT_SECONDS=90
# USD per 1,000 characters sent (v3 API price, 2026-11-18; set it from your plan)
ELEVENLABS_PRICE_USD_PER_1K_CHARS=0.08
# M31b: ElevenLabs Sound Effects (AMBIENCE_PROVIDER=elevenlabs_sfx): model, and USD per second requested
# ($0.12 a minute on the API pricing page, 2026-11-18; set it from your plan)
ELEVENLABS_SFX_MODEL=eleven_text_to_sound_v3
ELEVENLABS_SFX_PRICE_USD_PER_SECOND=0.002
# Placeholder TTS: speaking rate and shortest clip
PLACEHOLDER_TTS_CHARS_PER_SECOND=14
PLACEHOLDER_TTS_MIN_MS=1000
# Narrator voice of the CLI pipeline when --voice is not given
GEMINI_DEFAULT_NARRATOR_VOICE=Kore
# Voice suggestions: suggested voices per request, sample line length
VOICE_SUGGESTION_COUNT=3
VOICE_SAMPLE_MAX_CHARS=160
# AI clip engine: placeholder (free, local ffmpeg, plans like Wan) | runpod_wan (Wan 2.2 on the
# platform's RunPod endpoint, see the RUNPOD_* settings below). Veo was removed (M27): gemini is refused.
VIDEO_PROVIDER=placeholder
# Default for new series and narration projects: 720p | 1080p (the size of the final video)
DEFAULT_VIDEO_RESOLUTION=720p
# Gemini prices for estimates and the cost ledger default to the table in app/config.py (verified 2026-09-30).
# Override only when Google's prices change, as JSON on one line:
# GEMINI_PRICES: model -> {"input", "output", "output_image", "output_audio"} USD per 1M tokens
# Seconds between polls of a running video operation, and the longest it may run
VIDEO_POLL_INTERVAL_SECONDS=10
VIDEO_OPERATION_TIMEOUT_SECONDS=900
# Video operations starting or running at once, whatever the engine
VIDEO_CONCURRENCY=5
# M35a: and per RunPod engine; set each to its endpoint's Max workers (RunPod console), so no clip waits in
# RunPod's queue while VIDEO_OPERATION_TIMEOUT_SECONDS runs
RUNPOD_MAX_PARALLEL_WAN=5
RUNPOD_MAX_PARALLEL_TALKING_HEAD=5
# Longest slow-down of an older or uploaded clip to fit its scene, and segments per scene
VIDEO_MAX_SLOWDOWN=1.15
VIDEO_MAX_SEGMENTS_PER_SCENE=3
# RunPod platform video engines (M25), paid by the platform, never by users: the API key (from the host's secret manager)
RUNPOD_API_KEY=
# Serverless endpoint IDs: Wan 2.2 image-to-video, and InfiniteTalk lip-sync (see docs/runpod.md)
RUNPOD_ENDPOINT_WAN_I2V=
RUNPOD_ENDPOINT_TALKING_HEAD=
# What the endpoints run (labels recorded on clips and in the cost ledger)
RUNPOD_MODEL_WAN_I2V=wan2.2-i2v-a14b-lightning
RUNPOD_MODEL_TALKING_HEAD=infinitetalk-single-480p
# Seconds one RunPod HTTP call may take
RUNPOD_TIMEOUT_SECONDS=30
# USD per GPU second (RTX 4090 serverless: $1.34/h, verified 2026-11-16)
RUNPOD_GPU_PRICE_USD_PER_SECOND=0.00037
# GPU seconds per second of generated clip, per engine (estimates only; calibrate by hand), as JSON on one line
# (an engine left out keeps its default)
RUNPOD_ESTIMATE_GPU_SECONDS_PER_OUTPUT_SECOND={"runpod_wan": 10, "runpod_talking_head": 15, "runpod_foley": 4}
# M36: GPU seconds per second of clip by segment length, per engine: base + per_second x the segment's seconds
# (fitted on the ledger). An engine named here wins over the flat factor above; {} uses the flat factors only.
RUNPOD_ESTIMATE_GPU_SECONDS_BY_LENGTH={"runpod_wan": {"base": 38, "per_second": 2.5}, "runpod_talking_head": {"base": 22, "per_second": 8}}
# M30: the worker's speed settings per engine, as JSON on one line; empty = the settings before M30.
# Keys (docs/runpod.md section 8): runpod_talking_head: model_format (gguf_q8 | fp8_scaled; fp8_scaled_fast is refused),
# attention (sdpa | sageattn), block_swap (0-40), steps (4 | 6), torch_compile; runpod_wan (M35a, livelier motion, section 8.4):
# high_noise_lora_strength (0.25-1.0), base_steps (0 | 2); torch_compile is refused
RUNPOD_TUNING={}
# M31: the worker's finishing per engine, as JSON on one line; empty = clips as generated.
# Keys (docs/runpod.md section 9): runpod_wan: interpolate; runpod_talking_head: interpolate, upscale (clips up to 12 s)
RUNPOD_FINISH={}
# M37: Normalized Attention Guidance (negative guidance at cfg 1: no strangers or stray hands walking in), per engine
RUNPOD_WAN_NAG=true
RUNPOD_TALKING_HEAD_NAG=true
# M31: a clip's generated sound: off (none) | placeholder (free, quiet noise) | elevenlabs_sfx (M31b: ElevenLabs
# Sound Effects, paid with ELEVENLABS_API_KEY; usable commercially inside a video) | runpod_foley (MMAudio on RunPod;
# NON-COMMERCIAL: its weights are licensed for non-commercial use only, see docs/runpod.md section 9)
AMBIENCE_PROVIDER=off
# The foley endpoint (WORKER_ENGINE=foley) and what it runs (a label in the cost ledger)
RUNPOD_ENDPOINT_FOLEY=
RUNPOD_MODEL_FOLEY=mmaudio-large-44k-v2
# Object storage (Cloudflare R2, S3 API) for RunPod inputs and outputs: https://<ACCOUNT_ID>.r2.cloudflarestorage.com
OBJECT_STORAGE_ENDPOINT=
OBJECT_STORAGE_BUCKET=
OBJECT_STORAGE_ACCESS_KEY_ID=
OBJECT_STORAGE_SECRET_ACCESS_KEY=
# Seconds a presigned URL stays valid (R2: 1 s to 7 days)
OBJECT_STORAGE_PRESIGN_TTL_SECONDS=3600
# Who may use the platform engines until paid registration exists (comma-separated roles: admin, user)
PLATFORM_ENGINES_ALLOWED_ROLES=admin
# A clip's own sound under the voices (M19): level (dB), extra ducking while anyone speaks (dB), ramp (ms)
AMBIENT_LEVEL_DB=-18
AMBIENT_DUCK_DB=-10
AMBIENT_DUCK_RAMP_MS=150
# Every generated or uploaded clip sound is stored at this loudness (two-pass loudnorm), so AMBIENT_LEVEL_DB means
# the same for every source: integrated LUFS, true peak dBTP, loudness range LU. Silence is kept as it is.
AMBIENCE_REFERENCE_LUFS=-20
AMBIENCE_REFERENCE_TRUE_PEAK_DBTP=-2
AMBIENCE_REFERENCE_RANGE_LU=20
# Music (M20): generator (placeholder | gemini), Lyria model (lyria-3-clip-preview: 30 s clips; lyria-3.5: songs), timeout
MUSIC_PROVIDER=placeholder
GEMINI_MUSIC_MODEL=lyria-3-clip-preview
GEMINI_MUSIC_TIMEOUT_SECONDS=120
# Music uploads: size limit (bytes) and longest track (seconds); intro / outro at most this long
MUSIC_MAX_BYTES=26214400
MUSIC_MAX_DURATION_SECONDS=600
MUSIC_INTRO_MAX_SECONDS=15
# Music bed: level (dB), extra ducking while anyone speaks (dB), ramp (ms), fade in / out (ms), loop crossfade (ms)
MUSIC_BED_LEVEL_DB=-20
MUSIC_DUCK_DB=-10
MUSIC_DUCK_RAMP_MS=300
MUSIC_FADE_MS=1500
MUSIC_LOOP_CROSSFADE_MS=2000
# Series ZIP exports are deleted after this many hours
EXPORT_MAX_AGE_HOURS=24
# Loudness of every episode render and compilation: integrated LUFS, true peak dBTP, loudness range LU
LOUDNESS_TARGET_LUFS=-16
LOUDNESS_TRUE_PEAK_DBTP=-1.5
LOUDNESS_RANGE_LU=11
# Attempts per provider call; transient errors only
PROVIDER_MAX_ATTEMPTS=3
DATABASE_URL=postgresql+asyncpg://app:app@localhost:5432/ai_video_studio
TEST_DATABASE_URL=postgresql+asyncpg://app:app@localhost:5432/ai_video_studio_test
STORAGE_ROOT=./storage
IMAGE_CONCURRENCY=3
# Episodes: character design images sent per scene image (Nano Banana 2 accepts up to 4 images of characters)
IMAGE_MAX_CHARACTER_REFERENCES=4
# M32: check every generated scene image (issues + the characters' boxes) with one small paid text call
IMAGE_REVIEW_ENABLED=true
# M33: check every generated speech file: pitch against the project's other approved speech (free) and a transcript
# against its text (a small paid text call)
AUDIO_REVIEW_ENABLED=true
# M33: a speech file whose median pitch is further than this percentage from the other approved speech is flagged
VOICE_PITCH_THRESHOLD_PERCENT=20
# M33: check every generated clip from six of its frames with one small paid text call (never regenerates a clip)
CLIP_REVIEW_ENABLED=true
# M32: a second text call that checks and corrects every new script (on since M33; one more text call per script)
SCRIPT_REVIEW_PASS=true
# Series: style reference images per series, and the size limit of one upload (also of a character photo)
SERIES_MAX_STYLE_IMAGES=3
STYLE_IMAGE_MAX_BYTES=10485760
# Characters in each user's character library (M29); a series keeps 12
LIBRARY_MAX_CHARACTERS=30
# Released Voice Design voices: seconds between deletion sweeps, attempts per voice
VOICE_DELETION_INTERVAL_SECONDS=60
VOICE_DELETION_MAX_ATTEMPTS=5
# Unused Voice Design candidates are released after this many days
VOICE_CANDIDATE_MAX_AGE_DAYS=7
# Google's limit of stored voices per project (Voice Design)
VOICE_DESIGN_MAX_STORED_VOICES=200
# Cartoon: silence between dialogue lines of the same speaker
DIALOGUE_LINE_GAP_MS=350
# Cartoon: silence between dialogue lines when the speaker changes
DIALOGUE_SPEAKER_CHANGE_GAP_MS=550
# Job retries: crashes and unexpected errors only, never ProviderError
JOB_MAX_ATTEMPTS=3
# Jobs the background runner executes at once
JOB_CONCURRENCY=4
# Seconds between checks for queued jobs
JOB_POLL_INTERVAL_SECONDS=1
CORS_ORIGINS=http://localhost:3000
LOG_LEVEL=INFO
# M38: requests for access one client address may send per hour
WAITLIST_MAX_PER_HOUR=5
# M47: new accounts one client network may make per hour (signing in again never counts)
SIGNUP_MAX_PER_HOUR=10
# M38: the admin panel's origin (https in production). M40: admins sign in there with an email and a password
# (no Google redirect URI); production: https://admin.example.com
ADMIN_PUBLIC_BASE_URL=http://localhost:3001
ADMIN_SESSION_MAX_AGE_HOURS=12
ADMIN_SESSION_IDLE_MINUTES=60
# M40: admins must turn on an authenticator code (TOTP) before using the panel: true | false.
# Empty means true in production and false in development; production refuses false.
# A first password: uv run python -m scripts.set_admin_password --email ...
ADMIN_REQUIRE_TOTP=
# M38 (M23): per-user defaults (an admin may override each user): jobs running, video operations, storage bytes
USER_JOB_CONCURRENCY=2
USER_VIDEO_CONCURRENCY=2
USER_STORAGE_QUOTA_BYTES=10737418240
# M42: the platform's Gemini key pays every call (GEMINI_API_KEY above; required in production)
# Who takes the money: fake (development and tests; production refuses it) | paddle
BILLING_PROVIDER=fake
# What one credit costs the platform (USD); a job's price in credits is ceil(cost / this)
CREDIT_COST_USD=0.004
# Credits a minute of finished video takes about (the "≈ N min" hint only)
CREDITS_PER_VIDEO_MINUTE=500
# The flat credits a Voice Design job adds (its price is unknown)
VOICE_DESIGN_CREDITS=25
# Days a past-due subscription keeps its plan
BILLING_GRACE_DAYS=7
# Signs the fake provider's webhooks (development only)
FAKE_BILLING_WEBHOOK_SECRET=fake-billing-webhook-secret
# Paddle Billing: API key, the notification destination's secret, sandbox | production, Paddle.js's client token
PADDLE_API_KEY=
PADDLE_WEBHOOK_SECRET=
PADDLE_ENVIRONMENT=sandbox
PADDLE_CLIENT_TOKEN=
PADDLE_TIMEOUT_SECONDS=20
# Jobs running at once on the platform's shared accounts, across all users (0 = no cap)
GEMINI_GLOBAL_CONCURRENCY=8
ELEVENLABS_GLOBAL_CONCURRENCY=4
RUNPOD_GLOBAL_CONCURRENCY=10
```

`fe/.env.example` (Next.js loads the frontend's `.env` itself):
```dotenv
# The API on the app's own origin; Next.js forwards /api/* to API_PROXY_TARGET
NEXT_PUBLIC_API_BASE_URL=/api/v1
# Where the backend (the `be/` folder) listens
API_PROXY_TARGET=http://localhost:8000
# M38: absolute links (social previews, sitemap, robots.txt), and the admin panel for the admins' link;
# production: https://example.com and https://admin.example.com
NEXT_PUBLIC_SITE_URL=http://localhost:3000
NEXT_PUBLIC_ADMIN_URL=http://localhost:3001
```

`admin-fe/.env.example` (M38): `NEXT_PUBLIC_API_BASE_URL=/api/v1`,
`API_PROXY_TARGET=http://localhost:8000`, `NEXT_PUBLIC_APP_URL=http://localhost:3000` (the
"Open the studio" link; production `https://example.com`).

- In `.env` files every comment goes on its own line, never after a value.
- All settings load through `app/config.py` (`pydantic-settings`). No `os.getenv` elsewhere.
- Secrets never reach the frontend or logs.

---

## 11. Storage layout

```
storage/
├── series/{series_id}/
│   ├── style/{image_id}.{ext}                                   # uploaded style references
│   ├── locations/{location_id}.{ext}                            # location reference images
│   └── characters/{character_id}/
│       ├── {view}/v{version}.{ext}                               # main + turnaround views
│       ├── previews/{job_id}.mp3                                 # voice samples (not versioned)
│       ├── photos/{photo_id}.{ext}                               # M29: its photos, metadata stripped
│       └── suggestions/{suggestion_id}.mp3                       # M16: suggested voice samples
│   ├── exports/{job_id}.zip                                      # M18: series ZIP (temporary)
│   ├── music/{track_id}.{mp3|wav|m4a}                            # M20: music library tracks
│   └── compilations/{compilation_id}/v{version}.mp4              # M18
├── users/{user_id}/voice-samples/{engine}/{language}/{voice}.mp3 # prebuilt voice samples
└── projects/{project_id}/                                        # narration projects and episodes
    ├── images/{scene_id}/v{version}.{ext}   # ext from the image mime type, e.g. jpg
    ├── audio/{scene_id}/v{version}.mp3
    ├── audio/{scene_id}/v{version}.srt
    ├── audio/{scene_id}/v{version}.words.json            # M28: word timings (ElevenLabs)
    ├── audio/{scene_id}/lines/{line_id}/v{version}.mp3   # episode line audio (+ .srt, .words.json)
    ├── clips/{scene_id}/v{version}.mp4                   # M17: joined clip, video only
    ├── clips/{scene_id}/v{version}.ambience.m4a          # M19: its generated sound (AAC)
    ├── clips/{scene_id}/v{version}/segment-{k}.mp4       # M17: downloaded segments (+ last frames)
    ├── clips/{scene_id}/v{version}/driving/              # M25: a lip-sync clip's driving audio (WAV)
    ├── clips/{scene_id}/v{version}/ambience/{job_id}.m4a # M31: a generated sound (one per job)
    ├── music/{track_id}.{mp3|wav|m4a}   # a narration project's own music library
    ├── renders/v{version}.mp4
    └── tmp/                         # cleared after each render
```

- A relative `STORAGE_ROOT` is resolved against the **backend repository root**
  (`be/`, in `app/config.py`), never the current working directory, so the API,
  workers, and `scripts/` all share one `storage/` folder.
- The database stores paths **relative** to `STORAGE_ROOT`.
- All path building goes through `storage/local.py`. Validate that resolved paths stay inside `STORAGE_ROOT`.
- Deleting a project deletes its folder; deleting a scene, line, or character deletes its folder;
  deleting a series deletes its folder and the folders of its episodes.
- Voice Design voices are the one thing kept outside `storage/`: on Google, tracked in
  `designed_voices` (§8). RunPod inputs and outputs (M25) pass through R2 for a few minutes
  only (`runpod/{token}/`, deleted after use, and a 1-day lifecycle rule removes leftovers).

---

## 12. Code quality rules

### Backend
- No `__init__.py` files; implicit namespace packages only.
- Type hints on every function. `mypy --strict` passes.
- Layering: `routes` → `services` → `providers` / `db`. Routes contain no business logic.
  Services never import FastAPI. Providers never touch the database.
- Use `async` I/O. Wrap blocking work (ffmpeg, file I/O on large files) with `asyncio.to_thread` or async subprocess.
- Every external call has an explicit timeout.
- Structured logging (`logging` with JSON formatter); include `project_id`, `scene_id`, `job_id` in context.
- Custom exceptions in `app/errors.py`, mapped to HTTP responses in one exception handler.

### Frontend
- Server state only through TanStack Query; no duplicated state in `useState`.
- Optimistic UI only for approve actions; always reconcile with server response.
- Every async action shows loading, success, and error states. Buttons disable while a request is in flight.
- Each stage page shows a clear summary: "7 of 9 approved" and a disabled "Continue" button until all are approved.
- Accessible: semantic HTML, labelled buttons, keyboard-usable controls, visible focus styles.
- Tailwind only; no inline style objects except for dynamic values.
- **Interface languages** (`src/i18n/`): English (default) and Azerbaijani. No visible text is
  written in a component: every string (labels, `aria-label`, `title`, `alt`, placeholders)
  comes from the catalogue. Client components read it with `useMessages()`, server components
  with `getServerMessages()`; a plain function that builds text takes `messages: Messages` as
  its last argument (never a module-level catalogue: the server renders several languages at
  once). A new text is added to `en.ts` and to every other catalogue; `Messages` makes a
  missing or extra key a type error, and `i18n.test.ts` fails on an untranslated one.
  Azerbaijani texts avoid suffixes on variables ("“{stage}” mərhələsinə keç", "Təsdiqlənib:
  7 / 9"), keep nouns singular after a number, and use `ordinal()` for "3-cü səhnə".
- The chosen language is kept in the `locale` cookie (one year), read on the server so the
  first paint and `<html lang>` are already in it; the switcher sets the cookie, updates the
  provider, and calls `router.refresh()`. Dates and lists use `i18n/format.ts` with the
  interface language; money stays `$1.20`. Texts that come from the API (error details, job
  errors, the Gemini terms) are English until the backend is localized. A new language is a
  code in `locales.ts`, its name there, and its catalogue in `messages/`.
- File inputs use `FilePicker` (`components/ui/file-picker.tsx`: our own button and the
  chosen files), never the browser's native "Choose Files", which follows the browser's
  language (M31b).
- A stage's Continue bar is fixed to the bottom: the page ends with room for it (`pb-28`)
  and `scroll-padding-bottom` keeps focus and scrolled-to items above it (M31b).
- A failure Google answered with HTTP 429 RESOURCE_EXHAUSTED (the user's key used up a
  per-minute, daily, or spend limit) is explained wherever failures show (clips, images,
  audio, line audio, design views, script jobs, error alerts) by `LimitHint` (which also
  explains an overloaded model, "high demand" / 503, as temporary, and M34 an empty
  prepaid balance, HTTP 402, with a link to AI Studio's billing page): nothing was
  made or charged, a per-minute limit clears in minutes, and the daily limit resets at
  midnight Pacific time (`nextQuotaReset` in `lib/quota.ts`), shown in the viewer's time,
  with a link to AI Studio's rate-limit page.
- Brand (M39): the mark and logo come only from `components/brand.tsx` (inline SVG, never
  `<img>` or live text); one gradient, `--brand-gradient`, used only on the mark's lit half,
  the icon tile, and one landing hero accent; `LogoSting` plays once, `LogoLoader` only on
  full-page loading states (inline and button spinners stay `Spinner`); both show their
  final frame under reduced motion.
- **Errors (M41, both apps):** `describeError(error, messages, context)`
  (`lib/describe-error.ts`, pure, tested) turns any failure into a kind (offline,
  unreachable, server, unavailable, not found, session, forbidden, conflict, validation,
  rate limited, too large, and the studio's key, budget, engine, storage, cost, and billing
  codes), a translated title and body, and its actions (retry, home, sign in; the studio also
  account and storage). The server's own sentence is the body only in English; otherwise it
  is offered apart as "Details (English)", never mixed in. `toReadableError` wraps it for
  `ErrorAlert`. `ErrorState` shows it as a page card (`app/error.tsx`, `global-error.tsx`,
  `not-found.tsx`, the stage and shell load errors, the session check) or inside a section's
  card (Home's panels, the admin tables), with the error ID to copy, development details, and
  for offline / unreachable / unavailable an automatic retry after 2, 4, 8, 16, 30 s (or
  `Retry-After`). `ConnectionBanner` appears after 3 s without the server or the network,
  probes `/health` with the same backoff, says "Back online" for 2 s, and refetches every
  failed query at once. Never show "Internal server error".
- Fonts are loaded with the `latin-ext` subset (it holds ə, ğ, ı, ş). A button has a minimum
  height, not a fixed one, so a longer label wraps instead of spilling out.

### Both
- No commented-out code. No `TODO` without a linked reason.
- Keep functions small and single-purpose; prefer pure functions for prompt building and ffmpeg argument building (easy to test).

---

## 13. Testing

- `pytest` + `pytest-asyncio`. Target the rules that matter most:
  - State machine: every allowed and forbidden transition.
  - Invalidation rules from §5.
  - Script JSON validation (good, malformed, too few scenes).
  - FFmpeg argument builders (pure functions — assert on the argument list).
  - M15: the edge-tts migration plan (pure) and the migration on a test database.
  - M17: clip planning and cost (every boundary), the `generate_clip` job against a fake
    `VideoProvider` that records every `start` (M27: Wan-like, exact length, billed by GPU
    time): crash before and after `start`, pending polls, expiry, failure, and "never two
    starts for one segment";
    the render of a clip with a full-scale audio track (the final audio is our voiceover only);
    parallel paid requests against the series limit (real concurrent sessions).
  - M25: RunPod clips against a fake RunPod HTTP API (`tests/fakes/runpod_http.py`): `/run`
    never retried after a timeout or 5xx, a crash inside `/run` never started again, a failed
    upload starting and charging nothing, our timeout and a job failing for good cancelling
    and recording GPU time, an expired job kept at the estimate (MP4 in R2) or failed without
    one, reservation replaced by compute time, the series limit; the SigV4 presigner against
    the AWS example; the platform-engine role gate (choose, queue, run); the lip-sync driving
    audio (only the shown speaker's lines, silence elsewhere); the RunPod key and R2 secret in
    the exposure scan.
  - M27: migration 0033 on a real test database (`test_remove_veo_migration.py`): the engine
    and tier columns gone, old Veo clips with their operations and costs untouched, only
    series that never made a clip switched to closed mouths, and the downgrade filling the
    columns back.
  - M29: metadata stripping (`test_image_metadata.py`: a JPEG's GPS, XMP, IPTC, and comments
    gone with its orientation kept and still decoding upright; PNG text and `eXIf` chunks gone
    with the pixels unchanged; WEBP `EXIF` / `XMP ` gone with flags and size fixed; malformed
    files `422`), the consent rule (`test_character_photos.py`, M52 also
    `test_api_own_media.py`: no `likeness_consent`, `422`, nothing stored), and every library and photo route in the isolation suite (another user's library
    character cannot be copied; photos served only to their owner).
  - M28: ElevenLabs against an HTTP stub (`tests/fakes/elevenlabs_http.py`): retried on 429
    and connect errors, never after a read timeout or a 5xx, the key only in the header, the
    alignment turned into exact words and SRT (and the fallback), voice paging, the price per
    character; the key's redaction (registered and `sk_`-shaped) and the exposure scan with an
    ElevenLabs job whose errors quote the key; the role gate (choose, queue, run, and the
    provider list); the series budget reservation.
  - M40 (`test_admin_auth.py`, `test_passwords_and_totp.py`): scrypt and RFC 6238 vectors,
    the same answer and one scrypt check for every refused password step, lockout, the
    per-address limit, challenges (expired, forged, replayed), no
    code twice, `totp_required` on every admin route, the Security endpoints and their
    audit, the bootstrap script, the removed Google routes, admin passwords in the
    exposure scan; the `last_sign_in` cookie (`test_auth.py`).
  - M38 (`test_admin.py`, `test_waitlist.py`, `test_deletion.py`,
    `test_fairness_and_quota.py`): every admin route 404 without an admin session (an app
    session of an admin included), a non-admin refused at admin sign-in without a session
    row, admin session limits, the audit log, a disabled user's jobs never claimed; cleanup
    never deleting a protected version; bulk delete reporting per-item 409s; fair claiming
    with two users in concurrent sessions on real Postgres; the upload race against the
    quota; reconciliation fixing drift with hard links counted once.
  - M34 (`test_narration_characters.py`, `test_narration_characters_migration.py`): who
    may join a narration cast, removal while shown, scenes showing only cast members, the
    delete `409`s, the references a scene sends, a library look sending narration images in
    progress to draft (completed ones untouched, `409` while generating, a rename changing
    nothing); migration 0044 down and up on a real database; the isolation suite (usage,
    another user's library character in a cast, a new project, or a scene); 402 mapping.
  - M33 (`test_quality_images.py`, `test_quality_audio.py`, `test_quality_clips.py`,
    `test_worker_workflows.py`): automatic image fixes and speech redos reserved within the
    series budget, at most once per asset version (a rerun of a check never queues a second
    one), never with quality mode off; two candidates reserved as two; clip checks reserved,
    skipped past the budget, never starting a clip; without a last frame the Wan workflow
    byte-identical to the pinned one; the outline and regeneration routes in the isolation
    suite.
  - M32 (`test_speech_rate_and_image_review.py`): the measured pace reads only the owner's
    audio; the image check reserved within the series budget (and saving its issues and
    boxes), never queued past it.
  - M31: generated sounds against the fake RunPod API (`test_clip_sound.py`): one `/run` per
    job, a crash inside `/run` never started again, our timeout and a job failing for good
    cancelling and recording GPU time (kind `ambience`), the price the user saw, the series
    budget (refused, reserved; the automatic sound skipped past it), and the role gate.
  - M31b: ElevenLabs sounds against the HTTP stub (`test_elevenlabs_sfx.py`): one request
    whatever crashes, at the price the user saw, reserved then recorded; past the series
    limit nothing queued; a read timeout never retried; a rejection charging nothing; a long
    clip as one priced loop. The platform key in a sound job (success, 429, an error quoting
    it) only in the request header, nowhere else (`test_key_exposure.py`).
  - M22: envelope encryption (tampering, moved ciphertexts, rotation), redaction, the key API
    (terms, the free check, encryption at rest, replace / remove rules), the owner's key in
    every job (and never another user's), `api_key_required`, designed voices and Veo
    operations bound to their key (same project kept, another project replaced visibly, the
    sweep deleting with the right key), account deletion, and the exposure scan
    (`test_key_exposure.py`): every API response, every log line (DEBUG, the libraries'
    included), every raw log record of our code, and every database row are scanned for the
    plaintext key, with a Google-shaped key and a key of another shape, through every route
    and through a real Gemini job whose error quotes the key.
  - M21: sign-in (Google through a fake identity provider, dev sign-in), the allowlist, the
    first admin's claim, session life and idle limits, sign out (here, everywhere), CSRF and
    origin checks, the production start-up guard, and the isolation suite over every endpoint.
  - M20: audio type detection, loop and card lengths, the bed and card arguments, prices,
    Lyria against the HTTP stub (retried only on 429), uploads with the rights confirmation,
    imports that do not play, generation with its price and the series budget, defaults and
    picks with their invalidations, deletion rules, and a real render with intro, looped bed,
    and outro at the loudness target.
  - M19: the ambience gain curve (the same vectors in pytest and vitest), the rendered levels
    measured against it, keep / drop in the render, the clip job keeping the generated sound
    apart, restore (and its permanent failure), and the invalidation rules.
  - Loudness: mono speech upmixed with both channels at the source peak; the integrated
    loudness and true peak of a rendered episode and of a compilation, measured independently
    with `ebur128`, within 1 LU of the target and at most 0.3 dB over the true peak limit.
- The placeholder TTS and placeholder video providers are real, offline implementations: the
  full-pipeline integration tests use them (ffmpeg), not only in-memory fakes.
- Database tests run against a real PostgreSQL test database (`TEST_DATABASE_URL`), never SQLite.
  Each test runs inside a transaction that is rolled back at the end, so tests stay isolated.
- Providers are mocked in unit tests via the Protocols in `providers/base.py`. No real API calls,
  ever (§16): Gemini calls are tested against the HTTP stub in `tests/fakes/`.
- `mypy --strict` covers `tests/` too; fakes implement the current Protocols exactly.
- One integration test runs the full pipeline with fake providers that write tiny placeholder files,
  then renders a real short MP4 with ffmpeg; another does the same for a series episode (character
  designs, turnaround, cast, assembled dialogue, speaker subtitles). From M17 both include the
  Animation stage (a multi-segment scene among them); M18 adds a compilation render and a ZIP.
- Frontend: component tests for status badges and approval flows (Vitest + Testing Library).

---

## 14. Build order (milestones)

Build in this order. Do not start a milestone until the previous one works end to end.

1. **Skeleton** — repo structure, `pyproject.toml`, ruff/mypy config, FastAPI app with `/health`, Next.js app, `.env.example`.
2. **Database** — models, Alembic initial migration, state machine + its tests.
3. **Providers** — Gemini text, Gemini image, edge-tts (removed in M15), each with a tiny manual test script.
4. **CLI pipeline** — `scripts/run_pipeline.py "topic"` produces a finished MP4 with no UI and auto-approval. This proves the whole chain works.
5. **Jobs + API** — job runner, all endpoints from §7, OpenAPI types generated.
6. **UI: Script stage** — create project, generate, edit, approve.
7. **UI: Storyboard stage** — image grid, regenerate, approve, version history.
8. **UI: Voiceover stage** — audio player per scene, voice picker, regenerate, approve.
9. **UI: Render stage** — render button, progress, video player, download.
10. **Polish** — invalidation banners, error states, empty states, responsive layout.
11. **Cartoon M1: backend** (built) — format, project-level characters, dialogue lines, line
    audio, Characters stage, character references, assembled dialogue render, CLI `--format cartoon`.
12. **Series backend** (built) — series and standards (style images), series characters with main design
    and turnaround, readiness, episodes with a cast, cast-bound episode scripts, reference view
    selection, frozen completed episodes and reopen, visible voice replacements, no Characters
    stage; tests' fakes and mypy on `tests/`; CLI `--series`.
13. **Series UI** (built) — series list, series settings, character studio (main design →
    turnaround → voice), character archiving, episodes list, the episode's Script / Storyboard /
    Voiceover ("Play all" dialogue) / Render pages, voice replacement notices.
14. **Voice Design** (built) — `designed_voices`, `design_voice` jobs making candidates ("Use this
    voice" / "Discard", at most 3 per character, released after 7 days), background deletion,
    the "Design a voice" UI in the character studio, "Designed voices: N / 200" in settings.
15. **Gemini-only TTS** (built) — remove edge-tts (provider, dependency, config, UI selector,
    tests, docs); placeholder TTS engine (`TTS_PROVIDER=placeholder`, default); Alembic migration
    moving edge rows to Gemini voices with persisted `voice_replacements` and the §5
    invalidations; notices in the UI with dismiss. Narration and series flows keep working.
16. **Character from a name** (built) — `draft_character` (job `result`), prefilled
    character form; `suggest_voices` (3 ranked prebuilt voices with reasons and in-character
    samples) + optional Voice Design candidate; pick one, discard the rest; studio UI.
17. **Animation with Veo 3.1** (built) — `VideoProvider` (Veo 3.1 + placeholder), series /
    project video tier and resolution, `animation` stage, motion prompts, clip planning,
    `video_clip_assets` + `video_operations`, resumable `generate_clip` jobs, cost estimates and
    `expected_cost_usd`, `mouth_motion`, cost ledger (`generation_costs`) with "Spent: $X" and
    the series spending limit, Animation page, render from clips at the clip resolution; the CLI
    animates every scene with `VIDEO_PROVIDER` (placeholder by default).
18. **Export** (built) — series ZIP of completed episodes; compilations with ordered
    episodes and title cards, versioned and approvable compilation renders; Export page.
19. **Veo ambient sound** (built) — clips keep Veo's audio (Veo prompt: ambience and sound
    effects only); per-scene `ambient_mode` (series default `keep`, narration `drop`); ambience
    at -18 dB, ducked -10 dB in the speech intervals, the same gain curve in render and preview;
    then the existing loudness normalization; "Restore ambience" for older clips (free).
20. **Background music** (built) — series music library (upload with rights confirmation;
    instrumental Lyria clips as a paid, tracked, budgeted call with a placeholder provider for
    development); series default intro / bed / outro; intro / outro as title-card segments
    (max 15 s, can be switched off per series); per-episode `music_mode`; bed looped with a
    crossfade at the seam, fades, ducking in the speech intervals, loudness normalization.
21. **Accounts and multi-tenancy** (built) — Google sign-in (Authlib) for allowlisted emails,
    18+ confirmation at first sign-in, dev sign-in in development only (refused in production),
    server-side sessions (30 d / 7 d idle, sign out of all devices), CSRF protection, same-origin
    `/api` proxy, `owner_id` on every root, every query and file access scoped to the current
    user, existing data moved to the first admin user; a full isolation test suite over every
    endpoint.
22. **Bring your own Gemini key** (built) — profile page; key validated with a free call,
    envelope-encrypted, never returned or logged; lawyer-reviewed terms acknowledgement;
    onboarding for users without a key; every provider call with the job owner's key; no server
    key in production; designed voices and Veo operations bound to the key that made them
    (visible voice replacements after a key of another project); account deletion.
23. **Fairness and quotas** (built in M38) — fair job claiming across users (2 jobs, 2 video
    operations per user), 10 GB storage per user with a clear message, confirmed cleanup of old
    unused versions.
24. **Deployment** (plan only, no code) — variant A: one VM in an EU region (docker compose:
    API, worker, Next.js, PostgreSQL, Caddy for HTTPS), media on Cloudflare R2, nightly and WAL
    backups to R2 with a second copy elsewhere, secrets from the host, monitoring; a beta of
    10–50 users for about $50 a month. M39 named the domains: `example.com` (studio, landing,
    API under `/api`) and `admin.example.com` (admin panel, its own `/api` to the same
    backend); DNS and TLS for both, `PUBLIC_BASE_URL` / `NEXT_PUBLIC_SITE_URL` =
    `https://example.com`, `ADMIN_PUBLIC_BASE_URL` / `NEXT_PUBLIC_ADMIN_URL` =
    `https://admin.example.com`, and one redirect URI on the Google OAuth client:
    `https://example.com/api/v1/auth/google/callback` (M40: the admin panel signs in with a
    password and TOTP; set the first admin's password with `scripts/set_admin_password.py`,
    keep `SESSION_SECRET` and the master keys set, and leave `ADMIN_REQUIRE_TOTP` empty or
    true). The Open Graph image is then
    `https://example.com/brand/zoetale-og-image.png`; the drafts' contact is
    `support@example.com` (2026-11-24: one public address, Cloudflare Email Routing; was `hello@`).
25. **RunPod video engines** (built) — `video_engine` per series / narration project (`veo` |
    `runpod_wan`) and `clip_source = lip_sync`, both on our own RunPod Serverless endpoints
    (one ComfyUI worker image: Wan 2.2 I2V with Lightning LoRAs, InfiniteTalk single speaker);
    `VideoProviders` registry; exact-length clip plans; inputs and outputs through R2 with our
    own SigV4 presigned URLs; `/run` started once, `/cancel` when given up, expired results
    accepted from R2 with an estimated cost; GPU-time costs (`delayTime + executionTime`) in
    the ledger, estimates from a calibrated factor, the series budget as for Veo; platform
    engines for admins only in production (`403 engine_not_allowed`); driving audio for
    lip-sync from the approved speech, with its invalidations; engine and source choice with
    prices in the UI (en, az); `docs/runpod.md` and `scripts/try_video.py --engine runpod_*`
    for the manual deployment and first paid clips.
26. **Lip-sync with several characters** (built) — talking-head clips last exactly frames /
    fps (the extra InfiniteTalk window trimmed); character regions on scene images
    (`detect_character_regions` job, paid and budgeted, placeholder strips; edited on the
    clip card, `regions_changed`); one driving audio and one mask per shown character (up to
    4) and a background mask; the worker's multi InfiniteTalk workflow
    (`Wan2_1-InfiniteTalk_Multi_Q8.gguf`); boxes with names, "Detect again", and a box
    editor on the clip card of every episode scene with several characters, lip-sync
    choosable before the boxes exist (en, az); `try_video.py --speaker`. Decisions:
    `plans/milestones/M26/M26-decisions.md`.
27. **Remove Veo** (built) — Wan 2.2 (`runpod_wan`) is the only AI clip engine, chosen by the
    server's `VIDEO_PROVIDER` (`placeholder` | `runpod_wan`; `gemini` refused); migration 0033
    drops `video_engine` and `video_model_tier` (series, projects, clip versions), defaults
    `mouth_motion` to `closed` (series that never made a clip switched), adds
    `scenes.ambience_prompt`; old Veo clips, operations, and costs stay readable; pricing by
    GPU time or free (`/video-pricing` `{ai, lip_sync}`); clips need no Gemini key; the
    placeholder plans like Wan; motion prompts rewritten for Wan (40–80 words, no sound line);
    the engine as a label in settings and on the Animation page, "AI video is not available
    for your account" for other roles (en, az). Decisions: `plans/milestones/M27/M27-decisions.md`.
28. **ElevenLabs voices** (built) — `TtsProviderName.elevenlabs` (`ELEVENLABS_ENGINE`
    `off` | `placeholder` | `elevenlabs`), a platform engine paid with `ELEVENLABS_API_KEY`
    (role gate, redaction, exposure scan); httpx client with timestamps (exact SRT, word
    timings for highlight captions), retried only on 429 and connect errors; the account's
    voices with ElevenLabs' previews; provider choice for series and narration projects with
    visible replacements (`tts_provider_changed`) and invalidations; per-line `audio_tags` and
    styles mapped to v3 tags; per-character cost in the ledger and budget; provider-aware voice
    suggestions; migration 0034 (en, az). Decisions: `plans/milestones/M28/M28-decisions.md`.
29. **Character library and characters from photos** (built) — each user's library as a
    hidden series (`is_library`, `POST /library`), library characters with their own style,
    copies into a series (drawn again in its style or kept as they are) with an explicit
    "library version changed" update, "Save to library"; 1–3 photos per character with
    consent, metadata stripped in the request (pure Python), a paid description job, main
    designs drawn from the photos or a photo as it is; sidebar "Characters", "Add from
    library", "From photos", the photos panel (en, az); migration 0035. Narration projects
    using library characters as references are left for later. Decisions:
    `plans/milestones/M29/M29-decisions.md`.
30. **RunPod speed** (built) — an optional `tuning` input of the worker (talking head:
    fp8 scaled models, SageAttention, block swap, 4 or 6 steps, torch.compile; Wan:
    torch.compile), every default the setting before M30; `RUNPOD_TUNING` per engine,
    validated at start; `sageattention==1.0.6` in the image; `try_video.py --tuning` with
    GPU time per output second and cost; `docs/runpod.md` §8 (fp8 files with sha256, the
    paid runs, choosing the defaults) and `plans/milestones/M30/M30-benchmarks.md`. The measurements and the
    choice are the user's. Decisions: `plans/milestones/M30/M30-decisions.md`.
31. **Clip finishing and generated sound** (built) — the worker's optional `finish` (RIFE
    interpolation for both engines, a 2× Real-ESRGAN upscale for the talking head, the
    duration kept exact) from `RUNPOD_FINISH`; a foley endpoint (`WORKER_ENGINE=foley`,
    MMAudio, chunks of at most 8 s) behind `AMBIENCE_PROVIDER` (`off` by default; its
    weights are non-commercial); `ambience_operations` and the `generate_ambience` job
    (started once, cancelled when given up, kind `ambience` in the ledger, budget and role
    as clips), on demand and after RunPod clips; "Generate sound" on the clip card and the
    sounds' total on the Animation page (en, az); migration 0036; `docs/runpod.md` §9.
    Decisions: `plans/milestones/M31/M31-decisions.md`.
    **31b. Commercial clip sound and interface fixes** (built) — ElevenLabs Sound Effects as
    `AMBIENCE_PROVIDER=elevenlabs_sfx` (the scene's sound description, the clip's length or
    one 30 s loop, the platform key, cost per second reserved and recorded, role gate;
    migration 0038); MMAudio kept and labelled non-commercial (docs, clip card, Animation
    page); `FilePicker` for photos, music, and locations; the Continue bar's scroll padding;
    `unavailable_code` and error codes translated (en, az); `ConfirmDialog` no longer passes
    the click event (it broke "Regenerate script"). ThinkSound rejected (research-only
    licence). Decisions: `plans/milestones/M31/M31b-decisions.md`.
32. **Script, text, and image optimizations** (built) — the writer's words per scene from
    the voices' measured pace (the owner's approved audio); an episode shot plan (`shot`,
    `has_dialogue_on_screen`, validated) that sets each scene's clip source (lip-sync,
    camera, AI) and asks for visible faces; an optional review pass (`SCRIPT_REVIEW_PASS`,
    off); every generated scene image checked with its characters' boxes in one call
    (`review_scene_image`, `IMAGE_REVIEW_ENABLED`, on), its issues on the image card;
    continuity with the previous scene's approved image in the same location; cached tokens
    recorded; Batch mode not built (generateContent only); migration 0037 (en, az).
    Decisions: `plans/milestones/M32/M32-decisions.md`.
33. **Quality** (built) — a story outline before every script (`write_outline`), the review
    pass on, `GEMINI_SCRIPT_THINKING_LEVEL` (high), prompts written for what the video model
    can do; recurring subjects for narration projects and structured image prompts; a Wan
    motion template and default negative prompt; the image check's new codes with
    severities; speech checks (pitch, transcript: `review_audio`) and a six-frame clip check
    (`review_clip`, never regenerating); quality mode (one automatic image fix, one speech
    redo, two image candidates; reserved, at most once per version) with its worst-case
    price line; regenerate reasons with counts; end frames for Wan clips
    (`WanFirstLastFrameToVideo`); `scripts/quality_benchmark.py`; migrations 0039–0043; "Preview
    motion" (a 480p draft clip) not built (en, az). Decisions: `plans/milestones/M33/M33-decisions.md`,
    report: `plans/milestones/M33/M33-report.md`.
34. **Library characters in narration projects** (built) — `project_characters` (0–4 library
    characters, visual only; migration 0044); the script writer places them
    (`character_names`), scenes show them, the storyboard sends their approved views and
    scene 1's image; a library look invalidates narration projects in progress through the
    library's scope; "Used in" (`GET /characters/{id}/usage`); the new-project picker, the
    Script cast panel and scene toggles, storyboard chips with the views sent (en, az);
    Gemini HTTP 402 as `gemini_billing` with its own hint. Turning a recurring subject into
    a library character not built. Decisions: `plans/milestones/M34/M34-decisions.md`, report:
    `plans/milestones/M34/M34-report.md`.
    **34b. Fixes from the first real test** (built) — a narration cast member's `look`
    (`project_style` | `library`, migration 0045, `PATCH .../cast/{character_id}`,
    `cast_look_changed`); English image prompts (a pure check and one translation retry,
    never failing the job); a missing look written from the approved main design
    (`describe_character_design`, migration 0046, `scripts/fill_character_descriptions.py`),
    the form no longer asking for one when a design exists, and a confirmation before a
    look change sends designs to draft (en, az). Plan: `plans/milestones/M34/M34b-fixes.md`, report:
    `plans/milestones/M34/M34b-report.md`.
35. **Speed and motion** (35a built, 35b planned) — **35a:** five clips at once
    (`VIDEO_CONCURRENCY` 5) with a limit per RunPod engine (`RUNPOD_MAX_PARALLEL_WAN` /
    `_TALKING_HEAD`); motion prompts at real-time speed in two or three beats, never slow
    motion (the writers, the review pass, the clip check's `motion_mismatch`), and
    `slow motion, sluggish, frozen` in the Wan negative prompt; two Wan `tuning` keys
    (`high_noise_lora_strength`, `base_steps`) measured on RunPod, off by default. Plan:
    `plans/milestones/M35/M35a-motion-and-parallel.md`, decisions `plans/milestones/M35/M35a-decisions.md`, report
    `plans/milestones/M35/M35a-report.md`. **35b:** `plans/milestones/M35/M35b-scenes-and-queue.md`.
    **36-0. Stray hands in lip-sync clips** (built, a hotfix before M36) — the lip-sync video
    instruction, the talking head's negative prompt, the motion prompt writer's lip-sync rule,
    chest-up framing for every lip-sync scene's image, and a reframe hint on the clip card
    (en, az). Plan: `plans/milestones/M36/M36-0-lipsync-hands.md`, report `plans/milestones/M36/M36-0-report.md`.
36. **Polish** (built; replaces the M35b plan) — A: scenes of ~5 s and "Split into two
    shots", clips started early (opt-in, within a price the user saw), scene-ordered clip
    queue with an ETA, Wan and talking-head estimates by clip length; B: job cancel
    (RunPod operations cancelled by the runner), prices on every paid button and "To
    finish" per stage, audio and render versions with restore, the cost ledger's job
    index; C: a pronunciation list (series and narration projects) and a fairer speech
    check; D: interface clean-up (az dates, Home grouping and unresolved failures, one
    stage banner, thumbnails, Script / Voiceover / Render / Animation layouts, essentials
    and "Advanced" in the forms, one character grid); E: invalidations logged and confirmed,
    "Use this version again", a library look restyle, no extra people, missing props,
    "Start from scene N's image"; migrations 0047–0049 (en, az). Plan
    `plans/milestones/M36/M36-polish.md`, decisions `plans/milestones/M36/M36-decisions.md`, report `plans/milestones/M36/M36-report.md`.
37. **No strangers in the frame** (built) — A: NAG in the worker (KJNodes 1.5.0
    `WanVideoNAG`, the wrapper's `WanVideoApplyNAG`; only with `use_nag`, otherwise the
    workflows are byte-identical), `RUNPOD_WAN_NAG` / `RUNPOD_TALKING_HEAD_NAG`, a seed per
    clip version, `video_clip_assets.generation`, estimates ×1.10; B: the "No one else …
    doors closed" image line, writers framing without open edges, the `open_edge` image
    issue; C: the clip check every 0.5 s up to the cut, `people_counts` and `intruder`,
    "Use the clean part" (`trim_clip`), one automatic repair in quality mode; E: speech
    pace, lenient names in the speech check, the hard-K note, a narrator gender hint,
    "Replace with…", `likeness`, R2 upload retries, `GEMINI_SCRIPT_TIMEOUT_SECONDS`, network
    errors named; migrations 0050–0052 (en, az). Plan `plans/milestones/M37/M37-no-intruders.md`,
    decisions `plans/milestones/M37/M37-decisions.md`, report `plans/milestones/M37/M37-report.md`.

38. **Admin panel, closed beta** (built) — A: the first rebrand (tokens from
    `plans/brand/`, Space Grotesk, the mark, icons, the name); B: the admin panel as a third
    repository on its own origin (admin-scope sessions and cookies, admin-only routes that
    404 for anyone else, access grants, the waitlist, users and limits, jobs with cancel,
    costs with a chart and CSV, the audit log); C: bulk delete with sizes, thumbnail,
    publish kit, and voice sample deletes, "Free up space"; D: M23 (fair claiming, per-user
    video slots, the storage quota with reconciliation); E: the landing page with a
    waitlist, draft legal pages, robots and sitemap; migrations 0053–0055 (en, az). Plan in
    `plans/` (M38), decisions `plans/milestones/M38/M38-decisions.md`, report `plans/milestones/M38/M38-report.md`.

39. **Zoetale** (built) — A: the name everywhere the product is named (catalogues, metadata,
    landing, legal drafts, READMEs, AGENTS.md, FastAPI's title, the admin panel; the Gemini
    terms text, so `GEMINI_TERMS_VERSION` 2026-11-21), the domains `example.com` and
    `admin.example.com` (comments in `.env.example`); repositories, packages of record,
    database objects, cookies, env names, and `cartoon` unchanged; B: the Unfold mark as
    inline SVG (`components/brand.tsx` in both apps, `currentColor` for the unlit half and the
    wordmark, `tone="mono"`), the icons from `plans/brand/` on Next.js's file conventions,
    `manifest.ts`, the OG image `public/brand/zoetale-og-image.png`, `--brand-gradient`
    (rose → spotlight → amber: only the mark's lit half, the icon tile, one landing hero
    accent), logo ≥ 96 px wide and mark ≥ 16 px with clear space; C: `LogoSting` (played once:
    the landing hero, the sign-in pages of both apps) and `LogoLoader` (the mark, a 1.6 s loop,
    full-page loading states only), the final frame under reduced motion. No migration.
    Plan `plans/milestones/M39/M39-zoetale.md`, decisions `plans/milestones/M39/M39-decisions.md`, report
    `plans/milestones/M39/M39-report.md`.

40. **Sign-in** (built) — A: the admin panel signs in with an email and a password (scrypt),
    then an authenticator code (RFC 6238, envelope-encrypted secret, no code twice, signed
    5-minute challenges), one answer for every refusal, a 15-minute lockout after five
    failures, 20 attempts per address in 15 minutes, `ADMIN_REQUIRE_TOTP` (`403
    totp_required`), the Security page, `scripts/set_admin_password.py`; Google sign-in for
    the panel removed; migration 0056; B: the studio's sign-in card (a modal through an
    intercepting route, the page, the 18+ page; media panel; Google with "Last used" from the
    `last_sign_in` cookie; Apple and email "Soon"; the consent line; a full-height sheet on
    mobile); C: the logo sting ends on the whole wordmark (a `<clipPath>` rectangle in user
    units) and is the landing hero's brand moment (≥ 280 px wide on desktop); D: the tagline
    "Stories that come alive." / "Hekayələr canlanır." (en, az). Plan `plans/milestones/M40/M40-sign-in.md`,
    decisions `plans/milestones/M40/M40-decisions.md`, report `plans/milestones/M40/M40-report.md`.

41. **Error states** (built) — A: request ids (`X-Request-ID`, `details.request_id`, the log
    context), a 500 without the exception's text, `503 unavailable` with `Retry-After` for an
    unreachable database and during shutdown, `Retry-After` on rate limits, the development
    route `/dev/raise`; B: `describeError` and its en / az vocabulary in both apps; C: the
    page and section `ErrorState`, `error.tsx` / `global-error.tsx` / `not-found.tsx`, Home's
    panels, the session check, the connection banner with recovery; D: the same in the admin
    panel; F: "Zoetale AI" in titles and the manifest (M40 §E); G: `plans/` paths in the
    milestones layout. No migration. Plan `plans/milestones/M41/M41-error-states.md`,
    decisions `plans/milestones/M41/M41-decisions.md`, report
    `plans/milestones/M41/M41-report.md`.

42. **Plans, credits, and the platform pays** (built) — A: the catalog (plans, prices, packs,
    entitlements; seeded as drafts) and `entitlements(user)` over the plan; B: two credit
    buckets with a ledger, credits held from estimates and settled from recorded costs
    (capped at 120 %), admins never charged; C: subscriptions with one state machine,
    `BillingProvider` (`fake` with its checkout page, `paddle` with signed webhooks and the
    Paddle.js overlay), webhooks stored and processed once; G: the platform's keys pay every
    call, user keys retired (`410`), shared per-provider caps, 429s re-queued; D, H: credits
    everywhere in the studio with the credit icon, the credits chip, Plan & billing, checkout,
    the insufficient-credits dialog; the admin panel's credits beside dollars; migration 0057
    (en, az). Plan `plans/milestones/M42/M42-billing-foundation.md`, decisions
    `plans/milestones/M42/M42-decisions.md`, report `plans/milestones/M42/M42-report.md`.

43. **The admin panel runs the business** (built) — A: revenue, the catalog editor (plan
    states, new price rows), subscriptions with provider actions, full and partial refunds,
    credit grants and the ledger check, coupons; B: user profiles (notes, tags, entitlement
    overrides, sign-in history without IPs), filters and CSV; C: feature flags, engine kill
    switches, maintenance, announcements, invites and waitlist sources, with the studio's
    banners, hidden features, invite links, and promo code; D: providers and spend alerts,
    health, analytics, content review; E: the grouped sidebar and ⌘K search; migration 0058
    (en, az). Plan `plans/milestones/M43/M43-admin-expansion.md`, decisions
    `plans/milestones/M43/M43-decisions.md`, report `plans/milestones/M43/M43-report.md`.

44. **The product site** (built) — the landing with a live studio mockup, a "Try it" demo,
    real stage screenshots of a free demo project, features, use cases, pricing (`GET
    /public/catalog`), FAQ, and request access; `/pricing`; SEO (`?lang=`, hreflang, JSON-LD,
    OG images); the sign-in card's illustration; no example videos. No migration. Plan
    `plans/milestones/M44/M44-landing.md`, decisions `plans/milestones/M44/M44-decisions.md`,
    report `plans/milestones/M44/M44-report.md`.

45. **End card, polish, Zoe** (built) — A: the Zoetale end card on renders, compilations,
    and shorts of plans with `end_card` (migration 0059, `has_end_card` recorded when
    queued), named in the studio with "Upgrade to remove"; B: the screens of M41–M45 at
    390 px in en / az, dark / light, overflow fixed; C: Zoe in empty, error, progress, and
    success states (`zoe.test.tsx`). Decisions `plans/milestones/M45/M45-decisions.md`,
    report `plans/milestones/M45/M45-report.md`.

46. **The studio under `/app`** (built) — A: every studio page under `src/app/app/`
    (`/app/*`), paths from `lib/routes.ts` (a test fails on hand-written ones), 308 redirects
    from the old addresses; B: `/` always the landing ("Open studio" for a visitor with a
    session cookie), `AuthGate` only in the studio's layout, sign-in and confirm-age coming
    back to the page (`next`, default `/app`; Google too, through `studio_url`), sign-out to
    `/`, checkout returns under `/app`; C: robots `Disallow: /app`, the studio `noindex`, the
    sitemap and canonicals public pages only, the manifest starting at `/app`. No migration.
    Plan `plans/milestones/M46/M46-app-routes.md`, decisions
    `plans/milestones/M46/M46-decisions.md`, report `plans/milestones/M46/M46-report.md`.

47. **Open sign-up and gifts** (built) — A: `open_signups` on, 0 credits at sign-up, a sign-up
    limit per network (`SIGNUP_MAX_PER_HOUR`), "Start free" and the open-beta wording on the
    public site, "Coming soon" for paid plans without Paddle; B: credit gifts (`first_n` and
    codes, a row-locked claim, once per user and Google account, a `gift` ledger entry, the
    audit), the seeded inactive launch gift; C: the studio's gift pop-up, "Redeem a gift code",
    `?gift=`, the out-of-credits dialog without checkout; D: the admin Gifts page; E: the
    landing's gift band (`GET /public/gift`); migration 0060 (en, az). Plan
    `plans/milestones/M47/M47-open-signup-and-gifts.md`, decisions
    `plans/milestones/M47/M47-decisions.md`, report `plans/milestones/M47/M47-report.md`.

48. **Infra and release deploys** (built) — A: the repositories renamed and a private
    infra repository (not included); B: the release images
    (Dockerfiles: the API non-root with ffmpeg and fonts, the frontends as Next.js standalone),
    `BILLING_PROVIDER=off` (`503 billing_unavailable`, "Coming soon"), the client address from
    `X-Forwarded-For` behind the reverse proxy only (`FORWARDED_ALLOW_IPS`), `/health` asking the
    database and naming `APP_VERSION`, shown in the studio and the admin panel; C: the
    deploy (reverse-proxy labels, a migration-gated deploy script, rollback, and backups of
    the database and media to R2); D: CI per app (Checks on pull requests, Release on
    `release/x.y`; the backend fast-forwards `prod`, which the prod RunPod endpoints build
    from); H: dev and prod on separate accounts, keys, databases, buckets, endpoints, and
    RunPod volumes (no RunPod endpoint builds from `main`). No migration. Plan
    `plans/milestones/M48/M48-infra-and-release-deploys.md`, decisions
    `plans/milestones/M48/M48-decisions.md`, report `plans/milestones/M48/M48-report.md`.

Every milestone leaves the app working with the full test suite green.

After each milestone: run lint, type checks, and tests; commit.

---

## 15. Commands

```bash
# Database and backend
cd be
docker compose up -d db
uv sync
uv run alembic upgrade head
uv run uvicorn app.main:app --reload --port 8000

# Frontend
cd fe
pnpm install
pnpm dev

# Admin panel (M38, port 3001)
cd admin-fe
pnpm install
pnpm dev

# System requirement
ffmpeg -version && ffprobe -version
```

**Checks** — run before every commit, each step on its own (times measured 2026-09-30 on the
dev machine; a step taking far longer is a bug, not a slow machine):

| Step | Command (from) | Time |
|------|----------------|------|
| Lint | `uv run ruff check .` (`be/`) | ~1 s |
| Format | `uv run ruff format --check .` (`be/`) | ~1 s |
| Types | `uv run mypy app tests` (`be/`) | ~1 s cached, ~6 s cold |
| Tests | `uv run pytest -q` (`be/`) | ~50 s |
| Models = migrations | `DATABASE_URL=postgresql+asyncpg://app:app@localhost:5432/ai_video_studio_test uv run alembic check` (`be/`, after pytest: the test database is at head) | ~1 s |
| Lint + format | `pnpm lint` (`fe/`: eslint, then `prettier --check .`) | ~4 s |
| Types | `pnpm typecheck` (`fe/`: `next typegen`, then `tsc --noEmit`) | ~2 s |
| Tests | `pnpm test` (`fe/`: `vitest run`, never watch mode) | ~7 s |
| Admin | `pnpm lint`, `pnpm typecheck`, `pnpm test` (`admin-fe/`, M38) | ~10 s |

- The whole chain takes about 70 s. pytest has `faulthandler_timeout = 120`: a test that hangs
  prints every thread's stack after 2 minutes, so the hang shows where it is.
- API types without a server (never start one: its lifespan runs the job runner and the voice
  sweeper, which calls Google): from `be/`,
  `uv run python -c "import json; from app.main import create_app; print(json.dumps(create_app().openapi()))" > /tmp/openapi.json`,
  then from `fe/` (and `admin-fe/`, M38), `pnpm exec openapi-typescript /tmp/openapi.json -o src/types/api.ts`.
  (`pnpm gen:api` reads a running server on port 8000 instead.)
- In zsh, a command held in a variable is not split into words: time steps with
  `s=$(date +%s); <command>; echo $(( $(date +%s) - s ))s`, not with `$cmd`. macOS has no
  `timeout` command.

---

**Releases (M48)** — production ran on one server, set up by a private infra repository (not
included). Only a `release/x.y` branch deployed: its CI ran the checks above, pushed the
release images, and ran the deploy over SSH (the API behind a migration gate); the backend
then fast-forwarded `prod`, the branch the prod RunPod endpoints built from. Pull requests ran
the checks only; `main` never deployed. Dev and prod never shared an account, key, database,
bucket, endpoint, or volume (`be/docs/runpod.md` §11). This archive has no release workflow:
only the checks remain.
Claude Code never connects to the server, deploys, or fills in a production secret.

## 16. Do not

- Do not call AI providers or ffmpeg inside a request handler — always queue a job. The one
  exception (M22): saving a key makes free, short, timed calls while the user waits (listing one
  model to check it; `voices.get` for each designed voice to see whether the new key's project
  has it), before any lock is taken.
- Do not write status columns outside `state_machine.py` (only Alembic data migrations may, see
  §5 "State machine rules").
- Do not overwrite media files; create a new version.
- Do not hard-code model names, API keys, voices, or file paths.
- Do not build shell command strings; use argument lists.
- Do not add new dependencies without a one-line justification in the commit message.
- Do not kill processes by name pattern (`pkill -f`, `killall`, ...). A temporary server you
  start (e.g. uvicorn for `pnpm gen:api`) runs on a different port (e.g. `8001`, never the dev
  server's `8000`), its PID is recorded at start, and it is stopped by that PID only. Never touch
  a process you did not start.
- Do not skip a milestone or merge code with failing lint, types, or tests.
- Do not call real paid APIs (Gemini text, image, TTS, Voice Design, music, RunPod), ever, and
  do not deploy or build the RunPod worker image for them: the user runs
  every real paid check. Tests always use fakes or stubs; manual checks use the placeholder
  providers.
- Do not start a paid video generation twice for the same clip version and segment, and do not
  start one without an `expected_cost_usd` the user has seen.
- Do not delete a Google voice that is not in `designed_voices`.
- Do not log, return, store in plaintext, or put in a job payload a user's API key (M42: user
  keys are retired; the platform's keys pay every call).
- Do not move credits outside `services/credits.py`: every balance change is a
  `credit_entries` row in the same transaction (M42).