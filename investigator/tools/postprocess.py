"""Shrink raw tool output: keep error windows + tail, collapse repeated lines, cap size."""
from __future__ import annotations

import re

_ERR = re.compile(r"error|fatal|exception|traceback|failed|denied|refused|killed|no space|unhealthy|panic|warn", re.I)
_ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\[\d{1,3}(?:;\d{1,3})*m")  # terminal color codes (also when the ESC byte was lost)
# HTTP 4xx/5xx in a request line: "GET /x 404 3 ms", 'HTTP/1.1" 502', "status=500". Bare numbers (ports, ms) do not count.
_HTTP_ERR = re.compile(
    r"\b(?:GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS)\s+\S+\s+[45]\d\d(?!\d)(?!\.\d)"
    r"|HTTP/\d(?:\.\d)?\"?\s+[45]\d\d(?!\d)"
    r"|\bstatus(?:Code|_code)?\W{0,3}[45]\d\d(?!\d)", re.I)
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


def strip_ansi(text: str) -> str:
    return _ANSI.sub("", text or "")


def shrink(text: str, max_chars: int = 6000, tail_lines: int = 60, window: int = 15, http_window: int = 1) -> str:
    lines = collapse_repeats(strip_ansi(text).splitlines())
    if sum(len(x) + 1 for x in lines) <= max_chars:
        return "\n".join(lines)
    keep: set[int] = set(range(max(0, len(lines) - tail_lines), len(lines)))
    for i, line in enumerate(lines):
        if _ERR.search(line):
            keep.update(range(max(0, i - window), min(len(lines), i + window + 1)))
        elif _HTTP_ERR.search(line):  # narrow window: a flood of 404s must not crowd out everything else
            keep.update(range(max(0, i - http_window), min(len(lines), i + http_window + 1)))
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
