"""Shrink raw tool output: keep error windows + tail, collapse repeated lines, cap size."""
from __future__ import annotations

import re

_ERR = re.compile(r"error|fatal|exception|traceback|failed|denied|refused|killed|no space|unhealthy|panic|warn", re.I)
_TS = re.compile(r"^\S*\d{4}-\d{2}-\d{2}[T ][\d:.,]+Z?\s*")


def collapse_repeats(lines: list[str]) -> list[str]:
    out: list[str] = []
    prev_key, count = None, 0
    for line in lines:
        key = _TS.sub("", line)
        if key == prev_key:
            count += 1
            continue
        if count:
            out.append(f"    [previous line repeated {count} more times]")
        out.append(line)
        prev_key, count = key, 0
    if count:
        out.append(f"    [previous line repeated {count} more times]")
    return out


def shrink(text: str, max_chars: int = 6000, tail_lines: int = 60, window: int = 15) -> str:
    lines = collapse_repeats((text or "").splitlines())
    if sum(len(x) + 1 for x in lines) <= max_chars:
        return "\n".join(lines)
    keep: set[int] = set(range(max(0, len(lines) - tail_lines), len(lines)))
    for i, line in enumerate(lines):
        if _ERR.search(line):
            keep.update(range(max(0, i - window), min(len(lines), i + window + 1)))
    out, last = [], -1
    for i in sorted(keep):
        if i != last + 1:
            out.append(f"    [... {i - last - 1} lines omitted ...]")
        out.append(lines[i])
        last = i
    text = "\n".join(out)
    if len(text) > max_chars:  # keep the end, where failures usually are
        text = "[... truncated ...]\n" + text[-max_chars:]
    return text
