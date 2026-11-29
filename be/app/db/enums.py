from enum import StrEnum


class ProjectFormat(StrEnum):
    narration = "narration"
    cartoon = "cartoon"


class ProjectStage(StrEnum):
    """The same stages for narration projects and episodes (characters are prepared at
    series level)."""

    script = "script"
    storyboard = "storyboard"
    voiceover = "voiceover"
    animation = "animation"
    render = "render"
    completed = "completed"


class ContentStatus(StrEnum):
    draft = "draft"
    generating = "generating"
    pending_approval = "pending_approval"
    approved = "approved"
    failed = "failed"


class JobStatus(StrEnum):
    queued = "queued"
    running = "running"
    succeeded = "succeeded"
    failed = "failed"


class JobType(StrEnum):
    generate_script = "generate_script"
    generate_image = "generate_image"
    generate_audio = "generate_audio"
    render_video = "render_video"
    generate_character_design = "generate_character_design"
    generate_line_audio = "generate_line_audio"
    preview_voice = "preview_voice"
    design_voice = "design_voice"
    draft_character = "draft_character"
    suggest_voices = "suggest_voices"
    generate_motion_prompts = "generate_motion_prompts"
    generate_clip = "generate_clip"
    export_series_zip = "export_series_zip"
    render_compilation = "render_compilation"
    restore_ambience = "restore_ambience"
    import_music = "import_music"
    generate_music = "generate_music"
    rewrite_scene = "rewrite_scene"
    sample_voice = "sample_voice"
    make_camera_clip = "make_camera_clip"
    import_clip = "import_clip"
    render_short = "render_short"
    write_publish_kit = "write_publish_kit"
    generate_thumbnail = "generate_thumbnail"
    dub_project = "dub_project"
    detect_character_regions = "detect_character_regions"
    # M29: characters from the user's photos.
    describe_character_photos = "describe_character_photos"
    import_character_photo = "import_character_photo"
    # M31: a clip's generated sound (foley).
    generate_ambience = "generate_ambience"
    # M32: a scene image checked, with its characters' boxes, in one call.
    review_scene_image = "review_scene_image"
    # M33
    review_audio = "review_audio"
    review_clip = "review_clip"
    # M34b: a missing look description written from the approved main design.
    describe_character_design = "describe_character_design"
    # M37: "Use the clean part": a clip version cut before someone walked in (free).
    trim_clip = "trim_clip"


class DesignedVoiceStatus(StrEnum):
    """A Voice Design voice stored on Google (CLAUDE.md §8 "Voice Design").

    `candidate`: designed, with a sample, waiting for "Use this voice" or "Discard".
    `in_use`: a character's (or a narrator's) voice. `released`: nobody uses it; the
    background sweep deletes it on Google. `deleted`: Google confirmed the deletion.
    """

    candidate = "candidate"
    in_use = "in_use"
    released = "released"
    deleted = "deleted"


class VoiceSuggestionStatus(StrEnum):
    """A suggested voice with its sample: `open` until the user picks it (`used`), picks
    another voice, or asks for new suggestions (`discarded`)."""

    open = "open"
    used = "used"
    discarded = "discarded"


class TtsProviderName(StrEnum):
    """A series or narration project speaks with one provider's voices (edge-tts was
    removed in M15). The engine behind each (real or placeholder) is a server setting:
    `TTS_PROVIDER` for Gemini, `ELEVENLABS_ENGINE` for ElevenLabs (M28, a platform
    engine)."""

    gemini = "gemini"
    elevenlabs = "elevenlabs"


class AudioTag(StrEnum):
    """M28: delivery tags ElevenLabs v3 understands (its prompting guide), sent as `[tag]`
    before a line's text; at most `MAX_AUDIO_TAGS` per line. Gemini ignores them."""

    whispers = "whispers"
    laughs = "laughs"
    sighs = "sighs"
    exhales = "exhales"
    sarcastic = "sarcastic"
    curious = "curious"
    excited = "excited"
    crying = "crying"
    mischievously = "mischievously"


MAX_AUDIO_TAGS = 2


class VoiceReplacementReason(StrEnum):
    """Why a voice was replaced automatically (CLAUDE.md §5 "Visible voice replacements")."""

    edge_tts_removed = "edge_tts_removed"
    # M22: the user's new key (or none) belongs to another Google project, where the
    # designed voice does not exist.
    api_key_changed = "api_key_changed"
    # M28: the series or narration project switched to a provider that lacks the voice.
    tts_provider_changed = "tts_provider_changed"
    # M42: the platform's key cannot reach a voice designed with a user's own key.
    platform_key = "platform_key"


