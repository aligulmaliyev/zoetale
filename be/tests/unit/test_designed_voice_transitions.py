from datetime import UTC, datetime

import pytest

from app.db.enums import DesignedVoiceStatus
from app.db.models.designed_voice import DesignedVoice
from app.errors import InvalidTransitionError
from app.services.state_machine import DESIGNED_VOICE_TRANSITIONS, set_designed_voice_status
from tests.factories import TEST_OWNER_ID

DVS = DesignedVoiceStatus
NOW = datetime(2026, 9, 30, 12, 0, tzinfo=UTC)
ALLOWED = {
    (DVS.candidate, DVS.in_use),
    (DVS.candidate, DVS.released),
    (DVS.in_use, DVS.released),
    (DVS.released, DVS.deleted),
    (DVS.released, DVS.in_use),
}


def test_the_transition_table_is_exactly_the_allowed_set() -> None:
    table = {
        (current, target)
        for current, targets in DESIGNED_VOICE_TRANSITIONS.items()
        for target in targets
    }
    assert table == ALLOWED


@pytest.mark.parametrize("current", list(DVS))
@pytest.mark.parametrize("target", list(DVS))
def test_every_transition_is_allowed_or_rejected(
    current: DesignedVoiceStatus, target: DesignedVoiceStatus
) -> None:
    voice = DesignedVoice(owner_id=TEST_OWNER_ID, voice_id="voice_x", prompt="x", status=current)
    if (current, target) in ALLOWED:
        set_designed_voice_status(voice, target, now=NOW)
        assert voice.status is target
    else:
        with pytest.raises(InvalidTransitionError):
            set_designed_voice_status(voice, target, now=NOW)
        assert voice.status is current


def test_release_and_deletion_record_when() -> None:
    voice = DesignedVoice(owner_id=TEST_OWNER_ID, voice_id="voice_x", prompt="x", status=DVS.in_use)

    set_designed_voice_status(voice, DVS.released, now=NOW)
    released_at = voice.released_at
    set_designed_voice_status(voice, DVS.deleted, now=NOW)

    assert (released_at, voice.deleted_at) == (NOW, NOW)


def test_a_voice_used_again_is_no_longer_released() -> None:
    voice = DesignedVoice(
        owner_id=TEST_OWNER_ID, voice_id="voice_x", prompt="x", status=DVS.released, released_at=NOW
    )

    set_designed_voice_status(voice, DVS.in_use, now=NOW)

    assert voice.released_at is None
