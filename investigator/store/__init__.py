"""Store factory: `sqlite:///path.db`, `sqlite://:memory:` or `postgresql://...`."""
from __future__ import annotations

from ..config import ROOT


def build_store(url: str):
    if url.startswith(("postgresql://", "postgres://")):
        from .pg_store import PgStore

        return PgStore(url)
    from .sqlite_store import SqliteStore

    path = url.removeprefix("sqlite:///").removeprefix("sqlite://") or ":memory:"
    if path != ":memory:" and not path.startswith("/"):
        path = str(ROOT / path)
    return SqliteStore(path)
