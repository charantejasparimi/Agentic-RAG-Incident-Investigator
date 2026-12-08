import json
import struct
import subprocess

import httpx
import pytest

from investigator.config import Settings
from investigator.tools.base import SPECS, ToolArgError, validate_call
from investigator.tools.fixtures import FixtureToolset
from investigator.tools.live import LiveToolset
from investigator.tools.postprocess import shrink


def test_arg_validation():
    with pytest.raises(ToolArgError):
        validate_call("container_logs", {"name": "../etc/passwd"}, [], [])
    with pytest.raises(ToolArgError):
        validate_call("container_logs", {"name": "api; rm -rf /"}, [], [])
    with pytest.raises(ToolArgError):
        validate_call("container_logs", {"name": "other"}, [], ["orders-api"])
    with pytest.raises(ToolArgError):
        validate_call("jenkins_console", {"job": "prod-deploy", "build": 1}, ["orders"], [])
    with pytest.raises(ToolArgError):
        validate_call("prom_query", {"promql": "x" * 501}, [], [])
    with pytest.raises(ToolArgError):
        validate_call("container_logs", {"name": "orders-api", "since_min": 100000}, [], [])
    with pytest.raises(ToolArgError):
        validate_call("rm_container", {}, [], [])
    assert validate_call("container_logs", {"name": "orders-api"}, [], ["orders-api"])["tail"] == 300


def test_registry_is_read_only():
    assert set(SPECS) == {"jenkins_console", "jenkins_build_info", "container_inspect", "container_logs",
                          "loki_query", "prom_query", "git_recent_commits", "git_show"}


def test_fixture_empty_and_escape(tmp_path):
    (tmp_path / "a.log").write_text("hello")
    fx = FixtureToolset(tmp_path, {"container_logs": {"api": "a.log"}, "git_show": "../../etc/passwd"})
    assert fx.run("container_logs", {"name": "api"}) == ("hello", "ok")
    assert fx.run("container_logs", {"name": "db"})[1] == "empty"
    with pytest.raises(ValueError):
        fx.run("git_show", {"sha": "abcdef1"})


def test_shrink_keeps_errors_and_caps():
    lines = [f"2026-12-04T10:00:{i % 60:02d}Z INFO ok {i}" for i in range(2000)]
    lines[500] = "FATAL: password authentication failed"
    out = shrink("\n".join(lines))
    assert "FATAL: password authentication failed" in out and len(out) <= 6100


def test_shrink_collapses_repeats():
    out = shrink("\n".join(["2026-12-04T10:00:01Z ERROR same"] * 50))
    assert "repeated 49 more times" in out


def test_live_adapters_only_get():
    seen = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append((req.method, req.url.path))
        if req.url.path.endswith("/consoleText"):
            return httpx.Response(200, text="line1\nERROR boom")
        if req.url.path.endswith("/json") and "containers" in req.url.path:
            return httpx.Response(200, json={"Name": "/api", "State": {"OOMKilled": True, "ExitCode": 137}, "RestartCount": 2, "HostConfig": {}})
        if req.url.path.endswith("/logs"):
            payload = b"hello from stderr\n"
            return httpx.Response(200, content=b"\x02\x00\x00\x00" + struct.pack(">I", len(payload)) + payload)
        if "query_range" in req.url.path and "loki" in str(req.url):
            return httpx.Response(200, json={"data": {"result": [{"stream": {"container": "api"}, "values": [["1", "boom"]]}]}})
        return httpx.Response(200, json={"data": {"result": [{"metric": {"route": "/orders"}, "values": [[1, "0.1"], [2, "2.5"]]}]}})

    s = Settings(jenkins_url="http://j", docker_proxy_url="http://d", loki_url="http://loki", prometheus_url="http://p")
    t = LiveToolset(s, client=httpx.Client(transport=httpx.MockTransport(handler)))
    assert "ERROR boom" in t.run("jenkins_console", {"job": "folder/orders", "build": 3, "tail_lines": 100})[0]
    assert '"OOMKilled": true' in t.run("container_inspect", {"name": "api"})[0]
    assert t.run("container_logs", {"name": "api", "since_min": 5, "tail": 10})[0] == "hello from stderr\n"
    assert "boom" in t.run("loki_query", {"logql": '{container="api"}', "minutes": 5, "limit": 10})[0]
    assert "max=2.500" in t.run("prom_query", {"promql": "x", "minutes": 5, "step_s": 15})[0]
    assert {m for m, _ in seen} == {"GET"}
    assert ("GET", "/job/folder/job/orders/3/consoleText") in seen


