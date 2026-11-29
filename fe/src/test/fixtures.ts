import type {
  AudioAssetRead,
  CharacterDesignAssetRead,
  CharacterRead,
  CharacterView,
  ContentStatus,
  DialogueLineRead,
  ImageAssetRead,
  LineAudioAssetRead,
  ProjectRead,
  SceneRead,
  SeriesRead,
  VideoClipAssetRead,
} from "@/lib/api-client";

const TIMESTAMP = "2026-09-28T10:00:00Z";
export const PROJECT_ID = "11111111-1111-4111-8111-111111111111";

export function makeScene(overrides: Partial<SceneRead> & { id: string }): SceneRead {
  return {
    project_id: PROJECT_ID,
    position: 0,
    narration: "A narration.",
    image_prompt: "An image prompt.",
    script_status: "pending_approval",
    current_image: null,
    current_audio: null,
    current_clip: null,
    motion_prompt: "",
    ambient_mode: null,
    clip_source: "ai",
    lines: [],
    character_ids: [],
    subject_ids: [],
    end_frame: "off",
    has_background_crowd: false,
    end_state: "",
    current_end_frame: null,
    created_at: TIMESTAMP,
    updated_at: TIMESTAMP,
    ...overrides,
  };
}

export function makeProject(overrides: Partial<ProjectRead> = {}): ProjectRead {
  return {
    id: PROJECT_ID,
    title: "Volcanoes",
    topic: "How volcanoes work",
    language: "en-US",
    format: "narration",
    series_id: null,
    voice_name: "Kore",
    tts_provider: "gemini",
    narration_style: "",
    speech_pace: "normal",
    aspect_ratio: "16:9",
    target_duration_seconds: 30,
    style_prompt: "",
    is_subtitles_enabled: false,
    video_resolution: "720p",
    mouth_motion: "closed",
    ambient_mode: "drop",
    quality_mode: "off",
    image_candidates: 1,
    allow_kit_text: false,
    auto_start_clips: false,
    pronunciations: [],
    auto_clips_remaining_usd: null,
    episode_overrides: null,
    music: null,
    stage: "script",
    recurring_subjects: [],
    cast: [],
    library_cast: [],
    scenes: [],
    current_render: null,
    created_at: TIMESTAMP,
    updated_at: TIMESTAMP,
    ...overrides,
  };
}

/** An image version with a file (pass `file_url: null` for one that never finished). */
export function makeImage(
  overrides: Partial<ImageAssetRead> & { id: string; scene_id: string },
): ImageAssetRead {
  const version = overrides.version ?? 1;
  return {
    version,
    is_current: true,
    status: "pending_approval",
    error_message: null,
    file_url: `/assets/images/${overrides.id}/file?v=${version}`,
    prompt_snapshot: "Scene: An image prompt.",
    created_at: TIMESTAMP,
    updated_at: TIMESTAMP,
    ...overrides,
  };
}

/** A clip version with a file: one 6 s Lite segment made from the scene's image. */
export function makeClip(
  overrides: Partial<VideoClipAssetRead> & { id: string; scene_id: string },
): VideoClipAssetRead {
  const version = overrides.version ?? 1;
  return {
    version,
    is_current: true,
    status: "pending_approval",
    error_message: null,
    file_url: `/assets/clips/${overrides.id}/file?v=${version}`,
    prompt_snapshot: "The lava flows.",
    provider: "placeholder",
    model: "placeholder-zoom",
    resolution: "720p",
    segment_seconds: [6],
    target_duration_ms: 5300,
    estimated_cost_usd: 0.3,
    duration_ms: 6000,
    image_id: null,
    ambience_url: null,
    can_restore_ambience: false,
    review: null,
    review_skipped: null,
    created_at: TIMESTAMP,
    updated_at: TIMESTAMP,
    ...overrides,
  };
}

/** An audio version with a file and subtitles (pass `file_url: null` for one that never finished). */
export function makeAudio(
  overrides: Partial<AudioAssetRead> & { id: string; scene_id: string },
): AudioAssetRead {
  const version = overrides.version ?? 1;
  return {
    version,
    is_current: true,
    status: "pending_approval",
    error_message: null,
    file_url: `/assets/audio/${overrides.id}/file?v=${version}`,
    subtitle_url: `/assets/audio/${overrides.id}/file?kind=subtitle&v=${version}`,
    prompt_snapshot: "A narration.",
    duration_ms: 7000,
    review: null,
    created_at: TIMESTAMP,
    updated_at: TIMESTAMP,
    ...overrides,
  };
}

