"""Hybrid retrieval: vector + keyword, fused with Reciprocal Rank Fusion."""
from __future__ import annotations

from ..models import KBHit


def rrf(rankings: list[list[int]], k: int = 60) -> list[tuple[int, float]]:
    scores: dict[int, float] = {}
    for ranking in rankings:
        for rank, item in enumerate(ranking):
            scores[item] = scores.get(item, 0.0) + 1.0 / (k + rank + 1)
    return sorted(scores.items(), key=lambda x: -x[1])


class Retriever:
    def __init__(self, store, embedder, mode: str = "hybrid") -> None:
        self.store, self.embedder, self.mode = store, embedder, mode

    def search_ids(self, query: str, k: int = 5, kinds: list[str] | None = None) -> list[tuple[int, float]]:
        lists = []
        if self.mode in ("hybrid", "vector"):
            qv = self.embedder.embed([query])[0]
            lists.append([cid for cid, _ in self.store.vector_search(qv, 20, kinds)])
        if self.mode in ("hybrid", "keyword"):
            lists.append([cid for cid, _ in self.store.keyword_search(query, 20, kinds)])
        return rrf(lists)[:k]

    def search(self, queries: list[str], k: int = 5, kinds: list[str] | None = None, start_ref: int = 1,
               exclude: set[int] | None = None, exclude_docs: set[str] | None = None) -> list[tuple[int, KBHit]]:
        """Search several queries, merge them with RRF again, return (chunk_id, KBHit) with refs K{n}."""
        exclude = exclude or set()
        per_query = [[cid for cid, _ in self.search_ids(q, k * 2, kinds)] for q in queries if q.strip()]
        fused = [(cid, s) for cid, s in rrf(per_query) if cid not in exclude][: k * 4]
        rows = self.store.get_chunks([cid for cid, _ in fused])
        hits, seen_docs = [], set(exclude_docs or ())
        for cid, score in fused:
            r = rows.get(cid)
            if not r or r["source_path"] in seen_docs:  # one chunk per document, the best one
                continue
            if len(hits) == k:
                break
            seen_docs.add(r["source_path"])
            hits.append((cid, KBHit(ref=f"K{start_ref + len(hits)}", doc_title=r["title"], kind=r["kind"],
                                    source_path=r["source_path"], text=f"{r['heading']}\n{r['content']}", score=round(score, 4))))
        return hits
