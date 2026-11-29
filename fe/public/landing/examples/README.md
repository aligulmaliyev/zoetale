# Landing page example videos

Kept for later. Since 2026-11-21 (user decision) the landing shows no example videos: the
hero is a live mockup and "Try it" an illustrated demo. `EXAMPLES` in
`src/lib/landing-example-slots.ts` is empty, so nothing renders a gallery or a slot, and nothing
waits for a video. When real clips exist, a slot (slug, title, format, aspect ratio) goes in
that list and its files here, and a gallery has to be built again (the M44 one was removed).

## Adding a clip

1. Export the finished video from the studio (Render page → Download), then make a short
   web copy of it (at most about 30 s is plenty):
   - H.264 MP4, **at most 4 MB**, **720p** (1280×720, or 720×1280 for 9:16), 30 fps;
   - **no sound track** (it plays muted, in a loop);
   - `-movflags +faststart`, so it starts before it has fully downloaded.

   ```bash
   ffmpeg -i render.mp4 -t 30 -vf "scale=1280:-2,fps=30" -an -c:v libx264 -crf 28 \
     -preset slow -pix_fmt yuv420p -movflags +faststart bulaq.mp4
   ```

2. Make a poster from a good frame, as AVIF (or WebP), 1280 px wide:

   ```bash
   ffmpeg -ss 3 -i bulaq.mp4 -frames:v 1 -vf scale=1280:-2 -c:v libaom-av1 -still-picture 1 -crf 32 bulaq.avif
   ```

3. Name both after the slot's slug: `bulaq.mp4` and `bulaq.avif` (`.webp` and `.jpg` posters
   work too). Nothing else is needed: the server finds them.

## Adding a slot

Add a line to `EXAMPLES` (a new slug, its title, its format: `story`, `ad`, `explainer`, or
`series`, and its aspect ratio) and its files here.

Only real videos made with Zoetale belong here, with the permission of everyone shown in them.
