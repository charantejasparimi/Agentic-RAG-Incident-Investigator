import json

from fastapi.testclient import TestClient

from investigator.api.app import create_app
from investigator.notify import slack_escape, slack_payload
from investigator.models import Report, Signal


def client(settings, rt, token=""):
    settings.webhook_token = token
    return TestClient(create_app(settings, rt))


def test_token_required(settings, rt):
    c = client(settings, rt, token="s3cret-token")
    p = json.load(open("eval/scenarios/s07_port_conflict/trigger.json"))
    assert c.post("/webhooks/jenkins", json=p).status_code == 401
    assert c.post("/webhooks/jenkins", json=p, headers={"X-Investigator-Token": "wrong"}).status_code == 401
    r = c.post("/webhooks/jenkins", json=p, headers={"Authorization": "Bearer s3cret-token"})
    assert r.status_code == 202
    iid = r.json()["incidents"][0]["incident_id"]
    again = c.post("/webhooks/jenkins", json=p, headers={"X-Investigator-Token": "s3cret-token"})
    assert again.status_code == 200 and again.json()["incidents"][0]["duplicate"]
    inc = c.get(f"/api/incidents/{iid}").json()
    assert inc["status"] == "done" and inc["report_id"]  # sync mode; no live tools configured -> report anyway


def test_grafana_resolved_ignored(settings, rt):
    c = client(settings, rt)
    p = json.load(open("eval/scenarios/s13_slow_endpoint/trigger.json"))
    p["alerts"][0]["status"] = "resolved"
    assert c.post("/webhooks/grafana", json=p).json() == {"ignored": "no firing alerts"}


def test_scenario_ui_and_feedback(settings, rt):
    c = client(settings, rt)
    r = c.post("/api/scenarios/s11/run").json()
    assert r["category"] == r["expected"] == "app.syntax_error"
    page = c.get(f"/ui/reports/{r['report_id']}")
    assert page.status_code == 200 and "verified quote" in page.text
    assert c.get("/ui").status_code == 200
    fb = c.post(f"/api/reports/{r['report_id']}/feedback", json={"correct": True, "note": "confirmed"}).json()
    assert fb["kb_document"] and (settings.kb_dir / "incidents").exists()
    hits = rt.retriever.search(["SyntaxError expected ':' reports.py"], k=5, kinds=["incident"])
    assert any("app-syntax_error" in h.source_path or "syntax" in h.source_path for _, h in hits)


def test_slack_escaping():
    assert "<!channel>" not in slack_escape("hey <!channel> <b>")
    r = Report(title="<!here> boom")
    assert "<!here>" not in slack_payload(r, Signal(source="manual", title="t", dedupe_key="k"), "http://x")["text"]
