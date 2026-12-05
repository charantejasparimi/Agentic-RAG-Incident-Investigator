#!/usr/bin/env python3
"""Create ONE Grafana alert rule (+ an 'investigator' folder) through the HTTP API. Test Grafana only.

Needs a token whose service account is an Editor. It checks permissions first, only creates things
that do not exist yet, and never edits or deletes anything.
  python apply_rule.py http://127.0.0.1:13000 <token> [--dry-run]     (13000 = SSH tunnel to the test server)
"""
import json
import sys
import urllib.error
import urllib.request

base, token = sys.argv[1].rstrip("/"), sys.argv[2]
dry = "--dry-run" in sys.argv
LOKI_UID = "f7b57aee-8aec-4a38-a668-ebb016c032e1"  # test Grafana's Loki datasource
TITLE = "backend-dev Redis connection errors"


def call(method, path, body=None):
    req = urllib.request.Request(base + path, method=method, data=json.dumps(body).encode() if body else None,
                                 headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.load(r)


perms = call("GET", "/api/access-control/user/permissions")
missing = [p for p in ("folders:create", "alert.rules:create") if p not in perms]
if missing and not dry:
    sys.exit(f"token lacks {missing}: make the service account an Editor first")

folders = call("GET", "/api/folders")
folder = next((f for f in folders if f["title"] == "investigator"), None)
rule = {
    "title": TITLE, "ruleGroup": "backend-dev", "orgID": 1, "for": "5m", "condition": "C",
    "noDataState": "OK", "execErrState": "Error",
    "labels": {"service": "backend-dev", "container": "backend-dev", "severity": "warning"},
    "annotations": {"summary": "backend-dev logs 'Redis connection error' repeatedly (more than 20 in 5 minutes)"},
    "data": [
        {"refId": "A", "datasourceUid": LOKI_UID, "queryType": "instant",
         "relativeTimeRange": {"from": 300, "to": 0},
         "model": {"refId": "A", "queryType": "instant", "editorMode": "code",
                   "expr": 'sum(count_over_time({container="backend-dev"} |= "Redis connection error" [5m]))'}},
        {"refId": "C", "datasourceUid": "__expr__", "relativeTimeRange": {"from": 0, "to": 0},
         "model": {"refId": "C", "type": "threshold", "expression": "A",
                   "conditions": [{"evaluator": {"type": "gt", "params": [20]}}]}},
    ],
}
print("folder:", folder["uid"] if folder else "(will be created)")
print("rule:", json.dumps(rule)[:200], "...")
if dry:
    sys.exit("dry run: nothing sent")
if not folder:
    folder = call("POST", "/api/folders", {"title": "investigator"})
group = "backend-dev"
path = f"/api/ruler/grafana/api/v1/rules/{folder['title']}"
try:
    current = call("GET", path)  # {group: [...]} for this folder only
except urllib.error.HTTPError as e:
    if e.code != 404:  # Grafana answers 404 for a folder with no rules yet
        raise
    current = {}
if any(r["grafana_alert"]["title"] == TITLE for rules in current.values() for r in rules) or group in current:
    sys.exit("rule/group already exists in the investigator folder; leaving it unchanged")
body = {"name": group, "interval": "1m", "rules": [{
    "grafana_alert": {"title": TITLE, "condition": rule["condition"], "data": rule["data"],
                      "no_data_state": rule["noDataState"], "exec_err_state": rule["execErrState"]},
    "for": rule["for"], "labels": rule["labels"], "annotations": rule["annotations"]}]}
print("created:", call("POST", path, body))
