import pytest

from investigator.llm.base import extract_json
from investigator.llm.fake import FakeLLM
from investigator.llm.signatures import match_lines
from investigator.models import Signal, Triage
from investigator.taxonomy import Category


def test_extract_json_variants():
    assert extract_json('{"a": 1}') == {"a": 1}
    assert extract_json('Sure!\n```json\n{"a": {"b": "}"}}\n```') == {"a": {"b": "}"}}
    assert extract_json('noise {"a": [1, 2]} trailing') == {"a": [1, 2]}
    with pytest.raises(ValueError):
        extract_json("no json here")


def test_signatures():
    hits = match_lines('x\nError response from daemon: Bind for 0.0.0.0:8000 failed: port is already allocated\ny')
    assert Category.DEPLOY_PORT_CONFLICT in hits
    assert match_lines('"OOMKilled": true,')[Category.RESOURCE_OOM_KILLED]


def test_fake_is_deterministic():
    sig = Signal(source="grafana", title="Grafana alert HighLatencyP95", dedupe_key="k", kind_hint="perf")
    a = FakeLLM().complete_json("triage", [], Triage, {"signal": sig})[0]
    b = FakeLLM().complete_json("triage", [], Triage, {"signal": sig})[0]
    assert a == b and a.kind == "perf"
