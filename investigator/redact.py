"""Remove secrets and personal data from text before it is stored or sent to an LLM.

Placeholders are consistent within one Redactor instance (one investigation), so the
model can still see that two log lines mention the same IP (`<IP_1>`). Running
redact() twice gives the same output (idempotent).
"""
from __future__ import annotations

import math
import re
from collections import Counter

_PLACEHOLDER = re.compile(r"<(?:IP|EMAIL|SECRET|HOST|USER)_\d+>|<REDACTED>|<USER>")
_KEEP_IPS = {"127.0.0.1", "0.0.0.0", "255.255.255.255"}

_PRIVATE_KEY = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]+?-----END [A-Z ]*PRIVATE KEY-----")
_URL_CREDS = re.compile(r"\b([a-z][a-z0-9+.-]*://)([^:/\s@<>]+):([^@\s/]+)@", re.I)
_JWT = re.compile(r"\beyJ[\w-]{8,}\.[\w-]{8,}\.[\w-]{8,}\b")
_BEARER = re.compile(r"\b(bearer)\s+(?!<SECRET_)[A-Za-z0-9._~+/-]{8,}=*", re.I)
_TOKENS = [
    re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36,}\b"),
    re.compile(r"\bgithub_pat_\w{20,}"),
    re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}"),
    re.compile(r"\bsk-ant-[\w-]{20,}"),
    re.compile(r"\bsk-[\w-]{20,}"),
    re.compile(r"\bgsk_\w{20,}"),
    re.compile(r"\bdckr_pat_[\w-]{20,}"),
    re.compile(r"\bAIza[\w-]{35}"),
    re.compile(r"\bglsa_\w{20,}"),  # grafana service account token
]
_KV_SECRET = re.compile(
    r"\b([A-Za-z0-9_]*(?:PASSWORD|PASSWD|PWD|SECRET|TOKEN|API_?KEY|ACCESS_KEY|PRIVATE_KEY|CREDENTIALS?)[A-Za-z0-9_]*)"
    r"(\s*[=:]\s*)(\"[^\"]*\"|'[^']*'|[^\s,;]+)",
    re.I,
)
_IPV4 = re.compile(r"(?<![\d.])(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)(?![\d.])")
_IPV6 = re.compile(r"(?<![\w:])(?:[0-9a-f]{1,4}:){7}[0-9a-f]{1,4}(?![\w:])", re.I)
_CLOUD_HOST = re.compile(r"\b(?:ec2-[\d-]+\.[a-z0-9.-]+\.amazonaws\.com|[\w-]+\.compute(?:-1)?\.amazonaws\.com)\b", re.I)
_EMAIL = re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]*[a-z]{2,}\b", re.I)
_HIGH_ENTROPY = re.compile(r"(?<=[=:])\s*([A-Za-z0-9+=_-]{32,})")
_HEX = re.compile(r"^[0-9a-f]+$", re.I)


def _entropy(s: str) -> float:
    counts = Counter(s)
    n = len(s)
    return -sum(c / n * math.log2(c / n) for c in counts.values())


class Redactor:
    def __init__(self) -> None:
        self._maps: dict[str, dict[str, str]] = {}

    def _ph(self, kind: str, value: str) -> str:
        m = self._maps.setdefault(kind, {})
        if value not in m:
            m[value] = f"<{kind}_{len(m) + 1}>"
        return m[value]

    def redact(self, text: str) -> str:
        if not text:
            return text
        t = _PRIVATE_KEY.sub(lambda m: self._ph("SECRET", m.group(0)), text)
        t = _URL_CREDS.sub(lambda m: f"{m.group(1)}<USER>:<REDACTED>@" if m.group(3) != "<REDACTED>" else m.group(0), t)
        t = _JWT.sub(lambda m: self._ph("SECRET", m.group(0)), t)
        t = _BEARER.sub(lambda m: f"{m.group(1)} {self._ph('SECRET', m.group(0))}", t)
        for rx in _TOKENS:
            t = rx.sub(lambda m: self._ph("SECRET", m.group(0)), t)
        t = _KV_SECRET.sub(self._kv, t)
        t = _CLOUD_HOST.sub(lambda m: self._ph("HOST", m.group(0)), t)
        t = _EMAIL.sub(lambda m: self._ph("EMAIL", m.group(0)), t)
        t = _IPV4.sub(lambda m: m.group(0) if m.group(0) in _KEEP_IPS else self._ph("IP", m.group(0)), t)
        t = _IPV6.sub(lambda m: self._ph("IP", m.group(0)), t)
        t = _HIGH_ENTROPY.sub(self._entropy_sub, t)
        return t

    def _kv(self, m: re.Match) -> str:
        key, sep, value = m.group(1), m.group(2), m.group(3)
        bare = value.strip("\"'")
        if not bare or _PLACEHOLDER.fullmatch(bare) or bare.lower() in {"none", "null", "''", '""', "<redacted>"}:
            return m.group(0)
        # Don't treat the *mention* of a variable as a secret, e.g. "POSTGRES_PASSWORD: not set".
        if bare.lower() in {"not", "missing", "unset", "required", "empty"}:
            return m.group(0)
        return f"{key}{sep}{self._ph('SECRET', bare)}"

    def _entropy_sub(self, m: re.Match) -> str:
        v = m.group(1)
        if _HEX.match(v) or _PLACEHOLDER.search(v):
            return m.group(0)
        if not (re.search(r"\d", v) and re.search(r"[A-Za-z]", v)):
            return m.group(0)
        if _entropy(v) <= 4.0:
            return m.group(0)
        return m.group(0).replace(v, self._ph("SECRET", v))

    def redact_obj(self, obj):
        """Redact every string inside a JSON-like object."""
        if isinstance(obj, str):
            return self.redact(obj)
        if isinstance(obj, list):
            return [self.redact_obj(x) for x in obj]
        if isinstance(obj, dict):
            return {k: self.redact_obj(v) for k, v in obj.items()}
        return obj
