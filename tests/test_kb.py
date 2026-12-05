import numpy as np

from investigator.kb.chunker import chunk_markdown
from investigator.kb.embed import HashEmbedder
from investigator.kb.retrieve import Retriever, rrf


def test_chunker_headings():
    chunks = chunk_markdown("# T\n## Symptoms\nfoo\n## Fix\nbar", "T")
    assert [c.heading for c in chunks] == ["T › Symptoms", "T › Fix"]


def test_hash_embedder():
    e = HashEmbedder()
    v = e.embed(["port is already allocated", "Bind failed: port is already allocated", "password authentication failed"])
    assert v.shape == (3, 384) and np.allclose(np.linalg.norm(v, axis=1), 1, atol=1e-5)
    assert v[0] @ v[1] > v[0] @ v[2]


def test_rrf():
    assert [i for i, _ in rrf([[1, 2, 3], [3, 1]])][:2] == [1, 3]


QUERIES = {
    "Bind for 0.0.0.0:8000 failed: port is already allocated": "port-already-allocated",
    "password authentication failed for user": "postgres-auth",
    '"OOMKilled": true exit code 137': "container-oom-killed",
    "no space left on device": "disk-full",
    "manifest unknown pull image": "image-pull",
    "ResolutionImpossible conflicting dependencies": "pip-dependency",
    "Error 111 connecting to redis 6379": "redis-unreachable",
    "SyntaxError invalid syntax after deploy": "python-syntax",
}


def test_hybrid_retrieval_top1(rt):
    hybrid = Retriever(rt.store, rt.embedder, "hybrid")
    hits = 0
    for q, expected in QUERIES.items():
        top = hybrid.search([q], k=3, kinds=["runbook"])
        assert any(expected in h.source_path for _, h in top), (q, [h.source_path for _, h in top])
        hits += expected in top[0][1].source_path
    assert hits >= len(QUERIES) - 1  # top-1 for (almost) all


def test_ingest_is_idempotent(rt, settings):
    from investigator.kb.ingest import ingest_dir

    stats = ingest_dir(rt.store, rt.embedder, settings.kb_dir)
    assert stats["updated"] == 0 and stats["documents"] >= 20
