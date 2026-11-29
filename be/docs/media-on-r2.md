# Media on Cloudflare R2 (M49)

With `MEDIA_STORAGE=r2` every finished file (images, speech, clips, renders, music, exports,
samples, thumbnails) lives in a private R2 bucket under `media/<stored path>`; the server's disk
(`STORAGE_ROOT`) holds only `tmp/jobs/<job>/` work dirs, each removed when its job ends.
`MEDIA_STORAGE=local` (the default) keeps everything on the disk exactly as before M49.

- **Reading:** ffmpeg and ffprobe read inputs from presigned GET URLs (2 h); a few small stills
  are fetched into the job's work dir instead (`app/storage/media_access.py` lists each use and
  why). Outputs are written in the work dir and uploaded; a version is finished only after its
  upload succeeded.
- **Writing:** `PUT` with `If-None-Match: *`: an object is never replaced (a lost answer of our
  own write is recognised by its ETag). Shared files (dubbing, library copies) are server-side
  copies. Deletes list a folder's prefix (with its trailing `/`) and delete only under it.
- **Serving:** the media routes check ownership exactly as before, then answer `302` to a
  presigned URL (`MEDIA_PRESIGN_TTL_SECONDS`, 15 min by default; `Cache-Control: private`,
  a third of it). R2 answers `Range` requests itself; downloads keep their file name through
  `response-content-disposition`.
- **Never in logs:** a presigned URL's query is masked (`?[SIGNED]`) in every log line, error
  message, and error response.

## The bucket (by hand, in the Cloudflare dashboard)

1. Create `<media-bucket>`: **private** (no public access, no r2.dev URL), location hint EU.
2. An R2 API token: **Object Read & Write**, this bucket only. Its access key id and secret go
   into the production env file with the endpoint and the bucket name:
   `MEDIA_R2_ENDPOINT=https://<account>.r2.cloudflarestorage.com`, `MEDIA_R2_BUCKET`,
   `MEDIA_R2_ACCESS_KEY_ID`, `MEDIA_R2_SECRET_ACCESS_KEY` (keep `MEDIA_STORAGE=local` for now).
3. For the backups, a second token: **Object Read only**, this bucket only, into the server's
   `.env.backup` as `R2_MEDIA_KEY` / `R2_MEDIA_SECRET` (the backup script's env file).
4. CORS on the bucket (the studio and the admin panel fetch some files with `fetch`: waveforms,
   subtitles, the ZIP link):
   ```json
   [{"AllowedOrigins": ["https://example.com", "https://admin.example.com"],
     "AllowedMethods": ["GET", "HEAD"], "AllowedHeaders": ["Range"],
     "ExposeHeaders": ["Content-Length", "Content-Range", "Content-Type", "ETag"],
     "MaxAgeSeconds": 3600}]
   ```
5. No lifecycle rule on `media/` (files are deleted by the app, and by "Free up space").

## Moving the existing files (prod, once)

`scripts/media_sync.py` copies every file under `STORAGE_ROOT` except `tmp/` to `media/…`. A dry
run by default; `--apply` uploads what is missing, never replaces an object (one of another size
under the same key is listed as a conflict and left alone), deletes nothing, and checks every
file's size from a fresh listing at the end. A second run copies 0.

```bash
# in the running API container (it has the settings and the volume)
docker exec -it zoetale-api python -m scripts.media_sync            # what would be copied
docker exec -it zoetale-api python -m scripts.media_sync --apply    # copy it
```

1. With the keys in `app.env` and `MEDIA_STORAGE=local`: run it with `--apply` (the studio keeps
   working; files written meanwhile are picked up by the next run).
2. Set `MEDIA_STORAGE=r2` in `app.env` (the Env workflow recreates the API) or release.
3. Right after, run `--apply` once more: the files written between the first copy and the
   switch. It must end with "Every file is in the bucket with its size."
4. Check prod: pages and thumbnails, players and seeking, a download (its file name), a render,
   a short, a lip-sync clip, a ZIP export, the admin panel's previews and its Health page.
5. Only then, after a final backup and with a person's confirmation, empty the volume's old
   files, keeping `tmp/`:
   ```bash
   docker exec zoetale-api sh -c 'cd /data/storage && ls'    # look first
   ```
   Going back to `MEDIA_STORAGE=local` before this step needs no copy back; after it, the files
   would have to come back from the bucket.

## Costs

R2 bills storage (about $0.015 per GB-month), writes (Class A, about $4.50 per million), and
reads (Class B, about $0.36 per million), with **no egress fees** and a free monthly tier (prices
as known in 2026-11; check Cloudflare's pricing page). 100 GB is about $1.50 a month; a render
reads its inputs with a few Class B requests.
