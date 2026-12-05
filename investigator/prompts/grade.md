Hypotheses:
{{hypotheses}}

Evidence:
{{evidence}}

For each hypothesis, list evidence ids that SUPPORT it and ids that CONTRADICT it, and give a score 0..1.
Then decide: "conclude" only if one category is supported by at least one quoted E* line and nothing important is missing; otherwise "need_more" with what is missing and up to 3 new knowledge-base queries.
You may add a new hypothesis category if the evidence points somewhere else.
Reply with JSON:
{"assessments": [{"category": "<id>", "support": ["E1"], "contradict": [], "score": 0.0}],
 "best_category": "<id or unknown>", "confidence": 0.0, "decision": "conclude|need_more",
 "missing": ["..."], "new_queries": ["..."]}
