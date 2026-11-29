from pathlib import Path

import pytest
from pydantic import ValidationError

from app.config import Settings


def test_cors_origins_accepts_comma_separated_string() -> None:
    settings = Settings(cors_origins="http://a.test, http://b.test")  # type: ignore[arg-type]

    assert settings.cors_origins == ["http://a.test", "http://b.test"]


def test_gemini_api_key_is_not_leaked_in_repr() -> None:
    settings = Settings(gemini_api_key="secret-value")  # type: ignore[arg-type]

    assert "secret-value" not in repr(settings)


def test_thinking_level_defaults_to_low() -> None:
    assert Settings().gemini_text_thinking_level == "low"


def test_thinking_level_rejects_minimal() -> None:
    with pytest.raises(ValidationError):
        Settings(gemini_text_thinking_level="minimal")  # type: ignore[arg-type]


def test_relative_storage_root_resolves_against_repo_root(monkeypatch: pytest.MonkeyPatch) -> None:
    repo_root = Path(__file__).resolve().parents[2]
    monkeypatch.chdir(repo_root / "app")

    settings = Settings(storage_root=Path("./storage"))

    assert settings.storage_root == repo_root / "storage"


def test_absolute_storage_root_is_kept(tmp_path: Path) -> None:
    assert Settings(storage_root=tmp_path).storage_root == tmp_path
