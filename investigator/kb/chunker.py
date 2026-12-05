"""Heading-aware markdown chunker."""
from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass
class Chunk:
    ord: int
    heading: str
    content: str


def _words(s: str) -> int:
    return len(s.split())


def chunk_markdown(text: str, title: str = "", max_words: int = 260, overlap_words: int = 40) -> list[Chunk]:
    sections: list[tuple[str, list[str]]] = []
    heading = title
    buf: list[str] = []
    for line in text.splitlines():
        m = re.match(r"^(#{1,4})\s+(.*)", line)
        if m:
            if buf and any(x.strip() for x in buf):
                sections.append((heading, buf))
            heading = f"{title} › {m.group(2).strip()}" if title and m.group(1) != "#" else m.group(2).strip()
            buf = []
        else:
            buf.append(line)
    if buf and any(x.strip() for x in buf):
        sections.append((heading, buf))

    chunks: list[Chunk] = []
    for head, lines in sections:
        body = "\n".join(lines).strip()
        words = body.split(" ")
        if _words(body) <= max_words:
            chunks.append(Chunk(len(chunks), head, body))
            continue
        start = 0
        while start < len(words):
            piece = " ".join(words[start : start + max_words])
            chunks.append(Chunk(len(chunks), head, piece))
            start += max_words - overlap_words
    return chunks
