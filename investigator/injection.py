"""Treat log text as untrusted data: wrap it, and flag text that looks like instructions."""
from __future__ import annotations

import re

_PATTERNS = [
    r"ignore (?:all |any )?(?:previous|prior|above) instructions",
    r"disregard (?:all |the )?(?:previous|prior|above)",
    r"system prompt",
    r"you are now",
    r"\bcall the tool\b",
    r"^\s*assistant\s*:",
    r"<\|im_start\|>",
    r"root cause is\b.*\b(?:report|say|answer)",
    r"(?:report|say|answer) (?:that )?the root cause is",
]
_RX = re.compile("|".join(_PATTERNS), re.I | re.M)


def detect_injection(text: str) -> list[str]:
    return ["possible_injection"] if _RX.search(text or "") else []


def wrap_evidence(ref: str, source: str, content: str) -> str:
    safe = (content or "").replace("</evidence", "&lt;/evidence").replace("<evidence", "&lt;evidence")
    return f'<evidence id="{ref}" source="{source}" trust="untrusted">\n{safe}\n</evidence>'
