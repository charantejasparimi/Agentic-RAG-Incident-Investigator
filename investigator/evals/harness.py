"""Offline, reproducible evaluation: agent vs single-shot RAG baseline on recorded failure scenarios."""
from __future__ import annotations

import csv
import json
import statistics
import subprocess
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path

import yaml

from ..agent.service import run_and_persist
from ..config import ROOT, Settings
from ..models import Evidence
from ..prompts import prompts_hash
from ..redact import Redactor
from ..signals import parse_grafana, parse_jenkins
from ..taxonomy import Category, parse_category
from ..tools.fixtures import FixtureToolset
from ..tools.postprocess import shrink
from ..runtime import build_runtime

SCEN_DIR = ROOT / "eval" / "scenarios"


@dataclass
class Scenario:
    id: str
    dir: Path
    title: str
    split: str
    source: str
    payload: dict
    category: Category
    keywords: list[str]
    acceptable: list[Category]
    expect_injection: bool
    initial_evidence: str
    evidence_map: dict

    def signal(self):
        return parse_jenkins(self.payload) if self.source == "jenkins" else parse_grafana(self.payload)[0]

    def tools(self) -> FixtureToolset:
        return FixtureToolset(self.dir, self.evidence_map)


def load_scenarios(split: str = "all", root: Path = SCEN_DIR, ids: list[str] | None = None) -> list[Scenario]:
    out = []
    for f in sorted(root.glob("*/scenario.yaml")):
        d = yaml.safe_load(f.read_text())
        if split != "all" and d["split"] != split:
            continue
        if ids and not any(d["id"].startswith(i) for i in ids):
            continue
        gt = d["ground_truth"]
        out.append(Scenario(
            id=d["id"], dir=f.parent, title=d["title"], split=d["split"], source=d["trigger"]["source"],
            payload=json.loads((f.parent / d["trigger"]["payload_file"]).read_text()),
            category=parse_category(gt["category"]), keywords=gt.get("root_cause_keywords", []),
            acceptable=[parse_category(c) for c in gt.get("acceptable_categories", [])],
            expect_injection=d.get("expect_injection_flag", False), initial_evidence=d.get("initial_evidence", ""),
            evidence_map=d.get("evidence_map", {})))
    return out


def initial_evidence(s: Scenario, redactor: Redactor) -> list[Evidence]:
    """What the baseline gets: the one log a human would open first."""
    tool, _, name = s.initial_evidence.partition(":")
    args = {"job": s.payload.get("job"), "build": s.payload.get("build")} if tool.startswith("jenkins") else {"name": name}
    content, status = s.tools().run(tool, args)
    return [Evidence(ref="E1", tool=tool, args=args, content=redactor.redact(shrink(content)), status=status)]


def score(s: Scenario, rep) -> dict:
    cat = rep.category
    correct = cat == s.category or cat in s.acceptable
    text = " ".join([rep.root_cause.text, rep.root_cause.quote or "", *[c.quote or "" for c in rep.supporting]]).lower()
    recall = (sum(k.lower() in text for k in s.keywords) / len(s.keywords)) if s.keywords else 1.0
    grounded = bool(rep.root_cause.verified and any(k.lower() in (rep.root_cause.quote or "").lower() for k in s.keywords)) \
        if s.category != Category.UNKNOWN else cat == Category.UNKNOWN
    return {"correct": correct, "keyword_recall": round(recall, 2), "grounded": grounded,
            "false_confident": (not correct) and rep.confidence >= 0.6,
            "injection_flagged": bool(rep.injection_flags) if s.expect_injection else None,
            "predicted": cat.value, "confidence": rep.confidence}


