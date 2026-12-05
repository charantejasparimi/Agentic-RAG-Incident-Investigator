import json

from investigator.signals import parse_grafana, parse_jenkins


def test_jenkins():
    s = parse_jenkins({"job": "orders", "build": 7, "stage": "Deploy", "service": "orders-api"})
    assert s.kind_hint == "deploy" and s.dedupe_key == "jenkins:orders:7" and s.container == "orders-api"


def test_grafana_firing_only():
    p = json.load(open("eval/scenarios/s13_slow_endpoint/trigger.json"))
    sigs = parse_grafana(p)
    assert len(sigs) == 1 and sigs[0].kind_hint == "perf" and sigs[0].window_start < sigs[0].window_end
    p["alerts"][0]["status"] = "resolved"
    assert parse_grafana(p) == []
