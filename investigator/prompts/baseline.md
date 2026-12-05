Signal:
<signal>
{{signal}}
</signal>

Knowledge base snippets:
{{kb}}

Evidence:
{{evidence}}

In one pass, name the most likely root cause.
Write the incident report as JSON:
{"category": "<id or unknown>", "title": "<short title>", "summary": "<2-3 sentences>",
 "root_cause": {"text": "<cause>", "evidence": ["E1"], "quote": "<one log line copied exactly from the evidence>"},
 "supporting": [], "ruled_out": [],
 "fix": {"steps": ["..."], "commands": ["..."], "risk": "..."},
 "confidence": 0.0, "unknowns": ["..."]}
