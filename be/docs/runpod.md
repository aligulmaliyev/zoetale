# RunPod video engines (M25): deploying by hand

The studio's two platform video engines run on our own RunPod Serverless endpoints, paid with
the platform's `RUNPOD_API_KEY` (never a user's key). Since M27 (Veo removed) they are the
only paid video engines: `VIDEO_PROVIDER=runpod_wan` makes every AI clip with Wan, and
lip-sync always uses the talking-head endpoint.

| Engine (`VideoProviderName`) | Endpoint (`WORKER_ENGINE`) | Model | Output |
|---|---|---|---|
| `runpod_wan` (AI clips, with `VIDEO_PROVIDER=runpod_wan`) | `wan_i2v` | Wan 2.2 I2V A14B, fp8, 4-step Lightning LoRAs | 1280×720 / 720×1280, 16 fps, exactly the frames asked (4n + 1, at most 8 s) |
| `runpod_talking_head` (clip source `lip_sync`) | `talking_head` | InfiniteTalk on Wan 2.1 I2V 14B 480p, GGUF Q8: single speaker, or multi (2–4 characters in the picture, each with its own voice and mask; M26) | 832×480 / 480×832, 25 fps, as long as the audio (at most 30 s) |

Nothing here is deployed by the app or by its tests. You run every step below yourself, and
the first real clips too (§16 of CLAUDE.md: no automated paid calls).

## How a clip travels

1. The app uploads the first frame (and, for lip-sync, the driving audio: 16 kHz mono WAV)
   to the R2 bucket under `runpod/{token}/`, and signs a GET URL for each and a PUT URL for
   `runpod/{token}/clip.mp4` (`OBJECT_STORAGE_PRESIGN_TTL_SECONDS`, default 1 h).
2. It queues one job with `POST https://api.runpod.ai/v2/{endpoint_id}/run` and a `policy`
   (`executionTimeout` from the estimate, `ttl` = `VIDEO_OPERATION_TIMEOUT_SECONDS`). `/run`
   is sent once per clip segment and retried only on 429, never on a timeout or 5xx.
3. The worker (`runpod-worker/handler.py`) downloads the inputs, runs the ComfyUI workflow
   (`runpod-worker/workflows.py`), PUTs the MP4 with exactly the signed Content-Type, and
   answers `{"ok": true, "frames", "seconds"}` or `{"ok": false, "error"}`.
4. The app polls `GET /status/{job_id}`, records `delayTime + executionTime` as the clip's
   cost (`generation_costs`, provider `runpod`), downloads the MP4 from R2, and deletes the
   job's objects. When our wait ends or the clip fails, it calls `POST /cancel/{job_id}`; a
   cancel never leads to a second `/run`. Every R2 call (PUT, GET, HEAD, DELETE) is retried
   on network errors, timeouts, 408, 429, and 5xx (5 attempts, about 30 s). A finished job
   whose MP4 still cannot be read keeps its cost and is downloaded again on later polls
   while the MP4 is in R2 (at most a day, the lifecycle rule); it takes no video slot
   meanwhile and is never cancelled or costed again.
5. If RunPod has already forgotten the job (results are kept 30 minutes) and the MP4 is in
   R2, the clip is accepted with an estimated cost (`"estimated": true`); with neither, the
   clip fails with "may have been charged, check the RunPod billing" and is never restarted.

## What was checked, and when

- RunPod docs, 2026-11-16 ("Send API requests", "Operation reference", "Execution
  policies", "Pricing"): `/run` body at most 10 MB (`/runsync` 20 MB); `/status` answers
  `status`, `delayTime`, `executionTime` (milliseconds), `output`, and `error` when it
  failed; statuses `IN_QUEUE`, `IN_PROGRESS`, `COMPLETED`, `FAILED`, `CANCELLED`,
  `TIMED_OUT`; a `/run` result is kept 30 minutes (`/runsync`: 1 minute); `policy.
  executionTimeout` (ms, 5 s to 7 days) and `policy.ttl` (ms, 10 s to 7 days); billing per
  second of a worker's life (cold start, execution, and the idle timeout after the last job);
  RTX 4090 (24 GB) flex price $0.00037/s.
- RunPod docs, 2026-11-17 ("Network volumes"): a network volume mounts at `/runpod-volume`
  in Serverless workers; attaching one ties the endpoint's workers to that volume's data
  center.
- runpod-workers/worker-comfyui, 2026-11-17: `runpod/worker-comfyui:5.10.0-base` is the
  newest base tag (release 5.11.0 has no base image); ComfyUI 0.34.0, torch 2.11 + CUDA 12.8,
  ComfyUI at `/comfyui` on `127.0.0.1:8188`, `/start.sh` starts it and then runs
  `python -u /handler.py`; `comfy-node-install` installs registry nodes.
- runpod-python `rp_job.py`, 2026-11-17: a handler's returned dict becomes the job output;
  an `error` key is moved into the job's error.
- Cloudflare R2 docs, 2026-11-16 ("Presigned URLs", "Object lifecycles"): GET, HEAD, PUT,
  DELETE can be presigned; 1 second to 7 days; region `auto`; a PUT signed with a
  Content-Type must send exactly it; lifecycle rules delete objects under a prefix after N
  days.
- Workflows and model files, 2026-11-17: see the top of `runpod-worker/workflows.py`; every
  file in the table below answered on Hugging Face (sizes as reported there).

- First real lip-sync clip, 2026-11-17 (M26): asked for 117 frames, it came back with 153
  (two whole InfiniteTalk windows, 81 + 72; 6.12 s instead of 4.68 s). The workflow now
  keeps exactly the audio's frames (`ImageFromBatch`), so every clip lasts frames / 25 s.

- Multi-speaker lip-sync (M26), 2026-11-17: `Kijai/WanVideo_comfy_GGUF`,
  `InfiniteTalk/Wan2_1-InfiniteTalk_Multi_Q8.gguf`: 2,646,330,016 bytes, sha256
  `2b9b1dc2fb0f0a351e688ad8dc7545bf90b2a2f20cd91953ac077510ef6b7bc0` (Hugging Face
  `X-Linked-Size` / `X-Linked-ETag`, repo commit `8418a4e`). GGUF Q8 like the single file
  (same size, other weights) and the Q8 GGUF base model: GGUF and non-GGUF cannot be mixed.
  The repo also has `Multi_Q6_K` (2.0 GB) and `Multi_Q4_K_M` (1.4 GB); Q8 matches what runs
  now. The workflow's multi inputs (`audio_2`..`audio_4`, `ref_target_masks`: one mask per
  voice, then the background) were read in ComfyUI-WanVideoWrapper 1.4.8's source; see the
  top of `runpod-worker/workflows.py`.

