"""Import every model so Base.metadata and the mapper registry are complete.

Imported by `db/session.py` (so every DB user sees all mappers) and by Alembic.
"""

from app.db.models.access_grant import AccessGrant
from app.db.models.admin_audit_log import AdminAuditEntry
from app.db.models.admin_sign_in_attempt import AdminSignInAttempt
from app.db.models.ambience_operation import AmbienceOperation
from app.db.models.asset import (
    AudioAsset,
    CharacterDesignAsset,
    CompilationRenderAsset,
    ImageAsset,
    LineAudioAsset,
    RenderAsset,
    VideoClipAsset,
)
from app.db.models.billing import (
    BillingCustomer,
    BillingEvent,
    BillingTransaction,
    CheckoutSession,
    Coupon,
    CreditEntry,
    CreditPack,
    Plan,
    PlanEntitlement,
    PlanPrice,
    Subscription,
)
from app.db.models.character import Character
from app.db.models.character_photo import CharacterPhoto
from app.db.models.compilation import Compilation, CompilationEpisode
from app.db.models.credit_gift import CreditGift, CreditGiftClaim
from app.db.models.designed_voice import DesignedVoice
from app.db.models.dialogue_line import DialogueLine
from app.db.models.email import EmailMessage, EmailSuppression
from app.db.models.episode_character import EpisodeCharacter
from app.db.models.generation_cost import GenerationCost
from app.db.models.job import Job
from app.db.models.location import Location
from app.db.models.music_track import MusicTrack
from app.db.models.notification import Notification, NotificationState
from app.db.models.platform import (
    AdminUserNote,
    Announcement,
    EngineSwitch,
    FeatureFlag,
    InviteCode,
    PlatformSetting,
    ProviderThrottle,
    SignInEvent,
    WorkerHeartbeat,
)
from app.db.models.project import Project
from app.db.models.project_character import ProjectCharacter
from app.db.models.publish_kit import PublishKit
from app.db.models.scene import Scene
from app.db.models.scene_character import SceneCharacter
from app.db.models.series import Series, SeriesStyleImage
from app.db.models.short import ShortVideo
from app.db.models.user import User, UserAcknowledgement, UserSession
from app.db.models.user_api_key import UserApiKey
from app.db.models.user_storage_usage import UserStorageUsage
from app.db.models.video_operation import VideoOperation
from app.db.models.voice_replacement import VoiceReplacement
from app.db.models.voice_suggestion import VoiceSuggestion
from app.db.models.waitlist_request import WaitlistRequest

__all__ = [
    "AccessGrant",
    "AdminAuditEntry",
    "AdminSignInAttempt",
    "AdminUserNote",
    "AmbienceOperation",
    "Announcement",
    "AudioAsset",
    "BillingCustomer",
    "BillingEvent",
    "BillingTransaction",
    "Character",
    "CharacterDesignAsset",
    "CharacterPhoto",
    "CheckoutSession",
    "Compilation",
    "CompilationEpisode",
    "CompilationRenderAsset",
    "Coupon",
    "CreditEntry",
    "CreditGift",
    "CreditGiftClaim",
    "CreditPack",
    "DesignedVoice",
    "DialogueLine",
    "EmailMessage",
    "EmailSuppression",
    "EngineSwitch",
    "EpisodeCharacter",
    "FeatureFlag",
    "GenerationCost",
    "ImageAsset",
    "InviteCode",
    "Job",
    "LineAudioAsset",
    "Location",
    "MusicTrack",
    "Notification",
    "NotificationState",
    "Plan",
    "PlanEntitlement",
    "PlanPrice",
    "PlatformSetting",
    "Project",
    "ProjectCharacter",
    "ProviderThrottle",
    "PublishKit",
    "RenderAsset",
    "Scene",
    "SceneCharacter",
    "Series",
    "SeriesStyleImage",
    "ShortVideo",
    "SignInEvent",
    "Subscription",
    "User",
    "UserAcknowledgement",
    "UserApiKey",
    "UserSession",
    "UserStorageUsage",
    "VideoClipAsset",
    "VideoOperation",
    "VoiceReplacement",
    "VoiceSuggestion",
    "WaitlistRequest",
    "WorkerHeartbeat",
]
