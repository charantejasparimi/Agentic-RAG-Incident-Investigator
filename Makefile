PY ?= .venv/bin/python

setup:            ## create venv and install (offline-capable)
	python3 -m venv .venv && .venv/bin/pip install -q -e ".[dev,pg,worker]"
test:             ## run the offline test suite
	$(PY) -m pytest -q
ingest:
	$(PY) -m investigator ingest
eval-offline:     ## agent vs baseline on all scenarios with the fake LLM
	LLM_PROVIDER=fake $(PY) -m investigator eval --modes agent,baseline
eval-live:        ## same with a real LLM (set LLM_* in .env)
	LLM_PROVIDER=openai_compat $(PY) -m investigator eval --modes agent,baseline
serve:
	$(PY) -m investigator serve
up:               ## core docker stack
	docker compose -f docker/compose.yml up -d --build
up-live:          ## core + demo Jenkins/Grafana/Loki/Prometheus + demo app
	docker compose -f docker/compose.yml -f docker/compose.live.yml up -d --build
scenarios:
	$(PY) eval/build_scenarios.py
.PHONY: setup test ingest eval-offline eval-live serve up up-live scenarios
