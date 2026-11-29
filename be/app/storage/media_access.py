"""M49: how work reads stored media. ffmpeg and ffprobe read inputs from where they are
(`LocalStorage.media_input`: the local path, or a presigned GET URL into R2); nothing is
downloaded to the server first. `fetch_to_tmp` (a download into the job's work dir) is the
exception, allowed only for the uses listed here, each with its reason.
`tests/unit/test_media_access.py` fails on a `fetch_to_tmp` call in any other module, and
on `.resolve(` of a stored path outside the storage modules.
"""

# Module (path from the backend root) -> why it fetches instead of reading the URL.
FETCH_TO_TMP_ALLOWED: dict[str, str] = {
    "app/workers/camera_clip_handler.py": (
        "The camera move's still image (a few hundred KB). ffmpeg opens a `.jpg` / `.png` "
        "input with its image-sequence demuxer, which reads `%` in a presigned URL's "
        "query (`X-Amz-Credential=...%2F...`) as a frame-number pattern."
    ),
    "app/services/render_service.py": (
        "The intro / outro title card's background image, looped with `-loop 1`: the "
        "same image-sequence demuxer as above. One small image per render."
    ),
    "app/services/export_service.py": (
        "A compilation title card's background image, looped with `-loop 1`: the same "
        "image-sequence demuxer. Fetched once per compilation render (kept in its work dir "
        "for every card)."
    ),
}

# Modules that may turn a stored relative path into a local path (`.resolve(`).
RESOLVE_ALLOWED: frozenset[str] = frozenset(
    {
        "app/storage/local.py",
        "app/storage/r2.py",
        # The CLI runs on a development machine and prints the finished file's local path.
        "scripts/run_pipeline.py",
    }
)
