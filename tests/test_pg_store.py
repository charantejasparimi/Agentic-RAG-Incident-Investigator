"""Runs only when PG_TEST_DSN points at a Postgres with pgvector (e.g. docker run pgvector/pgvector:pg16)."""
import os

import pytest

pytestmark = pytest.mark.pg


@pytest.mark.skipif(not os.getenv("PG_TEST_DSN"), reason="PG_TEST_DSN not set")
def test_pg_end_to_end(settings):
    from investigator.agent.service import run_and_persist
    from investigator.evals.harness import load_scenarios
    from investigator.runtime import build_runtime

    settings.store_url = os.environ["PG_TEST_DSN"]
    rt = build_runtime(settings)
    top = rt.retriever.search(["port is already allocated"], k=3, kinds=["runbook"])
    assert "port-already-allocated" in top[0][1].source_path
    s = load_scenarios(ids=["s07"])[0]
    res = run_and_persist(rt.store, s.signal(), rt.deps(tools=s.tools()), rt.budget())
    r = rt.store.get_report(res.report_id)
    assert r["category"] == "deploy.port_conflict" and len(rt.store.list_evidence(res.investigation_id)) >= 3
    iid, created = rt.store.create_incident("jenkins", "pg-test-dedupe", "t", {}, {})
    assert rt.store.create_incident("jenkins", "pg-test-dedupe", "t", {}, {}) == (iid, False)
