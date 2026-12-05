"""Prompt templates (markdown files with {{placeholders}})."""
from __future__ import annotations

import hashlib
from functools import lru_cache
from pathlib import Path

from ..taxonomy import taxonomy_text

_DIR = Path(__file__).parent


@lru_cache
def _load(name: str) -> str:
    return (_DIR / f"{name}.md").read_text()


def render(name: str, **values: str) -> str:
    text = _load(name)
    for k, v in values.items():
        text = text.replace("{{" + k + "}}", str(v))
    return text


def messages(name: str, **values: str) -> list[dict]:
    return [
        {"role": "system", "content": render("system", taxonomy=taxonomy_text())},
        {"role": "user", "content": render(name, **values)},
    ]


def prompts_hash() -> str:
    h = hashlib.sha256()
    for p in sorted(_DIR.glob("*.md")):
        h.update(p.read_bytes())
    return h.hexdigest()[:12]