class CharacterView(StrEnum):
    """A series character's design views: `main` is the front view, the rest are the
    turnaround made from it."""

    main = "main"
    three_quarter = "three_quarter"
    side = "side"
    back = "back"


TURNAROUND_VIEWS: tuple[CharacterView, ...] = (
    CharacterView.three_quarter,
    CharacterView.side,
    CharacterView.back,
)
# The order in which a character's views are sent as scene references (§8).
REFERENCE_VIEW_ORDER: tuple[CharacterView, ...] = (CharacterView.main, *TURNAROUND_VIEWS)


class VideoResolution(StrEnum):
    """Clip resolution; the render is made at the same size (never upscaled)."""

    p720 = "720p"
    p1080 = "1080p"


class MouthMotion(StrEnum):
    """Whether speaking characters move their mouths in the clips (not lip-synced)."""

    talking = "talking"
    closed = "closed"


class SpeechPace(StrEnum):
    """M37: how fast a voice speaks (Gemini: a sentence in the style; ElevenLabs: the
    speech time-stretched)."""

    slow = "slow"
    normal = "normal"
    fast = "fast"


class CharacterLikeness(StrEnum):
    """M37: how a main design drawn from photos looks (null: `realistic_3d`)."""

    stylised = "stylised"
    realistic_3d = "realistic_3d"
    photoreal = "photoreal"


class QualityMode(StrEnum):
    """M33: whether paid quality steps run on their own (an image fixed once after a major
    issue, two image candidates, a flagged voice redone once). The checks run either way."""

    off = "off"
    on = "on"


class RegenerateReasonCode(StrEnum):
    """M33 Q7: why the user regenerated an image, a speech, or a clip (kept on the new
    version's job payload, never a column)."""

    hands = "hands"
    face = "face"
    wrong_motion = "wrong_motion"
    voice = "voice"
    pronunciation = "pronunciation"
    other = "other"


class EndFrameMode(StrEnum):
    """M33 Q6: whether a scene's AI clip ends on an end-frame image (Wan's first-and-last
    frame), an edit of the approved scene image showing the scene's end state."""

    off = "off"
    on = "on"


class ImageKind(StrEnum):
    """M33 Q6: a scene image version is the scene's image or its clip's end frame; each
    kind has its own current version."""

    scene = "scene"
    end_frame = "end_frame"


class AmbientMode(StrEnum):
    """Whether a scene's clip keeps its own sound (an upload's, older Veo clips') as an
    ambient layer under the speech."""

    keep = "keep"
    drop = "drop"


class MusicRole(StrEnum):
    """Where a series music track plays: before the first scene, under the scenes, or after
    the last scene."""

    intro = "intro"
    bed = "bed"
    outro = "outro"


class CharacterSource(StrEnum):
    """M29: how a character's look started: from a description, or from the user's photos."""

    described = "described"
    photo = "photo"


class LibraryLook(StrEnum):
    """M29: a library character in a series: drawn again in the series' style, or its
    library views copied as they are."""

    series_style = "series_style"
    library = "library"


class CastLook(StrEnum):
    """M34b: how a narration project draws a library character it casts: its identity in
    the project's style, or its library views' own style as they are."""

    project_style = "project_style"
    library = "library"


class MusicSource(StrEnum):
    upload = "upload"
    generated = "generated"


class MusicMode(StrEnum):
    """An episode's music: the series' default tracks, none, or its own picks."""

    series = "series"
    off = "off"
    custom = "custom"


class VideoProviderName(StrEnum):
    # Veo 3.1 (removed in M27): only older clips name it; nothing makes one any more.
    gemini = "gemini"
    placeholder = "placeholder"
    # A free clip drawn from the still with ffmpeg (budget mode), not a provider call.
    camera = "camera"
    # A video the user uploaded for the scene, converted with ffmpeg.
    upload = "upload"
    # M25: platform engines on our own RunPod Serverless endpoints (paid by the platform):
    # Wan 2.2 image-to-video, and InfiniteTalk lip-synced to the scene's own audio.
    runpod_wan = "runpod_wan"
    runpod_talking_head = "runpod_talking_head"


class AmbienceProviderName(StrEnum):
    """Who made a clip's generated sound (M31): the free placeholder (brown noise drawn with
    ffmpeg), MMAudio on the platform's own RunPod endpoint, or (M31b) ElevenLabs Sound
    Effects from the scene's sound description."""

    placeholder = "placeholder"
    runpod_foley = "runpod_foley"
    elevenlabs_sfx = "elevenlabs_sfx"