def test_git_tool(tmp_path):
    repo = tmp_path / "r"
    repo.mkdir()
    for cmd in (["init", "-q"], ["-c", "user.email=a@b.c", "-c", "user.name=t", "commit", "-q", "--allow-empty", "-m", "add enrichment"]):
        subprocess.run(["git", "-C", str(repo), *cmd], check=True)
    t = LiveToolset(Settings(git_repos={"app": str(repo)}))
    out, status = t.run("git_recent_commits", {"repo_key": "app", "since_hours": 24, "n": 5})
    assert status == "ok" and "add enrichment" in out
    with pytest.raises(ValueError):
        t.run("git_recent_commits", {"repo_key": "nope", "since_hours": 24, "n": 5})


def _ssh_settings(**kw):
    base = dict(docker_ssh_host="test", container_allowlist=["backend-dev"])
    base.update(kw)
    return Settings(**base)


def test_ssh_docker_requires_allowlist_and_non_prod():
    assert "container_logs" in LiveToolset(_ssh_settings()).available()
    assert "container_logs" not in LiveToolset(_ssh_settings(container_allowlist=[])).available()
    assert "container_logs" not in LiveToolset(_ssh_settings(docker_ssh_host="prod")).available()
    assert "container_logs" not in LiveToolset(_ssh_settings(docker_ssh_host="my-prod-box")).available()
    assert "container_logs" not in LiveToolset(_ssh_settings(docker_ssh_host="x; rm -rf /")).available()


def test_ssh_docker_runs_only_fixed_readonly_commands(monkeypatch):
    calls = []

    class R:
        returncode, stdout, stderr = 0, json.dumps([{"Name": "/backend-dev", "State": {"OOMKilled": False}, "HostConfig": {}}]), ""

    def fake_run(argv, **kw):
        calls.append((argv, kw))
        return R()

    monkeypatch.setattr(subprocess, "run", fake_run)
    t = LiveToolset(_ssh_settings())
    assert "backend-dev" in t.run("container_inspect", {"name": "backend-dev"})[0]
    t.run("container_logs", {"name": "backend-dev", "since_min": 30, "tail": 50})
    for argv, kw in calls:
        assert argv[0] == "ssh" and kw["shell"] is False and argv[-2] == "test"
        assert argv[-1].startswith("docker inspect ") or argv[-1].startswith("docker logs ")
    assert calls[1][0][-1] == "docker logs --timestamps --since 30m --tail 50 backend-dev"
    for bad in ("other", "backend-dev; reboot", "../x", "$(id)"):
        with pytest.raises(ValueError):
            t.run("container_logs", {"name": bad})
    assert len(calls) == 2  # rejected names never reach ssh


def test_shrink_keeps_http_errors_and_strips_color():
    esc = "\x1b"
    lines = [f"[{esc}[32mGET /api/v1/ok {esc}[32m200{esc}[0m 3.1 ms - 20" for _ in range(1)]
    lines = [f"GET /api/v1/items/{i} {esc}[32m200{esc}[0m {i % 7}.1 ms - 20" for i in range(3000)]
    lines[1200] = f"GET /api/v1/missing {esc}[33m404{esc}[0m 2.2 ms - 40"
    lines[1700] = f"POST /api/v1/pay {esc}[31m502{esc}[0m 9.9 ms - 11"
    lines[1800] = "server listening on port 5030 after 500 ms"  # bare numbers are not HTTP errors
    out = shrink("\n".join(lines))
    assert "GET /api/v1/missing 404 2.2 ms" in out and "POST /api/v1/pay 502" in out
    assert esc not in out and "[33m" not in out
    assert "port 5030" not in out or out.count("port 5030") == 0
    assert len(out) <= 6100


def test_shrink_strips_color_when_esc_byte_was_lost():
    out = shrink("GET /x [33m404[0m 1.0 ms\n" * 1, max_chars=50)
    assert "[33m" not in out and "404" in out


def test_http_error_pattern_ignores_response_size():
    from investigator.tools.postprocess import _HTTP_ERR

    assert not _HTTP_ERR.search("GET /api/v1/x 200 6.094 ms - 489")  # 489 is the response size, not a status
    assert not _HTTP_ERR.search("POST /api/v1/y 201 1.0 ms - 500")
    assert _HTTP_ERR.search("GET /api/v1/x 404 6.094 ms - 489")
    assert _HTTP_ERR.search('POST /pay HTTP/1.1" 502') and _HTTP_ERR.search("status=500")