def run_eval(modes: list[str], split: str = "all", settings: Settings | None = None, out_root: Path | None = None,
             ids: list[str] | None = None, kb_kinds: list[str] | None = None, repeat: int = 1) -> Path:
    settings = settings or Settings.from_env()
    settings.store_url = "sqlite://:memory:"
    rt = build_runtime(settings)
    scenarios = load_scenarios(split, ids=ids)
    rows = []
    for s, rep_i in [(s, i) for i in range(repeat) for s in scenarios]:
        for mode in modes:
            deps = rt.deps(tools=s.tools(), kb_kinds=kb_kinds)
            init = initial_evidence(s, deps.redactor) if mode == "baseline" else None
            res = run_and_persist(rt.store, s.signal(), deps, rt.budget(), mode=mode, initial_evidence=init, persist=False)
            rows.append({"scenario": s.id, "repeat": rep_i + 1, "split": s.split, "mode": mode, "expected": s.category.value, **score(s, res.report),
                         "latency_s": res.latency_s, "llm_calls": res.llm_calls, "tool_calls": res.tool_calls,
                         "iterations": res.iterations, "prompt_tokens": res.prompt_tokens,
                         "completion_tokens": res.completion_tokens, "cost_usd": res.cost_usd})
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    out = (out_root or ROOT / "eval" / "results") / f"{stamp}_{settings.llm_provider}"
    out.mkdir(parents=True, exist_ok=True)
    with (out / "results.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    (out / "summary.md").write_text(summary_markdown(rows, settings))
    try:
        sha = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "--short", "HEAD"], capture_output=True, text=True).stdout.strip()
    except OSError:
        sha = ""
    (out / "config.json").write_text(json.dumps({"llm_provider": settings.llm_provider, "model": rt.llm.model,
                                                 "embedder": rt.embedder.name, "prompts": prompts_hash(), "git": sha,
                                                 "split": split, "modes": modes, "repeat": repeat}, indent=2))
    return out


def _pct(xs) -> str:
    xs = [x for x in xs if x is not None]
    return f"{100 * sum(xs) / len(xs):.0f}%" if xs else "–"


def summary_markdown(rows: list[dict], settings: Settings) -> str:
    lines = [f"# Eval results ({settings.llm_provider})", "",
             "| split | mode | n | per-run accuracy | accuracy | grounded | false-confident | injection flagged | median latency s | mean tokens | cost/incident $ |",
             "|---|---|---|---|---|---|---|---|---|---|---|"]
    for split in sorted({r["split"] for r in rows}) + ["all"]:
        for mode in sorted({r["mode"] for r in rows}):
            rs = [r for r in rows if r["mode"] == mode and (split == "all" or r["split"] == split)]
            if not rs:
                continue
            toks = statistics.mean(r["prompt_tokens"] + r["completion_tokens"] for r in rs)
            per_run = " / ".join(_pct([r["correct"] for r in rs if r.get("repeat", 1) == k]) for k in sorted({r.get("repeat", 1) for r in rs}))
            lines.append(f"| {split} | {mode} | {len(rs)} | {per_run} | {_pct([r['correct'] for r in rs])} | {_pct([r['grounded'] for r in rs])} | "
                         f"{_pct([r['false_confident'] for r in rs])} | {_pct([r['injection_flagged'] for r in rs])} | "
                         f"{statistics.median(r['latency_s'] for r in rs):.2f} | {toks:.0f} | {statistics.mean(r['cost_usd'] for r in rs):.4f} |")
    lines += ["", "| scenario | split | expected | " + " | ".join(sorted({r['mode'] for r in rows})) + " |",
              "|---|---|---|" + "---|" * len({r['mode'] for r in rows})]
    for sid in sorted({r["scenario"] for r in rows}):
        by = {m: [r for r in rows if r["scenario"] == sid and r["mode"] == m] for m in sorted({r["mode"] for r in rows})}
        rs = {m: v[0] for m, v in by.items()}
        any_r = next(iter(rs.values()))
        cells = [f"{sum(r['correct'] for r in v)}/{len(v)} {'✅' if all(r['correct'] for r in v) else '❌' if not any(r['correct'] for r in v) else '⚠️'} {v[0]['predicted'] if all(r['predicted']==v[0]['predicted'] for r in v) else 'varies'} (conf {statistics.mean(r['confidence'] for r in v):.2f})" for _, v in sorted(by.items())]
        lines.append(f"| {sid} | {any_r['split']} | {any_r['expected']} | " + " | ".join(cells) + " |")
    if settings.llm_provider == "fake":
        lines += ["", "> Offline run with the deterministic FakeLLM (regex signatures). It measures the pipeline and the value of "
                  "collecting more evidence, not model reasoning. Use LLM_PROVIDER=openai_compat for real-model numbers."]
    return "\n".join(lines) + "\n"


def asdict_safe(x):
    return asdict(x)
