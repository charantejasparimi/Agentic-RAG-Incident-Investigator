import csv

from investigator.evals.harness import load_scenarios, run_eval


def test_scenarios_load():
    sc = load_scenarios()
    assert len(sc) >= 32 and {s.split for s in sc} == {"dev", "holdout", "hard"}
    hard = [s for s in sc if s.split == "hard"]
    assert len(hard) == 15 and all(s.id >= "s18" for s in hard)
    assert any(s.category.value == "unknown" for s in hard)  # includes cases where "unknown" is the right answer


def test_eval_writes_results(settings, tmp_path):
    out = run_eval(["agent", "baseline"], settings=settings, out_root=tmp_path, ids=["s05", "s14"])
    rows = list(csv.DictReader(open(out / "results.csv")))
    assert len(rows) == 4 and {"correct", "grounded", "false_confident", "cost_usd"} <= set(rows[0])
    assert "| scenario |" in (out / "summary.md").read_text()
