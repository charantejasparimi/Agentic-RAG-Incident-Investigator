import csv

from investigator.evals.harness import load_scenarios, run_eval


def test_scenarios_load():
    sc = load_scenarios()
    assert len(sc) >= 15 and {s.split for s in sc} == {"dev", "holdout"}


def test_eval_writes_results(settings, tmp_path):
    out = run_eval(["agent", "baseline"], settings=settings, out_root=tmp_path, ids=["s05", "s14"])
    rows = list(csv.DictReader(open(out / "results.csv")))
    assert len(rows) == 4 and {"correct", "grounded", "false_confident", "cost_usd"} <= set(rows[0])
    assert "| scenario |" in (out / "summary.md").read_text()