- Custom node archives, reviewed 2026-11-18 (before customers use the worker). Both are
  installed from these exact archives, checked against their sha256
  (`runpod-worker/install_nodes.py`), not by version number:
  - **ComfyUI-WanVideoWrapper 1.4.8** (sha256 `23d2d9b6…`): the Comfy registry flags it
    ("policy-v0.9: path-traversal", from its automated scan; no human review yet). 1.4.3–1.4.7
    were flagged by an earlier scan too (it took `model.eval()` for `eval`) and then
    approved, and the same author's KJNodes 1.5.1–1.5.4 are flagged under the same policies.
    The archive is byte-identical to GitHub `kijai/ComfyUI-WanVideoWrapper` at `a7439db`
    (the 1.4.8 version bump). 1.4.7 → 1.4.8 is 20 commits in 20 files, all read: no new
    network calls, subprocess, eval / exec, obfuscated code, install scripts, binaries, or
    dependencies. The path inputs such a rule finds (the InfiniteTalk node's `output_path`,
    a LoRA by path) are the same in 1.4.7 and never come from a job: the handler builds
    every workflow and names every file, and ComfyUI listens on 127.0.0.1 only. 1.4.7 has
    every node and input the workflows use, but going back gains nothing.
  - **ComfyUI-VideoHelperSuite 1.7.9** (sha256 `ac63991d…`; registry: active, "Passed
    automated checks"): byte-identical to GitHub `Kosinkadink/ComfyUI-VideoHelperSuite` at
    `3234937`. No install script, binaries, or network code; it runs ffmpeg, gifski, and
    yt-dlp as argument lists (yt-dlp only for a URL instead of a file path, never ours);
    1.7.9's own change is an auth header in its browser script.

The pinned custom nodes run on the base image's ComfyUI 0.34.0: the first real lip-sync clip
(2026-11-17) used them. Not yet proven: that Wan 2.2 14B at 720p fits a 24 GB GPU, and the
multi-speaker workflow (M26) on real clips: the model was trained for two speakers; three or
four use the wrapper's general case. The first real clips decide (see "First real clips").

## 1. Cloudflare R2

1. Create a bucket, e.g. `studio-runpod` (no public access, no custom domain, no CORS: only
   the app and the workers use it, through presigned URLs).
2. Add an object lifecycle rule: prefix `runpod/`, delete objects 1 day after upload. The
   app deletes each job's objects itself; the rule removes whatever a crash leaves behind.
3. Create an R2 API token with **Object Read & Write** on this bucket only. Keep its Access
   Key ID and Secret Access Key (the secret is shown once).
4. Note the bucket's S3 API URL from its settings: `https://<ACCOUNT_ID>.r2.cloudflarestorage.com`
   (a bucket with a jurisdiction, e.g. EU, shows its own URL; use the one shown).

## 2. Network volume with the models

A network volume belongs to one RunPod account. Keep one per environment (dev and prod);
the steps below fill one, and adding one file is the same with only its `get` line. A
volume shared by dev and prod must be **add-only** (§11).

1. In RunPod → Storage, create a network volume of **100 GB** in a data center that offers
   RTX 4090 (and L40S, the fallback) for Serverless. The models take about 76 GB (with the
   fp8 files of §8.1, about 98 GB: the volume was grown to 120 GB).
2. Fill it from a temporary Pod (the cheapest one with the volume attached; on a Pod the
   volume is mounted at the Pod's volume path, `/workspace` unless you changed it; check
   the Pod's details). In the Pod's terminal:

   ```bash
   cd /workspace   # the volume's mount path on this Pod
   mkdir -p models/diffusion_models models/text_encoders models/vae models/loras \
            models/clip_vision models/wav2vec2
   get() { curl -L --fail --retry 3 -o "models/$1/$(basename "$2")" "https://huggingface.co/$2"; }

   # Wan 2.2 I2V A14B (wan_i2v)
   get diffusion_models Comfy-Org/Wan-2.2/resolve/main/split_files/diffusion_models/wan2.2_i2v_high_noise_14B_fp8_scaled.safetensors
   get diffusion_models Comfy-Org/Wan-2.2/resolve/main/split_files/diffusion_models/wan2.2_i2v_low_noise_14B_fp8_scaled.safetensors
   get loras            Comfy-Org/Wan-2.2/resolve/main/split_files/loras/wan2.2_i2v_lightx2v_4steps_lora_v1_high_noise.safetensors
   get loras            Comfy-Org/Wan-2.2/resolve/main/split_files/loras/wan2.2_i2v_lightx2v_4steps_lora_v1_low_noise.safetensors
   get vae              Comfy-Org/Wan-2.2/resolve/main/split_files/vae/wan_2.1_vae.safetensors
   get text_encoders    Comfy-Org/Wan-2.2/resolve/main/split_files/text_encoders/umt5_xxl_fp8_e4m3fn_scaled.safetensors

   # InfiniteTalk (talking_head)
   get diffusion_models city96/Wan2.1-I2V-14B-480P-gguf/resolve/main/wan2.1-i2v-14b-480p-Q8_0.gguf
   get diffusion_models Kijai/WanVideo_comfy_GGUF/resolve/main/InfiniteTalk/Wan2_1-InfiniteTalk_Single_Q8.gguf
   get diffusion_models Kijai/WanVideo_comfy_GGUF/resolve/main/InfiniteTalk/Wan2_1-InfiniteTalk_Multi_Q8.gguf
   get loras            Kijai/WanVideo_comfy/resolve/main/Lightx2v/lightx2v_I2V_14B_480p_cfg_step_distill_rank64_bf16.safetensors
   get vae              Kijai/WanVideo_comfy/resolve/main/Wan2_1_VAE_bf16.safetensors
   get text_encoders    Kijai/WanVideo_comfy/resolve/main/umt5-xxl-enc-bf16.safetensors
   get clip_vision      Comfy-Org/Wan-2.1/resolve/main/split_files/clip_vision/clip_vision_h.safetensors
   get wav2vec2         Kijai/wav2vec2_safetensors/resolve/main/wav2vec2-chinese-base_fp16.safetensors

   du -sh models/*
   ```

   | Folder | File | Size |
   |---|---|---|
   | `diffusion_models` | `wan2.2_i2v_high_noise_14B_fp8_scaled.safetensors` | 14.3 GB |
   | `diffusion_models` | `wan2.2_i2v_low_noise_14B_fp8_scaled.safetensors` | 14.3 GB |
   | `loras` | `wan2.2_i2v_lightx2v_4steps_lora_v1_high_noise.safetensors` | 1.2 GB |
   | `loras` | `wan2.2_i2v_lightx2v_4steps_lora_v1_low_noise.safetensors` | 1.2 GB |
   | `vae` | `wan_2.1_vae.safetensors` | 0.3 GB |
   | `text_encoders` | `umt5_xxl_fp8_e4m3fn_scaled.safetensors` | 6.7 GB |
   | `diffusion_models` | `wan2.1-i2v-14b-480p-Q8_0.gguf` | 18.1 GB |
   | `diffusion_models` | `Wan2_1-InfiniteTalk_Single_Q8.gguf` | 2.6 GB |
   | `diffusion_models` | `Wan2_1-InfiniteTalk_Multi_Q8.gguf` (M26: 2–4 characters) | 2.6 GB (2,646,330,016 bytes) |
   | `loras` | `lightx2v_I2V_14B_480p_cfg_step_distill_rank64_bf16.safetensors` | 0.7 GB |
   | `vae` | `Wan2_1_VAE_bf16.safetensors` | 0.3 GB |
   | `text_encoders` | `umt5-xxl-enc-bf16.safetensors` | 11.4 GB |
   | `clip_vision` | `clip_vision_h.safetensors` | 1.3 GB |
   | `wav2vec2` | `wav2vec2-chinese-base_fp16.safetensors` | 0.2 GB |

   Adding only the multi file to a volume that already has the others (M26): attach the
   volume to a temporary Pod, run the `get` line of `Wan2_1-InfiniteTalk_Multi_Q8.gguf`
   above, check `ls -l models/diffusion_models/Wan2_1-InfiniteTalk_Multi_Q8.gguf` shows
   2646330016 bytes, and delete the Pod. Without it, a lip-sync clip with several
   characters fails with "The model file Wan2_1-InfiniteTalk_Multi_Q8.gguf is not on the
   network volume" (nothing else is affected).

   The files stay flat in their folders: the workflows name them without subfolders
   (`runpod-worker/workflows.py`). Serverless workers see the same files under
   `/runpod-volume/models/...` (`runpod-worker/extra_model_paths.yaml`).
3. Stop and delete the temporary Pod (the volume keeps the files; it is billed per GB per
   month while it exists).

Licences: Wan 2.1 / 2.2 and InfiniteTalk are Apache-2.0. Check the licence of every other
file above (LoRAs, encoders, wav2vec2) on its Hugging Face page before production use. The
image ships no demo media.

## 3. Build and push the worker image

From `be/` on a machine with Docker (RunPod runs `linux/amd64`):

```bash
docker buildx build --platform linux/amd64 -t <registry>/<user>/studio-video-worker:m25-1 runpod-worker
docker push <registry>/<user>/studio-video-worker:m25-1
```

Give every build a new tag (`m25-2`, ...) and point the endpoints at it; never reuse a tag,
or workers may keep the old image. With a private registry, add its credentials in RunPod's container registry settings and
select them on the template.

The build fails if a custom node's archive cannot be downloaded or its sha256 is not the one
pinned in `runpod-worker/install_nodes.py`. A published registry archive does not change: a
different hash means it was replaced, so review the new archive (as in "What was checked")
before pinning it; never just copy the new hash in.

## 4. Two Serverless endpoints

Create a template (or one per endpoint) from the image, then two endpoints:

| Setting | `wan_i2v` | `talking_head` |
|---|---|---|
| Environment | `WORKER_ENGINE=wan_i2v` | `WORKER_ENGINE=talking_head` |
| GPU | RTX 4090 (24 GB); L40S (48 GB) if 720p does not fit | RTX 4090 (24 GB) |
| Network volume | the account's models volume, in the endpoint's data center (prod: `<models-volume>`, EU-RO-1) | the same volume |
| Container disk | 20 GB | 20 GB |
| Min workers / active workers | 0 | 0 |
| Max workers | 1 at first (each job holds a whole GPU) | 1 at first |
| Idle timeout | 5 s (billing runs until the worker stops) | 5 s |
| Execution timeout | leave the default; the app sends `policy.executionTimeout` with every job | same |
| FlashBoot | on | on |

Optional worker settings (environment): `WORKFLOW_TIMEOUT_SECONDS` (default 1500, the
handler's own limit on one workflow), `COMFY_START_TIMEOUT_SECONDS` (default 300).

Copy each endpoint's ID (the `{endpoint_id}` in its API URL).

**Clips at once (M35a).** The app starts at most `VIDEO_CONCURRENCY` operations at once (5
by default), and per engine at most `RUNPOD_MAX_PARALLEL_WAN` / `_TALKING_HEAD` (5 each).
Set each endpoint's **Max workers** to its engine's limit (or the limit to what the
console allows): an operation RunPod queues for want of a worker still runs down
`VIDEO_OPERATION_TIMEOUT_SECONDS`.

## 5. The app's `.env`

```dotenv
# AI clips with Wan (placeholder: free test clips; gemini is refused since M27)
VIDEO_PROVIDER=runpod_wan
# RunPod console: API keys
RUNPOD_API_KEY=
RUNPOD_ENDPOINT_WAN_I2V=<wan_i2v endpoint ID>
RUNPOD_ENDPOINT_TALKING_HEAD=<talking_head endpoint ID>
# The flex price per second of the endpoints' GPU (RTX 4090: 0.00037 on 2026-11-16)
RUNPOD_GPU_PRICE_USD_PER_SECOND=0.00037
# GPU seconds per second of clip, per engine: an estimate until calibrated (below)
RUNPOD_ESTIMATE_GPU_SECONDS_PER_OUTPUT_SECOND={"runpod_wan": 10, "runpod_talking_head": 15}
# M30: the worker's speed settings (§8); {} keeps the settings before M30
RUNPOD_TUNING={}
# M35a: clips at once, overall and per endpoint (each endpoint's Max workers)
VIDEO_CONCURRENCY=5
RUNPOD_MAX_PARALLEL_WAN=5
RUNPOD_MAX_PARALLEL_TALKING_HEAD=5
# R2: the bucket's S3 API URL, its name, and the API token's keys
OBJECT_STORAGE_ENDPOINT=https://<ACCOUNT_ID>.r2.cloudflarestorage.com
OBJECT_STORAGE_BUCKET=studio-runpod
OBJECT_STORAGE_ACCESS_KEY_ID=
OBJECT_STORAGE_SECRET_ACCESS_KEY=
# Who may make AI and lip-sync clips (production); every user may in development
PLATFORM_ENGINES_ALLOWED_ROLES=admin
```

The RunPod key and the R2 secret come from the host's secret manager in production. Both are
registered for redaction: they never appear in logs, errors, or API responses (the exposure
scan checks this). Restart the API and the worker after changing them; `GET /video-pricing`
then shows `ai` (`runpod_wan`) and `lip_sync` without an `unavailable_reason`, and the clip
card's AI video and lip-sync sources are no longer disabled (for roles in
`PLATFORM_ENGINES_ALLOWED_ROLES`; other users keep camera moves and their own clips).

## 6. First real clips (paid: you run them)

1. Dry run, no upload and no call (prints the exact `/run` request and the estimate):

   ```bash
   uv run python -m scripts.try_video frame.png "She smiles and looks up." \
       --engine runpod_wan --duration-ms 5000 --dry-run
   uv run python -m scripts.try_video face.png "He nods slowly." \
       --engine runpod_talking_head --audio speech.mp3 --dry-run
   # M26: two characters, one line each (they play one after another); the box of each
   # character on the image, [ymin, xmin, ymax, xmax] in 0-1000
   uv run python -m scripts.try_video two.png "Two friends talk on a bench." \
       --engine runpod_talking_head --speaker ada.mp3:150,40,950,460 \
       --speaker bea.mp3:150,540,950,960 --dry-run
   ```

   With `--speaker` the script also keeps the voices and masks it made under
   `storage/tmp/try_video_<time>/`: open the masks before paying (white = that character,
   with a margin; the background mask is everything outside the boxes).

2. The same without `--dry-run` (the script asks before starting; the clip lands in
   `storage/tmp/`). The first job of an endpoint is a cold start: the worker loads ComfyUI,
   the custom nodes, and the models from the volume.
3. Check the clip plays and looks right, the job's logs in the RunPod console (an error in
   the workflow is answered as `FAILED` with ComfyUI's message), the R2 bucket is empty
   again, and the job's billed time on RunPod.
4. If the Wan job runs out of GPU memory at 720p, move the `wan_i2v` endpoint to L40S and
   set `RUNPOD_GPU_PRICE_USD_PER_SECOND` to that GPU's price. If a job ends `TIMED_OUT`, the
   estimate is too low for the timeout: raise the engine's
   `RUNPOD_ESTIMATE_GPU_SECONDS_PER_OUTPUT_SECOND` (the timeout is 3 × the estimate + 240 s,
   at most `VIDEO_OPERATION_TIMEOUT_SECONDS`).
5. Then one clip of each kind in the app (an AI video scene, with a motion prompt written by
   "Rewrite" on its clip card, and a lip-sync scene) to see the cost in "Spent" and the clip on the Animation page.
6. Multi-speaker (M26): after adding the multi file, one `--speaker` clip of two characters
   who are clearly apart in the frame; check that each mouth moves only during its own line
   and that the clip lasts the printed length. Then in the app: an episode scene showing
   two characters with lines for both, set to lip-sync; approve its image (the regions are
   found by themselves, or press "Detect"), check the boxes on the clip card (drag a corner
   to fix one), and generate the clip.

## 7. Calibrating `RUNPOD_ESTIMATE_GPU_SECONDS_PER_OUTPUT_SECOND`

Estimates (shown before every clip, checked against the series budget, and reserved while
the job runs) use this factor; the ledger records what RunPod reported. After ten or more
real clips per engine (both warm and cold starts), compare them:

```sql
SELECT model,
       count(*)                                                        AS clips,
       round(sum((units->>'gpu_seconds')::numeric)
             / sum((units->>'output_seconds')::numeric), 1)            AS mean_factor,
       round(max((units->>'gpu_seconds')::numeric
                 / (units->>'output_seconds')::numeric), 1)            AS max_factor
FROM generation_costs
WHERE provider = 'runpod' AND NOT (units ? 'estimated')
GROUP BY model;
```

`gpu_seconds` is `delayTime + executionTime`, so cold starts count. Set each engine's factor
a little above `mean_factor`, and close to `max_factor` if cold starts are frequent, so
estimates (and budget reservations) rarely fall short; the ledger always records the real
time. The RunPod invoice can still be higher than the ledger: the idle timeout after the
last job and parts of a cold start are billed but not reported per job.

## 8. Speed tuning (M30)

M30 made the worker tunable without new images between tries: every job may carry a
`tuning` object, and the app sends the one in `RUNPOD_TUNING` (or `scripts/try_video.py
--tuning` for one run). **Every setting's default is what ran before M30**: with
`RUNPOD_TUNING={}` (the default) the new image builds exactly the same workflows (checked
when it was built: `plans/milestones/M30/M30-decisions.md`). Measured before M30: the talking head with
several characters took about 20 s per sampler step on an RTX 4090, about 75 GPU s per
second of clip.

| Engine | Key | Values | Default |
|---|---|---|---|
| talking head | `model_format` | `gguf_q8`; `fp8_scaled` (the fp8 files below). `fp8_scaled_fast` (fp8 matmul) is refused: it does not work (§8.2) | `gguf_q8` |
| talking head | `attention` | `sdpa`; `sageattn` (SageAttention 1.0.6, in the image since M30) | `sdpa` |
| talking head | `block_swap` | 0–40 transformer blocks kept in CPU memory while sampling (0: the whole model on the GPU, 48 GB GPUs only; a 24 GB GPU needs at least 5–10 with fp8) | 20 |
| talking head | `steps` | 6 or 4 sampler steps | 6 |
| talking head | `torch_compile` | `true`: compile the transformer blocks (each new worker compiles first, for minutes) | `false` |
| Wan | `torch_compile` | `false` only. `true` (compile both experts) is refused: it does not work (§8.3) | `false` |
| Wan | `high_noise_lora_strength` | 0.25–1.0: the strength of the high-noise Lightning LoRA (M35a, §8.4) | 1.0 |
| Wan | `base_steps` | 0 or 2: the high-noise expert runs its first 2 steps without the LoRA at cfg 3.5, then the 4 Lightning steps (M35a, §8.4) | 0 |

The app checks `RUNPOD_TUNING` when it starts (an unknown key or value stops it), and the
worker checks every job's `tuning` before it downloads anything. A model file a setting
needs and the volume lacks fails the job at once: "The model file … is not on the network
volume". With the talking head's `torch_compile` the app gives the job 300 s more before
RunPod's `executionTimeout`.

### 8.1 Rebuild the image and add the fp8 files

1. Build and push the image as in §3 with a new tag (e.g. `m30-1`) and point **both**
   endpoints' template at it. The build now also installs `sageattention==1.0.6` and fails
   if it does not import, and a C compiler with Python's headers for Triton (`CC=gcc`;
   without them `sageattn` failed in round 1: "Failed to find C compiler"). Nothing
   changes for the app until `RUNPOD_TUNING` is set: make one ordinary lip-sync clip and
   one AI clip in the app first, as a check.
2. The fp8 files take about 22 GB more; the volume holds about 76 GB of 100 GB. In RunPod →
   Storage, increase the volume to **120 GB** (a volume can grow, never shrink).
3. From a temporary Pod with the volume attached (as in §2):

   ```bash
   cd /workspace
   get() { curl -L --fail --retry 3 -o "models/$1/$(basename "$2")" "https://huggingface.co/$2"; }
   get diffusion_models Kijai/WanVideo_comfy_fp8_scaled/resolve/main/I2V/Wan2_1-I2V-14B-480p_fp8_e4m3fn_scaled_KJ.safetensors
   get diffusion_models Kijai/WanVideo_comfy_fp8_scaled/resolve/main/InfiniteTalk/Wan2_1-InfiniteTalk-Single_fp8_e4m3fn_scaled_KJ.safetensors
   get diffusion_models Kijai/WanVideo_comfy_fp8_scaled/resolve/main/InfiniteTalk/Wan2_1-InfiniteTalk-Multi_fp8_e4m3fn_scaled_KJ.safetensors
   sha256sum models/diffusion_models/*_fp8_e4m3fn_scaled_KJ.safetensors
   ```

   | File (`diffusion_models`) | Bytes | sha256 |
   |---|---|---|
   | `Wan2_1-I2V-14B-480p_fp8_e4m3fn_scaled_KJ.safetensors` | 16,643,349,018 | `2ff922282cd84589702e6e8c26e083d1160bfc2b217dd44e1ae2688441dc495d` |
   | `Wan2_1-InfiniteTalk-Single_fp8_e4m3fn_scaled_KJ.safetensors` | 2,713,548,210 | `bd6e0e6feab8c22a482b1c4dd7c0504c215c35b507ddc3b4dcaa5d3ef539879e` |
   | `Wan2_1-InfiniteTalk-Multi_fp8_e4m3fn_scaled_KJ.safetensors` | 2,712,729,090 | `4ded4f02f2bf312e7a68f2d75cd0c680a177aef6917c9960a1eddc34f70de26d` |

   (Hugging Face, `Kijai/WanVideo_comfy_fp8_scaled`, 2026-11-18.) Keep the GGUF files:
   going back to `gguf_q8` costs nothing. Delete the Pod.

### 8.2 Measure (paid: you run these)

Use one face image and one speech file of about 5 s for every run, and one two-character
image with two lines for the multi runs. Run each setting **twice** and keep the second
run: the first one of a worker is a cold start. Each run prints `delayTime`,
`executionTime`, GPU s per output s, the cost, and a row for `plans/milestones/M30/M30-benchmarks.md`.
Keep a change only if lips, faces, and hands look as good as the baseline's.

```bash
# 1. baseline (what runs today)
uv run python -m scripts.try_video face.png "He talks calmly." \
    --engine runpod_talking_head --audio speech.mp3 --tuning '{}'
# 2. fp8
uv run python -m scripts.try_video face.png "He talks calmly." \
    --engine runpod_talking_head --audio speech.mp3 --tuning '{"model_format":"fp8_scaled"}'
# 3. + SageAttention
uv run python -m scripts.try_video face.png "He talks calmly." \
    --engine runpod_talking_head --audio speech.mp3 --tuning '{"model_format":"fp8_scaled","attention":"sageattn"}'
# 4. + no block swap
uv run python -m scripts.try_video face.png "He talks calmly." \
    --engine runpod_talking_head --audio speech.mp3 --tuning '{"model_format":"fp8_scaled","attention":"sageattn","block_swap":0}'
# 5. + 4 steps
uv run python -m scripts.try_video face.png "He talks calmly." \
    --engine runpod_talking_head --audio speech.mp3 --tuning '{"model_format":"fp8_scaled","attention":"sageattn","block_swap":0,"steps":4}'
```

- **24 GB GPUs (RTX 4090) need `block_swap` of at least 5–10 with fp8**; `"block_swap": 0`
  fits only on 48 GB GPUs (L40S). Round 1 (2026-11-18, RTX 4090) ran out of memory with
  0 in runs 4 and 5 ("Allocation on device 0 would exceed allowed memory"): the fp8
  model and InfiniteTalk alone are about 19 GB. On a 24 GB GPU give runs 4 and 5
  `"block_swap": 10`, then try 5 blocks if 10 fits (round 2 did: §8.3).
- **`fp8_scaled_fast` (fp8 matmul) does not work; the app and the worker refuse it.** The
  wrapper refuses fp8 matmul with an unmerged LoRA (round 1: "fp8_fast is not supported
  with unmerged LoRAs"). With the LoRA merged into the weights when the model loads,
  ComfyUI did not start (round 2, 2026-11-18, RTX 4090, `"block_swap": 10`: the first try
  failed with "Connection refused", the second with "ComfyUI did not start" after about
  300 s, billed). Not debugged. Trying it again means bringing back the format and the
  merge in `runpod-worker/workflows.py` (as in commit `c4e74f8`) and the format in
  `app/config.py`.
- The talking head's `torch_compile` pays off only when workers stay warm (the compile is
  repeated on every cold start, and the endpoints scale to zero after 5 s); measure it last,
  if at all. Wan's is refused (§8.3).
- Then the best setting with the two-character `--speaker` clip of §6.
- Then the same best setting on other GPUs: set the `talking_head` endpoint's GPU to
  RTX 5090 (32 GB), then L40S (48 GB), and run with that GPU's price from RunPod's pricing
  page, e.g. `RUNPOD_GPU_PRICE_USD_PER_SECOND=<price> uv run python -m scripts.try_video …`,
  so the printed cost is right. A larger GPU can also take `"block_swap": 0`. (Not proven
  before the first runs: SageAttention's Triton kernels and fp8 matmul on the RTX 5090.)

### 8.3 Choose

**Chosen on 2026-11-18 (RTX 4090): `fp8_scaled` + `sageattn` + `"block_swap": 10` for the
talking head; Wan stays as it was (`{}`).** Re-measured on warm workers after the image
rebuild (round 3): the talking head makes about **25.6** GPU s per output s with one speaker
and **43.9** with two (the multi workflow), against the baseline's 47 with one. That is
about $0.0095 and $0.0162 per second of clip, warm. Wan makes **37.0** (about $0.0137 per
second). Every row is in `plans/milestones/M30/M30-benchmarks.md`.

Talking head, GPU s per output s (one 5.31 s single-speaker clip, or one 7.47 s
two-speaker clip, per run):

| Setting | Warm worker | Cold worker |
|---|---|---|
| `{}` (baseline: GGUF Q8, `sdpa`, block swap 20) | | 47.2 |
| `fp8_scaled` | 49.1 | 53.8 |
| `fp8_scaled` + `sageattn` (block swap 20) | 26.8 | 47.4 |
| `fp8_scaled` + `sageattn` + block swap 10 (**chosen**) | **25.5**, round 3: **25.6** | 37.3, round 3: 51.5 |
| the same + 4 steps | round 3: 18.5 | 38.9 |
| the same, two speakers (round 3) | **43.9** | first multi run: 60.1 |
| the same, two speakers + 4 steps (round 3) | 30.5 | first run: 30.7 |
| `fp8_scaled` + `sageattn` + block swap 5 | | 46.1 |
| `fp8_scaled` + `sageattn` + block swap 0 (round 1) | out of memory on 24 GB | |
| `fp8_scaled_fast` + `sageattn` + block swap 10 | ComfyUI did not start (§8.2) | |

Wan (one 5 s clip, 81 frames at 720×1280, per run):

| Setting | Warm worker | Cold worker |
|---|---|---|
| `{}` (**kept**) | **37.0** | 47.7 |
| `{"torch_compile": true}` | failed; now refused (below) | |

- **4 steps** cuts the GPU time by about 28 % with one speaker (18.5 against 25.6) and 31 %
  with two (30.5 against 43.9). It is **not** the default: 6 steps stays until the clips' lips
  and faces are compared (`bench-m30/frames-a3-*.jpg` and the MP4s). To switch, add
  `"steps": 4` to `RUNPOD_TUNING` and change `RUNPOD_MODEL_TALKING_HEAD` (e.g.
  `infinitetalk-fp8-sage-4step`), as in the steps below.
- **Wan `torch_compile` does not work on this image; the app and the worker refuse it**
  (`RUNPOD_TUNING`, `try_video.py --tuning`, and a job's `tuning`; `false` is still
  accepted). Both tries failed: "Cannot access data pointer of Tensor (e.g. FakeTensor, …).
  If you're using torch.compile/export/fx, it is likely that we are erroneously tracing into
  a custom kernel." ComfyUI's `TorchCompileModel` traces into a custom kernel, probably in
  the fp8-scaled weights' path. RunPod billed 50 s and 12 s for the two tries. Not debugged.
  Trying it again means bringing back the two `TorchCompileModel` nodes in
  `runpod-worker/workflows.py` (as in commit `8b91f21`) and dropping the check in
  `app/config.py`. The talking head's `torch_compile` was not measured.
- A **first run** pays more than the warm numbers even on a warm worker:
  - a new workflow loads its weights first, so the first two-speaker run was 60.1;
  - a cold start adds 10–25 GPU s per output s.
- `"block_swap": 0` runs out of memory on a 24 GB GPU (round 1).
- **Not measured:** the RTX 5090 and a 48 GB GPU (L40S), for lack of capacity.

The app's `.env` now has (2026-11-18):

```dotenv
RUNPOD_TUNING={"runpod_talking_head": {"model_format": "fp8_scaled", "attention": "sageattn", "block_swap": 10}}
RUNPOD_MODEL_TALKING_HEAD=infinitetalk-fp8-sage
RUNPOD_ESTIMATE_GPU_SECONDS_PER_OUTPUT_SECOND={"runpod_wan": 43, "runpod_talking_head": 51}
```

The estimate factors are the warm result × 1.15, rounded up:
- talking head: the larger of one and two speakers, 43.9 → 51;
- Wan: 37.0 → 43.

There is one factor per engine, so a single-speaker clip is estimated at about twice its warm
cost. Estimates are checked against the budget, and the ledger records what RunPod bills.
Recalibrate after ten real clips (§7, filtered on the model label). For a later change, the
same steps:

1. Set the winner as the default for every clip, e.g.
   `RUNPOD_TUNING={"runpod_talking_head": {"model_format": "fp8_scaled", "attention": "sageattn", "block_swap": 10}}`
   (`"block_swap": 0` only on a 48 GB GPU).
2. Change `RUNPOD_MODEL_TALKING_HEAD` (e.g. `infinitetalk-fp8-sage`) so the ledger tells old
   and new clips apart.
3. If the GPU changes: the endpoint's GPU list and `RUNPOD_GPU_PRICE_USD_PER_SECOND`.
4. Set `RUNPOD_ESTIMATE_GPU_SECONDS_PER_OUTPUT_SECOND` for the engine from the new runs (the
   warm result × 1.15, the larger of one and two speakers for the talking head), then
   recalibrate after ten real clips as in §7 (filter on the new model label).
5. Restart the API and the worker process. Nothing is rebuilt for any of this.

### 8.4 Livelier Wan motion (M35a)

The 4-step Lightning LoRAs make Wan's motion look like slow motion (the lightx2v maintainers
confirm it). M35a adds two Wan keys, both off by default, both using only the files already on
the volume (`plans/milestones/M35/M35a-decisions.md`):

- `high_noise_lora_strength` (0.25–1.0): a weaker high-noise LoRA, the one change users most
  often report as making motion faster. Same steps, same cost.
- `base_steps: 2`: three passes over 6 steps, the high-noise expert **without** the LoRA at
  cfg 3.5 for steps 0–2, then the high-noise and low-noise Lightning passes (2–4, 4–6) at
  cfg 1, shift 5 throughout. About twice the sampling time. It is also the only pass where
  the negative prompt takes effect: at cfg 1 ComfyUI skips the negative pass.

With neither key the worker builds exactly the workflow before M35a (the pinned-workflow
test).

**Measured on 2026-11-19** (RTX 4090, warm, one 5 s 1280×720 clip per run, a new seed each;
every row is in `plans/milestones/M30/M30-benchmarks.md`):

| Setting | GPU s per output s | Motion (mean frame difference) | Look |
|---|---|---|---|
| `{}` with the M35a motion prompt | **37.5** (cold 53–62) | 4.1–4.3 (the M33 prompt's clip: 1.85) | clean, all three beats |
| `{"high_noise_lora_strength": 0.7}` | 36.5–38.2 | 4.35–4.62 | like `{}` |
| `{"base_steps": 2}` | **67–69** | 6.1–7.8 | faster and larger; ghosting or a double exposure in the busiest frames |

**Neither key is on by default.** The motion prompt alone more than doubled the motion at
no cost. A LoRA strength of 0.7 is free, but its effect stayed within the seed's spread.
`base_steps` adds clearly more motion for 1.8× the GPU time, with visible artifacts.

When a key is switched on, raise `runpod_wan` in `RUNPOD_ESTIMATE_GPU_SECONDS_PER_OUTPUT_SECOND`
to the measured warm factor × 1.15 (`base_steps`: 69 → 80). With `base_steps`, also keep
`VIDEO_OPERATION_TIMEOUT_SECONDS` above a cold worker's time for the longest (8 s) clip, and
give `RUNPOD_MODEL_WAN_I2V` a new label so the ledger tells the clips apart.

## 9. Clip finishing and generated sound (M31)

M31 adds two things to the worker image, and **both are off until you turn them on**:

- **Finishing** (`RUNPOD_FINISH`): RIFE frame interpolation (Wan 16 → 32 fps, the talking
  head 25 → 50 fps) and, for the talking head only, a 2× upscale (832×480 → 1664×960;
  clips up to 12 s, longer ones are interpolated only). A clip still lasts exactly as long
  as before: the worker appends the last frame once more after interpolating.
- **A generated sound** (`AMBIENCE_PROVIDER=runpod_foley`): MMAudio makes a clip's
  ambience from the finished clip on a third endpoint (`WORKER_ENGINE=foley`). It is
  queued by itself after every RunPod clip of a scene that keeps its ambience, and on
  demand from the clip card ("Generate sound"). It never changes the clip's video.

With `RUNPOD_FINISH={}` and `AMBIENCE_PROVIDER=off` (the defaults) the new image builds
exactly the workflows it built before (checked when it was built: `plans/milestones/M31/M31-decisions.md`).

> **Licence: non-commercial.** MMAudio's weights are **CC-BY-NC 4.0** (non-commercial),
> and the CLIP model it needs (Apple DFN5B-CLIP-ViT-H-14-384) is licensed **for scientific
> research only**. This app is a hosted service with paid registration planned: do not
> turn `runpod_foley` on for real users. The app labels it "non-commercial" wherever it
> offers a sound made with it. The commercial-safe engine is ElevenLabs Sound Effects
> (`AMBIENCE_PROVIDER=elevenlabs_sfx`, M31b, `plans/milestones/M31/M31b-decisions.md`), which needs no
> RunPod endpoint. ThinkSound was checked as a replacement and is research-only too. RIFE
> (MIT) and Real-ESRGAN (BSD-3-Clause) have no such limit.

### 9.1 Rebuild the image and add the files

1. Build and push the image as in §3 with a new tag (e.g. `m31-1`) and point the
   `wan_i2v` and `talking_head` endpoints at it. The build now also installs
   ComfyUI-Frame-Interpolation 1.0.11 and ComfyUI-MMAudio 1.0.3 from their Comfy Registry
   archives (checked against their sha256) and MMAudio's pinned requirements, and fails if
   any of them does not import. Make one ordinary AI clip and one lip-sync clip in the app
   first, as a check: nothing changes until the settings below are set.
2. The new files take about 5.6 GB (the volume needs about 104 GB of its 120 GB after M30's
   fp8 files). From a temporary Pod with the volume attached (as in §2):

   ```bash
   cd /workspace
   mkdir -p models/frame_interpolation/rife models/upscale_models \
            models/mmaudio/nvidia/bigvgan_v2_44khz_128band_512x
   curl -L --fail --retry 3 -o models/frame_interpolation/rife/rife49.pth \
       https://github.com/Fannovel16/ComfyUI-Frame-Interpolation/releases/download/models/rife49.pth
   curl -L --fail --retry 3 -o models/upscale_models/RealESRGAN_x2plus.pth \
       https://github.com/xinntao/Real-ESRGAN/releases/download/v0.2.1/RealESRGAN_x2plus.pth

   # Only if you will use the generated sound (see the licence above)
   mm() { curl -L --fail --retry 3 -o "models/mmaudio/$1" \
       "https://huggingface.co/Kijai/MMAudio_safetensors/resolve/5984623e6b436818c6ff287ef6eec93e3e05aa3f/$1"; }
   mm mmaudio_large_44k_v2_fp16.safetensors
   mm mmaudio_vae_44k_fp16.safetensors
   mm mmaudio_synchformer_fp16.safetensors
   mm apple_DFN5B-CLIP-ViT-H-14-384_fp16.safetensors
   bv() { curl -L --fail --retry 3 -o "models/mmaudio/nvidia/bigvgan_v2_44khz_128band_512x/$1" \
       "https://huggingface.co/nvidia/bigvgan_v2_44khz_128band_512x/resolve/95a9d1dcb12906c03edd938d77b9333d6ded7dfb/$1"; }
   bv bigvgan_generator.pt
   bv config.json

   sha256sum models/frame_interpolation/rife/rife49.pth models/upscale_models/*.pth \
       models/mmaudio/*.safetensors models/mmaudio/nvidia/bigvgan_v2_44khz_128band_512x/*
   ```

   | File | Bytes | sha256 |
   |---|---|---|
   | `frame_interpolation/rife/rife49.pth` | 21,345,274 | `e55fd00f3cc184e3c65961f4bb827a9da022e78eed36b055242c0ac30000d533` |
   | `upscale_models/RealESRGAN_x2plus.pth` | 67,061,725 | `49fafd45f8fd7aa8d31ab2a22d14d91b536c34494a5cfe31eb5d89c2fa266abb` |
   | `mmaudio/mmaudio_large_44k_v2_fp16.safetensors` | 2,061,198,424 | `a61378951ba4e8bfde2e977c0ad8211a7e02e1e92fd6a5b1c258a6464c1d102f` |
   | `mmaudio/mmaudio_vae_44k_fp16.safetensors` | 610,966,060 | `2598189f081bd10c86975106e5b6e2490168667429a75b52d77671283f245649` |
   | `mmaudio/mmaudio_synchformer_fp16.safetensors` | 474,981,098 | `b8d05128c76da6ee88720a89d25a5f86c603589883d02b53f563c3c66afe3581` |
   | `mmaudio/apple_DFN5B-CLIP-ViT-H-14-384_fp16.safetensors` | 1,973,509,450 | `d8ad903a79adc2b29bacfeedabfa3d78b03d36d3b4dcb885c0649fe8c5d763cb` |
   | `mmaudio/nvidia/bigvgan_v2_44khz_128band_512x/bigvgan_generator.pt` | 489,041,291 | `d9fe7ec6bd0b44ed9d66973d5012d8181c1570b01e5c72df51973e241dccd357` |
   | `mmaudio/nvidia/bigvgan_v2_44khz_128band_512x/config.json` | 1,403 | `65b7f487bfaf15256056a75f6667ef5f640214c981922a111927873705ea4ddb` |

   (Checked on 2026-11-18.) The worker checks every file it needs before a job runs and
   fails at once with "… is not on the network volume" when one is missing: the nodes
   would otherwise download them while you pay for the GPU. Delete the Pod.

### 9.2 Finishing

Set, for example,
`RUNPOD_FINISH={"runpod_talking_head": {"interpolate": true, "upscale": true}, "runpod_wan": {"interpolate": true}}`
and restart the API and the worker process (the app checks the keys when it starts). With
finishing on, each job gets 120 s more before RunPod's `executionTimeout`. Then (paid):
one lip-sync clip and one AI clip in the app; check the lips stay in time and that the
upscaled faces look better, not waxy. Re-measure the GPU factors (§7, after ten clips
each): finishing adds GPU time to every clip, and the estimates use the factor.

### 9.3 The foley endpoint

1. Create a third endpoint from the same template (§4) with `WORKER_ENGINE=foley`, the
   same network volume, max workers 1, idle timeout 5 s. MMAudio needs about 6 GB of GPU
   memory: an RTX 4090 works; a cheaper 16–24 GB GPU is fine (then use its price below).
2. In the app's `.env`: `RUNPOD_ENDPOINT_FOLEY=<its id>` and
   `AMBIENCE_PROVIDER=runpod_foley`; run `uv run alembic upgrade head` (migration 0036,
   `ambience_operations`) and restart the API and the worker process.
3. Paid check: on the Animation page, "Generate sound" on one finished clip (its price is
   shown on the button), then preview it with "Keep" ambience and render.
4. Calibrate the `runpod_foley` factor in
   `RUNPOD_ESTIMATE_GPU_SECONDS_PER_OUTPUT_SECOND` as in §7 (the ledger rows have kind
   `ambience`, model `RUNPOD_MODEL_FOLEY`). Until then the estimate is 4 GPU s per second
   of clip.

A sound follows an AI or lip-sync clip by itself only when its scene keeps its ambience
and the series budget allows it; a skipped or failed sound never fails the clip.

## 10. Negative guidance (NAG) and seeds (M37)

At cfg 1 neither workflow runs a negative pass, so `negative_prompt` has done nothing since
M25. That is why strangers and stray arms kept walking in (Kama sc. 5, Farid sc. 7).
**Normalized Attention Guidance** applies the negative text inside every cross-attention
instead:

- **Wan:** KJNodes 1.5.0's `WanVideoNAG`, on the high- and low-noise models, and also on the
  base model when `base_steps` is on.
- **Talking head:** the wrapper's `WanVideoApplyNAG`.

The image adds KJNodes 1.5.0 (pinned by sha256 in `install_nodes.py`, without its
requirements). The build fails when either NAG node is missing.

**Backward compatible.**
- The worker turns NAG on only when a job sends `use_nag: true`. Without it every workflow
  is byte-identical to the one before M37 (a test pins both).
- A worker built before M37 refuses no older input.
- If the node is missing at run time, the clip is still made, without NAG, and the output
  says `"nag": false`.
- An optional `seed` replaces the worker's random seed. The output reports the seed it
  used.

**The app** sends NAG for every RunPod engine whose setting is on: `RUNPOD_WAN_NAG` and
`RUNPOD_TALKING_HEAD_NAG`, both `true` by default. It also sends a new seed for every new
clip version, and records both on the clip (`generation`). Estimates count NAG as 10 % more
GPU time (`NAG_GPU_FACTOR`) until you measure it.

### 10.1 The A/B (paid: you run it)

After the push has rebuilt both endpoints (RunPod console → the endpoint → Releases shows
the new build), run these from `be/`. Each pair uses the same image,
prompt, and seed, with NAG off and then on. The prompts are the ones the app sent, without
the user's correction note, and are in `plans/milestones/M37/M37-ab/`.

```bash
KAMA=storage/projects/a30289bc-e43f-4915-8018-bd4cf8d33767/images/28e0d80f-d642-4ba0-a0e2-eaf9e36df7b2/v3.jpg
FARID=storage/projects/1f2fe68a-7cb1-4a15-8866-d1115dabaa2e/images/d17e92ed-faa0-4f08-b221-95e2907dcdda/v2.jpg
for seed in 101 202 303; do
  for nag in off on; do
    uv run python -m scripts.try_video "$KAMA" "$(cat ../plans/milestones/M37/M37-ab/kama-sc5-prompt.txt)" \
      --engine runpod_wan --duration-ms 4220 --seed $seed --nag $nag --yes
    uv run python -m scripts.try_video "$FARID" "$(cat ../plans/milestones/M37/M37-ab/farid-sc7-prompt.txt)" \
      --engine runpod_wan --duration-ms 6660 --seed $seed --nag $nag --yes
  done
done
```

**Cost.** 12 clips cost about $1.33 at the current estimates:

| Clip | NAG off | NAG on |
|---|---|---|
| Kama sc. 5 (4.2 s) | $0.076 | $0.083 |
| Farid sc. 7 (6.7 s) | $0.135 | $0.148 |

That is $0.442 per seed, times 3 seeds. Cold starts add some. Run any line with `--dry-run`
first to see the exact request; that is free.

**What to look at.** The clips land in `storage/tmp/`, in the order run.
- **Kama:** the left edge. Does anyone appear?
- **Farid:**
  - its prompt asks for colleagues coming in, so NAG's "people walking in" works against
    the prompt here;
  - look for a cart or an arm without a body, and for faces that change.
- **Both:** did NAG change the motion or the look otherwise?

Each run prints its GPU seconds per output second; compare on and off to see what NAG
really costs.

**Then:**
- If NAG helps, keep the defaults. Set `NAG_GPU_FACTOR` in `app/providers/base.py` to the
  measured ratio.
- If it hurts a look, set `RUNPOD_WAN_NAG=false` (or `RUNPOD_TALKING_HEAD_NAG=false`) in the
  `.env` and restart the API and the worker. Clips are then made exactly as before M37,
  apart from the recorded seed.

## 11. Prod endpoints (M48)

Development and production never share an endpoint, a volume, a key, or a bucket: each
environment has its own RunPod endpoints (Wan and talking head), its own API key limited to
those endpoints, and its own R2 bucket with the "delete after 1 day" rule on `runpod/` (§1).

- **Builds.** The prod endpoints were built by RunPod's GitHub integration from a `prod`
  branch that the release workflow fast-forwarded after every successful deploy (never
  forced), with Dockerfile `runpod-worker/Dockerfile` and build context `runpod-worker`, and
  the settings of §4. No endpoint built from `main`, so pushing there changed nothing.
- **A shared models volume is add-only.** If dev and prod mount the same network volume (to
  save a second one), a file on it is never overwritten, renamed, or deleted: a new model, or
  a new version of one, gets a **new file name**, and prod uses it only from the release whose
  `runpod-worker/workflows.py` names it.
- **Never uninstall RunPod's GitHub app.** It unlinks every endpoint built from GitHub for
  good (each one then has to be created again, with a new id). To change which repositories
  it sees, use Configure.
- **The check (paid: you run it).** One AI clip and one lip-sync clip in the prod studio as an
  admin; then the ledger rows (`/admin` → Costs, provider `runpod`) against the RunPod console.
