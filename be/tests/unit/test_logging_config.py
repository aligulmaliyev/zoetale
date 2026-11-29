import json
import logging
import sys

from app.logging_config import JsonFormatter, log_context


def _format(message: str, exc_info: bool = False) -> dict[str, str]:
    record = logging.LogRecord(
        name="app.test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg=message,
        args=None,
        exc_info=None,
    )
    if exc_info:
        try:
            raise ValueError("boom")
        except ValueError:
            record.exc_info = sys.exc_info()
    parsed: dict[str, str] = json.loads(JsonFormatter().format(record))
    return parsed


def test_log_line_is_json_with_required_fields() -> None:
    entry = _format("hello")

    assert entry["level"] == "INFO"
    assert entry["logger"] == "app.test"
    assert entry["message"] == "hello"
    assert entry["timestamp"].endswith("+00:00")
    assert not {"project_id", "scene_id", "job_id"} & entry.keys()


def test_log_context_adds_ids_and_resets_after_block() -> None:
    with log_context(project_id="p-1", job_id="j-1"):
        inside = _format("inside")
        with log_context(scene_id="s-1"):
            nested = _format("nested")

    outside = _format("outside")

    assert inside["project_id"] == "p-1"
    assert inside["job_id"] == "j-1"
    assert "scene_id" not in inside
    assert nested["scene_id"] == "s-1"
    assert nested["project_id"] == "p-1"
    assert not {"project_id", "scene_id", "job_id"} & outside.keys()


def test_exception_is_included() -> None:
    entry = _format("failed", exc_info=True)

    assert "ValueError: boom" in entry["exception"]
