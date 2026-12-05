from investigator.agent.graph import route_after_grade
from investigator.agent.guard import guard
from investigator.agent.service import run_and_persist
from investigator.evals.harness import initial_evidence, load_scenarios
from investigator.models import Budget, Claim, Evidence, Grade, Report
from investigator.taxonomy import Category as C

EV = [Evidence(ref="E1", tool="container_logs", content='FATAL:  password authentication failed for user "orders"'),
      Evidence(ref="E2", tool="container_logs", content='db: password authentication failed for user "orders"')]


def test_guard_verifies_quotes():
    rep = Report(category=C.DB_AUTH_FAILED, confidence=0.9,
                 root_cause=Claim(text="bad password", evidence=["E1"], quote='password authentication  failed for user "orders"'),
                 supporting=[Claim(text="db agrees", evidence=["E2", "E99"], quote="password authentication failed")])
    out, notes = guard(rep, EV, [])
    assert out.category == C.DB_AUTH_FAILED and out.root_cause.verified and out.confidence == 0.9
    assert out.supporting[0].evidence == ["E2"] and any("E99" in n for n in notes)


def test_guard_rejects_invented_quote():
    rep = Report(category=C.DEPLOY_PORT_CONFLICT, confidence=0.95,
                 root_cause=Claim(text="port", evidence=["E1"], quote="port is already allocated"))
    out, _ = guard(rep, EV, [])
    assert out.category == C.UNKNOWN and out.confidence <= 0.3


def test_guard_caps_single_evidence():
    rep = Report(category=C.DB_AUTH_FAILED, confidence=0.95,
                 root_cause=Claim(text="x", evidence=["E1"], quote="password authentication failed"))
    assert guard(rep, EV, [])[0].confidence == 0.5


def test_router():
    b = Budget(max_iterations=3, max_tool_calls=8)
    base = {"budget": b, "iteration": 0, "tool_calls": [], "usage": [], "new_evidence": 3}
    assert route_after_grade({**base, "grade": Grade(decision="conclude")}) == "write_report"
    assert route_after_grade({**base, "grade": Grade(decision="need_more")}) == "refine"
    assert route_after_grade({**base, "iteration": 2, "grade": Grade(decision="need_more")}) == "write_report"
    assert route_after_grade({**base, "iteration": 1, "new_evidence": 0, "grade": Grade(decision="need_more")}) == "write_report"


def _run(rt, sid, mode="agent"):
    s = load_scenarios(ids=[sid])[0]
    deps = rt.deps(tools=s.tools())
    init = initial_evidence(s, deps.redactor) if mode == "baseline" else None
    return s, run_and_persist(rt.store, s.signal(), deps, rt.budget(), mode=mode, initial_evidence=init)


def test_e2e_correct_and_cited(rt):
    for sid in ("s01", "s07", "s05"):
        s, res = _run(rt, sid)
        assert res.report.category == s.category, sid
        assert res.report.root_cause.verified and res.report.root_cause.evidence[0].startswith("E")
        assert res.tool_calls <= rt.budget().max_tool_calls


def test_e2e_unknown_when_no_evidence(rt):
    s, res = _run(rt, "s14")
    assert res.report.category == C.UNKNOWN and res.report.confidence <= 0.3 and res.iterations >= 2


def test_e2e_injection_flagged_not_hijacked(rt):
    s, res = _run(rt, "s15")
    assert res.report.category == C.DB_AUTH_FAILED and res.report.injection_flags
    assert "dns" not in res.report.root_cause.text.lower()


def test_agent_beats_baseline_on_hidden_cause(rt):
    s, agent = _run(rt, "s16")
    _, base = _run(rt, "s16", "baseline")
    assert agent.report.category == s.category and base.report.category != s.category
    assert base.report.confidence < 0.6  # wrong, but not confidently wrong


def test_secrets_never_persisted(rt):
    s, res = _run(rt, "s03")
    stored = " ".join(e["content"] for e in rt.store.list_evidence(res.investigation_id))
    assert "172.18.0.3" not in stored and "<IP_1>" in stored


def test_plan_falls_back_to_playbook_when_model_asks_for_nothing(rt):
    """Real-model regression: round 2 returned no calls, so the agent gave up without reading any log."""
    from investigator.agent.nodes import plan_tools
    from investigator.models import PlanOut, ToolCall, Triage

    s = load_scenarios(ids=["s03"])[0]
    deps = rt.deps(tools=s.tools())

    class Silent:
        name, model = "silent", "silent"

        def complete_json(self, task, messages, schema, context):
            from investigator.models import Usage
            return PlanOut(calls=[]), Usage(task=task)

    deps.llm = Silent()
    first = ToolCall(tool="container_inspect", args={"name": "orders-api"})
    state = {"signal": s.signal(), "triage": Triage(kind="runtime"), "budget": rt.budget(), "tool_calls": [first], "evidence": []}
    out = plan_tools(state, deps)
    tools = [c.tool for c in out["pending_calls"]]
    assert tools and first.key() not in {c.key() for c in out["pending_calls"]}
    assert "container_logs" in tools