class ShortFraming(StrEnum):
    """How a landscape video fills a vertical short: fitted over a blurred copy of itself,
    or cropped to the centre."""

    blur = "blur"
    crop = "crop"


class SceneShot(StrEnum):
    """M32: how an episode scene is framed, from the script writer's shot plan. Dialogue
    seen on screen is a close-up or a medium shot of at most two speakers (lip-sync); a
    wide shot establishes the place and has no speech on screen."""

    close_up = "close_up"
    medium_two_shot = "medium_two_shot"
    wide = "wide"


class ClipSource(StrEnum):
    """How a scene's next clip is made: the server's AI clip engine (Wan 2.2, M27), a
    talking head lip-synced to the scene's own audio (M25), or a free camera move over the
    still (budget mode)."""

    ai = "ai"
    lip_sync = "lip_sync"
    camera = "camera"


class VideoOperationStatus(StrEnum):
    """One paid video generation (§8 "The generate_clip job").

    `starting`: recorded and committed before the provider call; `running`: the provider
    returned its operation name; `succeeded`: the segment is downloaded; `failed`.
    """

    starting = "starting"
    running = "running"
    succeeded = "succeeded"
    failed = "failed"


class CostKind(StrEnum):
    text = "text"
    image = "image"
    tts = "tts"
    video = "video"
    voice_design = "voice_design"
    music = "music"
    # M31: a clip's generated sound.
    ambience = "ambience"


class UserRole(StrEnum):
    admin = "admin"
    user = "user"


class UserStatus(StrEnum):
    """A `disabled` user cannot sign in, and their sessions stop working. `deleting` (M22):
    the user asked to delete their account; their work is gone, and the row stays only
    until their designed voices are deleted on Google with their key."""

    active = "active"
    disabled = "disabled"
    deleting = "deleting"


class AcknowledgementKind(StrEnum):
    """What a user confirmed: that they are 18 or older (Gemini API terms, at the first
    sign-in), and the Gemini terms of a version, before saving a key (M22)."""

    age_18_plus = "age_18_plus"
    gemini_terms = "gemini_terms"


class ApiKeyProvider(StrEnum):
    gemini = "gemini"


class ApiKeyStatus(StrEnum):
    """A user's key (M22). `active`: pays for the user's work (at most one per user).
    `retiring`: replaced or removed, kept encrypted only until the designed voices made with
    it are deleted on Google; then the row is destroyed."""

    active = "active"
    retiring = "retiring"


class WaitlistStatus(StrEnum):
    """M38: a request for access to the closed beta. `approved` gave the email an access
    grant; `dismissed` was looked at and not let in."""

    pending = "pending"
    approved = "approved"
    dismissed = "dismissed"


class SessionScope(StrEnum):
    """M38: which app a sign-in session belongs to. An `app` session works only on the app's
    routes, an `admin` session only on the admin panel's (its own cookie, origin, and
    shorter limits)."""

    app = "app"
    admin = "admin"


# --- M42: plans, credits, subscriptions -------------------------------------------------


class BillingInterval(StrEnum):
    month = "month"
    year = "year"


class BillingProviderName(StrEnum):
    """Who takes the money: the fake provider (development and tests) or Paddle."""

    fake = "fake"
    paddle = "paddle"


class BillingMode(StrEnum):
    """M48: `BILLING_PROVIDER` as the API reports it: a provider, or `off` (nothing is
    sold yet). Never stored: `off` writes no billing row."""

    off = "off"
    fake = "fake"
    paddle = "paddle"


def billing_mode(provider: BillingProviderName | None) -> BillingMode:
    return BillingMode(provider.value) if provider is not None else BillingMode.off


class EntitlementKey(StrEnum):
    """What a plan gives (CLAUDE.md §5 "Plans and credits")."""

    monthly_credits = "monthly_credits"
    one_time_credits = "one_time_credits"
    storage_quota_bytes = "storage_quota_bytes"
    job_concurrency = "job_concurrency"
    video_concurrency = "video_concurrency"
    max_render_resolution = "max_render_resolution"
    end_card = "end_card"
    priority = "priority"


class CreditBucket(StrEnum):
    """`monthly`: a subscription's credits, expiring at the period's end; `lasting`:
    purchased packs, the Free plan's one-time credits, admin grants."""

    monthly = "monthly"
    lasting = "lasting"


