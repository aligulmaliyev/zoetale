"""The Gemini TTS voices: the prebuilt voices with Google's one-word descriptions, our own
notes on them, and the shape of custom (Voice Design) voice IDs. Pure data, no SDK."""

import re
from dataclasses import dataclass

from app.providers.base import Voice

# Voice Design / replicated voices: `voice_...` (stored) or `voicekey_...` (stateless).
_CUSTOM_VOICE_ID = re.compile(r"(voice|voicekey)_[A-Za-z0-9_-]+")

# The prebuilt voices and their one-word character, from the Gemini speech generation docs.
# Every voice speaks every supported language (the model detects the language itself).
PREBUILT_VOICES: dict[str, str] = {
    "Zephyr": "Bright",
    "Puck": "Upbeat",
    "Charon": "Informative",
    "Kore": "Firm",
    "Fenrir": "Excitable",
    "Leda": "Youthful",
    "Orus": "Firm",
    "Aoede": "Breezy",
    "Callirrhoe": "Easy-going",
    "Autonoe": "Bright",
    "Enceladus": "Breathy",
    "Iapetus": "Clear",
    "Umbriel": "Easy-going",
    "Algieba": "Smooth",
    "Despina": "Smooth",
    "Erinome": "Clear",
    "Algenib": "Gravelly",
    "Rasalgethi": "Informative",
    "Laomedeia": "Upbeat",
    "Achernar": "Soft",
    "Alnilam": "Firm",
    "Schedar": "Even",
    "Gacrux": "Mature",
    "Pulcherrima": "Forward",
    "Achird": "Friendly",
    "Zubenelgenubi": "Casual",
    "Vindemiatrix": "Gentle",
    "Sadachbia": "Lively",
    "Sadaltager": "Knowledgeable",
    "Sulafat": "Warm",
}
MULTILINGUAL_LOCALE = "multilingual"


@dataclass(frozen=True)
class VoiceTraits:
    """Our own notes on a prebuilt voice, for voice suggestions. Google publishes only the
    one-word description; gender and tone are ours and stay `is_verified=False` until
    someone has listened to the voice and confirmed them."""

    gender: str
    tone: str
    is_verified: bool = False


VOICE_TRAITS: dict[str, VoiceTraits] = {
    "Achernar": VoiceTraits("female", "soft, gentle, light"),
    "Achird": VoiceTraits("male", "friendly, warm, mid-pitched"),
    "Algenib": VoiceTraits("male", "gravelly, low, rough"),
    "Algieba": VoiceTraits("male", "smooth, calm, mid-low"),
    "Alnilam": VoiceTraits("male", "firm, steady, low"),
    "Aoede": VoiceTraits("female", "breezy, relaxed, bright"),
    "Autonoe": VoiceTraits("female", "bright, clear, lively"),
    "Callirrhoe": VoiceTraits("female", "easy-going, relaxed, warm"),
    "Charon": VoiceTraits("male", "informative, measured, deep"),
    "Despina": VoiceTraits("female", "smooth, warm, calm"),
    "Enceladus": VoiceTraits("male", "breathy, soft, low"),
    "Erinome": VoiceTraits("female", "clear, precise, cool"),
    "Fenrir": VoiceTraits("male", "excitable, energetic, fast"),
    "Gacrux": VoiceTraits("female", "mature, grounded, low"),
    "Iapetus": VoiceTraits("male", "clear, even, mid-pitched"),
    "Kore": VoiceTraits("female", "firm, confident, clear"),
    "Laomedeia": VoiceTraits("female", "upbeat, cheerful, bright"),
    "Leda": VoiceTraits("female", "youthful, light, high"),
    "Orus": VoiceTraits("male", "firm, authoritative, deep"),
    "Puck": VoiceTraits("male", "upbeat, playful, bright"),
    "Pulcherrima": VoiceTraits("female", "forward, bold, expressive"),
    "Rasalgethi": VoiceTraits("male", "informative, knowledgeable, mid-low"),
    "Sadachbia": VoiceTraits("male", "lively, animated, bright"),
    "Sadaltager": VoiceTraits("male", "knowledgeable, calm, warm"),
    "Schedar": VoiceTraits("male", "even, neutral, steady"),
    "Sulafat": VoiceTraits("female", "warm, kind, soothing"),
    "Umbriel": VoiceTraits("male", "easy-going, relaxed, mellow"),
    "Vindemiatrix": VoiceTraits("female", "gentle, soft, calm"),
    "Zephyr": VoiceTraits("female", "bright, airy, energetic"),
    "Zubenelgenubi": VoiceTraits("male", "casual, laid-back, conversational"),
}


def is_gemini_voice_id(voice: str) -> bool:
    """A prebuilt voice name or a custom (Voice Design / replicated) voice ID."""
    return voice in PREBUILT_VOICES or _CUSTOM_VOICE_ID.fullmatch(voice) is not None


def prebuilt_voices(language: str | None) -> list[Voice]:
    """Every prebuilt voice, sorted by name; they are multilingual, so none is filtered out."""
    return [
        Voice(
            short_name=name,
            locale=language or MULTILINGUAL_LOCALE,
            gender=None,
            friendly_name=f"{name} ({description})",
            description=description,
        )
        for name, description in sorted(PREBUILT_VOICES.items())
    ]