export const SERIES_ID = "22222222-2222-4222-8222-222222222222";

export function makeDesign(
  characterId: string,
  view: CharacterView,
  status: ContentStatus = "approved",
): CharacterDesignAssetRead {
  const id = `${characterId}-${view}`;
  return {
    id,
    character_id: characterId,
    view,
    version: 1,
    is_current: true,
    status,
    error_message: null,
    file_url: `/assets/character-designs/${id}/file?v=1`,
    prompt_snapshot: null,
    created_at: TIMESTAMP,
    updated_at: TIMESTAMP,
  };
}

/**
 * A series character. `designs` sets each view's status (omitted views don't exist); the
 * default is every view approved with a valid voice, i.e. ready.
 */
export function makeCharacter(
  overrides: Partial<CharacterRead> & { id: string; name: string },
  designs: Partial<Record<CharacterView, ContentStatus>> = {
    main: "approved",
    three_quarter: "approved",
    side: "approved",
    back: "approved",
  },
): CharacterRead {
  const views: CharacterView[] = ["main", "three_quarter", "side", "back"];
  const designList = views.flatMap((view) => {
    const status = designs[view];
    return status ? [makeDesign(overrides.id, view, status)] : [];
  });
  const hasApprovedDesigns =
    designList.length === 4 && designList.every((design) => design.status === "approved");
  const isVoiceValid = overrides.is_voice_valid ?? true;
  return {
    series_id: SERIES_ID,
    position: 0,
    personality: "",
    visual_description: `${overrides.name}, drawn simply.`,
    voice_name: "Puck",
    voice_style: "",
    speech_pace: "normal",
    likeness: null,
    voice_design_prompt: null,
    designs: designList,
    has_approved_designs: hasApprovedDesigns,
    is_voice_valid: isVoiceValid,
    is_ready: hasApprovedDesigns && isVoiceValid,
    is_archived: false,
    archived_at: null,
    shares_voice_with: [],
    style_prompt: null,
    source: "described",
    photos: [],
    library_character_id: null,
    is_library_changed: false,
    created_at: TIMESTAMP,
    updated_at: TIMESTAMP,
    ...overrides,
  };
}

export function makeSeries(overrides: Partial<SeriesRead> = {}): SeriesRead {
  return {
    id: SERIES_ID,
    title: "Harbor Friends",
    world_description: "",
    tone: "",
    target_audience: "",
    language: "en-US",
    aspect_ratio: "16:9",
    style_prompt: "",
    tts_provider: "gemini",
    voice_name: "Kore",
    narration_style: "",
    speech_pace: "normal",
    target_episode_duration_seconds: 60,
    is_subtitles_enabled: false,
    video_resolution: "720p",
    mouth_motion: "talking",
    ambient_mode: "keep",
    quality_mode: "off",
    image_candidates: 1,
    auto_start_clips: false,
    pronunciations: [],
    music_intro_track_id: null,
    music_bed_track_id: null,
    music_outro_track_id: null,
    has_music_intro_outro: true,
    spending_limit_usd: null,
    style_images: [],
    locations: [],
    characters: [],
    created_at: TIMESTAMP,
    updated_at: TIMESTAMP,
    ...overrides,
  };
}

export function makeLineAudio(
  overrides: Partial<LineAudioAssetRead> & { id: string; line_id: string },
): LineAudioAssetRead {
  return {
    version: 1,
    is_current: true,
    status: "pending_approval",
    error_message: null,
    file_url: `/assets/line-audio/${overrides.id}/file?v=1`,
    subtitle_url: null,
    prompt_snapshot: null,
    voice_snapshot: null,
    style_snapshot: null,
    duration_ms: 1000,
    review: null,
    created_at: TIMESTAMP,
    updated_at: TIMESTAMP,
    ...overrides,
  };
}

export function makeLine(
  overrides: Partial<DialogueLineRead> & { id: string; scene_id: string },
): DialogueLineRead {
  return {
    position: 0,
    character_id: null,
    text: "Hello there.",
    style: "",
    audio_tags: [],
    current_audio: null,
    created_at: TIMESTAMP,
    updated_at: TIMESTAMP,
    ...overrides,
  };
}
