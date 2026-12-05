Signal:
<signal>
{{signal}}
</signal>

Grading result:
{{grade}}

Knowledge base snippets:
{{kb}}

Evidence:
{{evidence}}

{{unknown_instruction}}

Write the incident report as JSON:
{"category": "<id or unknown>", "title": "<short title>", "summary": "<2-3 sentences for an on-call engineer>",
 "root_cause": {"text": "<cause>", "evidence": ["E2"], "quote": "<one log line copied exactly from E2>"},
 "supporting": [{"text": "...", "evidence": ["E3"], "quote": "<exact line>"}],
 "ruled_out": [{"text": "<hypothesis ruled out and why>", "evidence": ["E1"], "quote": null}],
 "fix": {"steps": ["..."], "commands": ["<suggested read/fix commands for a human>"], "risk": "<risk of the fix>"},
 "confidence": 0.0, "unknowns": ["<what you could not verify>"]}
