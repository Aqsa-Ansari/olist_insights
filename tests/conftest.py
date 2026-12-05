import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("OPENAI_API_KEY", "sk-test-not-real")

import pytest  # noqa: E402

from app import config, state  # noqa: E402
from scripts.make_synthetic_db import build  # noqa: E402


@pytest.fixture(scope="session")
def synth_db(tmp_path_factory):
    p = tmp_path_factory.mktemp("db") / "synth.db"
    build(p)
    return p


@pytest.fixture(autouse=True)
def use_synth(synth_db, monkeypatch, tmp_path):
    monkeypatch.setattr(config, "DB_PATH", synth_db)
    monkeypatch.setattr(config, "HISTORY_DB_PATH", tmp_path / "hist.db")
    monkeypatch.setattr(config, "TRACE_PATH", tmp_path / "trace.log")
    state.reset("")
    yield
