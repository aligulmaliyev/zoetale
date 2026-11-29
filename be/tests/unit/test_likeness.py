"""M37 E: a character from photos is drawn as a realistic 3D likeness unless its likeness
says otherwise; a character without photos gets no likeness line."""

from app.db.enums import CharacterLikeness
from app.db.models.character import Character
from app.db.models.character_photo import CharacterPhoto
from app.services.character_service import LIKENESS_LINES, main_reference_note


def _character(likeness: CharacterLikeness | None, *, has_photo: bool) -> Character:
    character = Character(name="Kama", likeness=likeness, library_snapshot=None)
    character.photos = (
        [CharacterPhoto(position=0, file_path="p.jpg", mime_type="image/jpeg")] if has_photo else []
    )
    return character


def test_photo_characters_default_to_a_realistic_3d_likeness() -> None:
    note = main_reference_note(_character(None, has_photo=True))
    assert note.endswith(LIKENESS_LINES[CharacterLikeness.realistic_3d])
    assert "normal-sized eyes" in note


def test_the_chosen_likeness_is_used() -> None:
    note = main_reference_note(_character(CharacterLikeness.photoreal, has_photo=True))
    assert note.endswith(LIKENESS_LINES[CharacterLikeness.photoreal])


def test_without_photos_there_is_no_likeness_line() -> None:
    assert main_reference_note(_character(CharacterLikeness.photoreal, has_photo=False)) == ""
