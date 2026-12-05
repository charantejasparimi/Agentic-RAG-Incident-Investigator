# Incident 2026-10-24: image build failed on pip install
- service: ai-worker
- category: build.dependency_conflict
- signature: `ResolutionImpossible`, conflicting dependencies fastapi / pydantic
- cause: someone pinned an old pydantic for a script.
- fix: moved the script to its own requirements file.