class CreditEntryKind(StrEnum):
    grant_monthly = "grant_monthly"
    grant_once = "grant_once"
    purchase = "purchase"
    admin_grant = "admin_grant"
    admin_deduct = "admin_deduct"
    reservation = "reservation"
    reservation_release = "reservation_release"
    charge = "charge"
    refund = "refund"
    expire = "expire"
    # M47: a credit gift claimed (the lasting bucket).
    gift = "gift"


class SubscriptionStatus(StrEnum):
    trialing = "trialing"
    active = "active"
    past_due = "past_due"
    paused = "paused"
    canceled = "canceled"


class TransactionKind(StrEnum):
    subscription = "subscription"
    credit_pack = "credit_pack"


class TransactionStatus(StrEnum):
    """M43: `partially_refunded` after a partial refund (`refunded_usd` says how much)."""

    completed = "completed"
    failed = "failed"
    refunded = "refunded"
    partially_refunded = "partially_refunded"


class CheckoutStatus(StrEnum):
    open = "open"
    completed = "completed"
    failed = "failed"


class FeatureKey(StrEnum):
    """M43: what an admin can switch on or off, globally, per plan, or per user."""

    platform_engines = "platform_engines"
    lip_sync = "lip_sync"
    elevenlabs = "elevenlabs"
    music_generation = "music_generation"
    shorts = "shorts"
    dubbing = "dubbing"
    publish_kit = "publish_kit"
    apple_sign_in = "apple_sign_in"
    email_sign_in = "email_sign_in"
    open_signups = "open_signups"


class EngineName(StrEnum):
    """M43: the engines an admin can turn off (the M42 provider groups)."""

    gemini = "gemini"
    elevenlabs = "elevenlabs"
    runpod = "runpod"


class AnnouncementLevel(StrEnum):
    info = "info"
    warning = "warning"
    maintenance = "maintenance"


class AnnouncementAudience(StrEnum):
    """`plan`: users on the plan named by `audience_value`; `tag`: users with that tag."""

    all = "all"
    plan = "plan"
    tag = "tag"


class GiftKind(StrEnum):
    """M47: how a credit gift is claimed: offered to the first `max_claims` users, or by a
    code."""

    first_n = "first_n"
    code = "code"


class EmailKind(StrEnum):
    """M50: every product email (CLAUDE.md §5 "Emails")."""

    welcome = "welcome"
    video_ready = "video_ready"
    export_ready = "export_ready"
    work_paused = "work_paused"
    credits_returned = "credits_returned"
    credits_gifted = "credits_gifted"
    balance_low = "balance_low"
    # M52: a refund removed unused credits (a subscription period's, a pack's).
    credits_removed = "credits_removed"
    account_deleted = "account_deleted"
    admin_digest = "admin_digest"
    admin_alert = "admin_alert"


class EmailCategory(StrEnum):
    """M50: who sends an email and whether its reader can turn it off (`studio`, `credits`)."""

    account = "account"
    studio = "studio"
    credits = "credits"
    team = "team"


class EmailStatus(StrEnum):
    """M50: `queued` -> `sending` (a worker took it) -> `sent` | `failed`; `skipped` (email
    off, the category off, the data gone) and `suppressed` (a bounced or complaining
    address) are decided when sending."""

    queued = "queued"
    sending = "sending"
    sent = "sent"
    failed = "failed"
    suppressed = "suppressed"
    skipped = "skipped"


class SuppressionReason(StrEnum):
    """M50: why an address gets no more mail: a hard bounce (nothing), a complaint (only
    the account-deletion email)."""

    hard_bounce = "hard_bounce"
    complaint = "complaint"


class NotificationKind(StrEnum):
    """M51: an admin's `announcement`, or a `system` notification about the user's work
    (the moments the M50 emails tell about)."""

    announcement = "announcement"
    system = "system"


class NotificationAudience(StrEnum):
    """M51: who sees a notification: everyone, the users of one plan (`audience_value` is
    the plan's code), or one user (`user_id`)."""

    all = "all"
    plan = "plan"
    user = "user"


class NotificationLevel(StrEnum):
    info = "info"
    success = "success"
    warning = "warning"


class NotificationEvent(StrEnum):
    """M51: what a system notification tells about; the studio writes its text."""

    video_ready = "video_ready"
    export_ready = "export_ready"
    work_paused = "work_paused"
    credits_returned = "credits_returned"
    credits_gifted = "credits_gifted"
    balance_low = "balance_low"
    # M52: a refund removed unused credits.
    credits_removed = "credits_removed"
