# The landing's stage screenshots

`{script,storyboard,voiceover,animation,render}-{en,az}-{dark,light}.webp`: 1232×720 WebP,
at most 80 KB each, shown by `components/landing/how-it-works.tsx` (the interface language
picks the file, CSS the theme).

They are real screenshots of one demo project, made in the studio with **free features
only** (M44, plan change 3), on a local development stack with the placeholder providers.

## The project

The real lamb project (`plans/brand/illustrations/REAL-PROJECTS.md`, project
`bd5c5d15-f76b-4eaf-8f59-4d94ebc5b374`) stops at Storyboard. For the screenshots it was
rebuilt twice on a development stack: "The lamb who wanted to fly" (en-US) and "Uçmaq istəyən
quzu" (az-AZ), narration projects, 16:9, voice Kore, with its style prompt and image prompts
(listed in `REAL-PROJECTS.md`).

1. **Script.** "Use my own words" (`keep_wording`), one paragraph per scene:

   | #   | English                                                                                    | Azerbaijani                                                                                |
   | --- | ------------------------------------------------------------------------------------------ | ------------------------------------------------------------------------------------------ |
   | 1   | On a quiet hill, under a big golden moon, a little lamb held the string of an orange kite. | Sakit bir təpədə, böyük qızılı Ayın altında balaca quzu narıncı çərpələngin ipini tuturdu. |
   | 2   | She looked up at it and whispered, "One day, I will fly too."                              | O, çərpələngə baxıb pıçıldadı: “Bir gün mən də uçacağam.”                                  |
   | 3   | The night wind lifted the kite higher and higher, almost to the moon.                      | Gecə küləyi çərpələngi getdikcə yuxarı, az qala Aya qədər qaldırdı.                        |
   | 4   | And the hills grew still and soft, as the little lamb fell asleep, dreaming of the sky.    | Təpələr sakitləşdi, balaca quzu isə səmanı xəyal edərək yuxuya getdi.                      |

   The real project's image prompts (English in both); every scene approved.

2. **Storyboard.** "Upload my image" with the real project's four approved images
   (`plans/brand/illustrations/zoetale/original/lamb-frame1…4.jpg`); approved.
3. **Voiceover.** Generated with the placeholder TTS (free, silent); approved. The crop shows
   the player and the narration, not a waveform, so nothing gives the silence away.
4. **Animation.** Every scene's clip source "Camera move" (free, 0 credits); approved.
5. **Render.** "Burn in subtitles" on; the render approved.

## The screenshots

Chromium (Playwright) at device scale factor 2, compact density, reduced motion, signed in
as a development user, resized to 1232×720 with Lanczos and saved as WebP (quality 82):

| File           | Viewport | Crop                                                              |
| -------------- | -------- | ----------------------------------------------------------------- |
| `script-*`     | 1180×760 | the scene list and scene 1's narration and image prompt           |
| `storyboard-*` | 1180×760 | the scene list (approved, with thumbnails) and scene 1's image    |
| `voiceover-*`  | 1180×760 | the scene list, the image, the player, the narration              |
| `animation-*`  | 1180×760 | the clip preview and the clip card: camera move, plan, 0 credits  |
| `render-*`     | 1000×900 | the finished video at 2.4 s with its burned-in subtitle, Download |

Hidden before the shot: the stage notices, the test-mode line on the Animation page, the clip
sources other than the camera move, the waveform, and the end card note under the render (M45). The keyboard hints, the "Spent" chip,
and the header are outside every crop.

To make them again, build the project with the steps above on a development stack, then
crop the same regions of each stage page in both languages and themes.

After replacing them, raise `LANDING_IMAGES_SEARCH` in `src/lib/landing-ideas.ts` so no cache
serves the old files.
