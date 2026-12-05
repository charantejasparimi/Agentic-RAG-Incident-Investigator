"""Wire the nodes into a LangGraph StateGraph. The only module that imports langgraph."""
from __future__ import annotations

from functools import partial

from langgraph.graph import END, StateGraph

from . import nodes
from .guard import guard
from .state import Deps, InvestigationState, tokens_used


def route_after_grade(state: InvestigationState) -> str:
    """Pure routing function: 'write_report' or 'refine'."""
    g = state["grade"]
    b = state["budget"]
    if g.decision == "conclude":
        return "write_report"
    if state.get("iteration", 0) + 1 >= b.max_iterations:
        return "write_report"
    if len(state.get("tool_calls", [])) >= b.max_tool_calls or tokens_used(state) >= b.max_tokens:
        return "write_report"
    if state.get("new_evidence", 0) == 0 and state.get("iteration", 0) > 0:
        return "write_report"  # nothing new to look at
    return "refine"


def guard_node(state: InvestigationState, deps: Deps) -> dict:
    rep, notes = guard(state["report"], state.get("evidence", []), state.get("kb_hits", []))
    deps.emit("guard", {"category": rep.category.value, "confidence": rep.confidence, "notes": notes})
    return {"report": rep, "trace": [{"node": "guard", "notes": notes, "category": rep.category.value, "confidence": rep.confidence}]}


def build_graph(deps: Deps):
    g = StateGraph(InvestigationState)
    for name, fn in [("triage", nodes.triage), ("retrieve", nodes.retrieve), ("plan_tools", nodes.plan_tools),
                     ("run_tools", nodes.run_tools), ("grade", nodes.grade), ("refine", nodes.refine),
                     ("write_report", nodes.write_report), ("guard", guard_node)]:
        g.add_node(name, partial(fn, deps=deps))
    g.set_entry_point("triage")
    g.add_edge("triage", "retrieve")
    g.add_edge("retrieve", "plan_tools")
    g.add_edge("plan_tools", "run_tools")
    g.add_edge("run_tools", "grade")
    g.add_conditional_edges("grade", route_after_grade, {"write_report": "write_report", "refine": "refine"})
    g.add_edge("refine", "plan_tools")
    g.add_edge("write_report", "guard")
    g.add_edge("guard", END)
    return g.compile()


def mermaid() -> str:
    from ..llm.fake import FakeLLM

    return build_graph(Deps(llm=FakeLLM(), retriever=None, tools=None, redactor=None)).get_graph().draw_mermaid()
