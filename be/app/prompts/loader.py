from functools import cache
from pathlib import Path

_PROMPTS_DIR = Path(__file__).resolve().parent


@cache
def load_prompt(name: str) -> str:
    """Read `app/prompts/<name>.md`. Prompts live in files, never inline in code."""
    return (_PROMPTS_DIR / f"{name}.md").read_text(encoding="utf-8").strip()
