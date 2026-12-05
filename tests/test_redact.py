from investigator.redact import Redactor

SECRETS = {
    "url": "postgresql://app:hunter2pass@db:5432/x",
    "kv": "POSTGRES_PASSWORD=Sup3rS3cret!",
    "jwt": "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.dozjgNryP4J3jVmNHl0w5N_XgL0n3I9PlFUP0THsR8U",
    "gh": "ghp_" + "a1" * 18,
    "aws": "AKIAIOSFODNN7EXAMPLE",
    "groq": "gsk_" + "Z9" * 15,
    "ip": "15.207.1.60",
    "email": "ops@example.com",
    "ec2": "ec2-15-207-1-60.ap-south-1.compute.amazonaws.com",
    "key": "-----BEGIN RSA PRIVATE KEY-----\nMIIEow\n-----END RSA PRIVATE KEY-----",
}


def test_every_secret_removed():
    r = Redactor()
    text = "\n".join(f"{k}: {v}" for k, v in SECRETS.items())
    out = r.redact(text)
    for k, v in SECRETS.items():
        core = v.split("@")[0].split("//")[-1] if k == "url" else v.split("=")[-1]
        assert core not in out, (k, out)


def test_keeps_diagnostic_values():
    r = Redactor()
    s = "listening on 0.0.0.0:8000 127.0.0.1 commit 4f1c2ab sha256:" + "ab" * 32 + " KeyError: 'DATABASE_URL'"
    assert r.redact(s) == s


def test_consistent_and_idempotent():
    r = Redactor()
    out = r.redact("from 10.1.2.3 to 10.1.2.4 then 10.1.2.3 again")
    assert out == "from <IP_1> to <IP_2> then <IP_1> again"
    assert r.redact(out) == out


def test_password_mention_not_redacted():
    r = Redactor()
    assert "not set" in r.redact("POSTGRES_PASSWORD: not set")
    assert 'password authentication failed for user "orders"' in r.redact('FATAL:  password authentication failed for user "orders"')


def test_dotenv_inline_comments(tmp_path, monkeypatch):
    from investigator.config import Settings

    env = tmp_path / ".env"
    env.write_text('LLM_PROVIDER=fake   # comment\nCONTAINER_ALLOWLIST=  # names\nJENKINS_JOB_ALLOWLIST="a,b" # x\n')
    for k in ("LLM_PROVIDER", "CONTAINER_ALLOWLIST", "JENKINS_JOB_ALLOWLIST"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("INVESTIGATOR_ENV_FILE", str(env))
    s = Settings.from_env()
    assert s.llm_provider == "fake" and s.container_allowlist == [] and s.jenkins_job_allowlist == ["a", "b"]
