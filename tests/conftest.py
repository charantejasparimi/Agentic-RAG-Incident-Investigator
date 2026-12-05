import os
import shutil
from pathlib import Path

import pytest

os.environ.setdefault("INVESTIGATOR_ENV_FILE", "/nonexistent")  # never read a developer's .env in tests

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def settings(tmp_path):
    from investigator.config import Settings

    kb = tmp_path / "kb"
    shutil.copytree(ROOT / "kb", kb)
    return Settings(store_url="sqlite://:memory:", kb_dir=kb, task_mode="sync")


@pytest.fixture
def rt(settings):
    from investigator.runtime import build_runtime

    return build_runtime(settings)
