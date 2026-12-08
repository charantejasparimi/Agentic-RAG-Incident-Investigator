#!/usr/bin/env python3
"""Create the investigator's Grafana alert rules (+ an 'investigator' folder) through the HTTP API. Test Grafana only.

Needs a token whose service account is an Editor. It only creates things that do not exist yet
(one rule group per rule) and never edits or deletes anything.
  python apply_rule.py http://127.0.0.1:13000 <token> [--dry-run]     (13000 = SSH tunnel to the test server)
"""
import json
import sys
import urllib.error
import urllib.request

base, token = sys.argv[1].rstrip("/"), sys.argv[2]
dry = "--dry-run" in sys.argv
LOKI_UID = "f7b57aee-8aec-4a38-a668-ebb016c032e1"  # test Grafana's Loki datasource

# Request lines look like: GET /api/v1/x <color>404<color> 3.2 ms - 40   (status wrapped in terminal color codes)
HTTP_ERR = r'(GET|POST|PUT|PATCH|DELETE) [^ ]+ (\x1b\[[0-9;]*m)?%s(\x1b\[[0-9;]*m)? [0-9.]+ ms'

RULES = [
    {"group": "backend-dev", "title": "backend-dev Redis connection errors", "threshold": 20,
     "expr": 'sum(count_over_time({container="backend-dev"} |= "Redis connection error" [5m]))',
     "summary": "backend-dev logs 'Redis connection error' repeatedly (more than 20 in 5 minutes)"},
    {"group": "backend-dev-http-5xx", "title": "backend-dev HTTP 5xx responses", "threshold": 5,
     "expr": 'sum(count_over_time({container="backend-dev"} |~ `' + HTTP_ERR % "5[0-9][0-9]" + '` [5m]))',
     "summary": "backend-dev returned more than 5 HTTP 5xx responses in 5 minutes"},
]


def call(method, path, body=None):
    req = urllib.request.Request(base + path, method=method, data=json.dumps(body).encode() if body else None,
                                 headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.load(r)


def build(r):
    return {"name": r["group"], "interval": "1m", "rules": [{
        "grafana_alert": {"title": r["title"], "condition": "C", "no_data_state": "OK", "exec_err_state": "Error", "data": [
            {"refId": "A", "datasourceUid": LOKI_UID, "queryType": "instant", "relativeTimeRange": {"from": 300, "to": 0},
             "model": {"refId": "A", "queryType": "instant", "editorMode": "code", "expr": r["expr"]}},
            {"refId": "C", "datasourceUid": "__expr__", "relativeTimeRange": {"from": 0, "to": 0},
             "model": {"refId": "C", "type": "threshold", "expression": "A",
                       "conditions": [{"evaluator": {"type": "gt", "params": [r["threshold"]]}}]}}]},
        "for": "5m", "labels": {"service": "backend-dev", "container": "backend-dev", "severity": "warning"},
        "annotations": {"summary": r["summary"]}}]}


perms = call("GET", "/api/access-control/user/permissions")
missing = [p for p in ("folders:create", "alert.rules:create") if p not in perms]
if missing and not dry:
    sys.exit(f"token lacks {missing}: make the service account an Editor first")

folder = next((f for f in call("GET", "/api/folders") if f["title"] == "investigator"), None)
print("folder:", folder["uid"] if folder else "(will be created)")
for r in RULES:
    print("rule:", r["title"], "| expr:", r["expr"][:110])
if dry:
    sys.exit("dry run: nothing sent")
if not folder:
    folder = call("POST", "/api/folders", {"title": "investigator"})
path = f"/api/ruler/grafana/api/v1/rules/{folder['title']}"  # Grafana 10.2 addresses the namespace by title
try:
    current = call("GET", path)
except urllib.error.HTTPError as e:
    if e.code != 404:  # 404 = folder has no rules yet
        raise
    current = {}
# The ruler API answers {folder: [{"name": group, "rules": [...]}, ...]}
groups = [g for gs in current.values() for g in gs]
for r in RULES:
    if any(g["name"] == r["group"] or any(x["grafana_alert"]["title"] == r["title"] for x in g["rules"]) for g in groups):
        print("exists, left unchanged:", r["title"])
        continue
    print("created:", r["title"], call("POST", path, build(r)))
