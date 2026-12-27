from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import config  # noqa: E402

BENCHMARK_PATH = Path(__file__).resolve().parent / "benchmark.json"


def load_benchmark(path: str | None = None) -> list[dict]:
    return json.loads(Path(path or BENCHMARK_PATH).read_text(encoding="utf-8"))


def db_fingerprint() -> dict:
    """Cheap proof that the Olist database did not change: file size, mtime and per-table row counts."""
    p = Path(config.DB_PATH)
    st = p.stat()
    conn = sqlite3.connect(f"file:{p.resolve().as_posix()}?mode=ro", uri=True)
    try:
        counts = {t: conn.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0] for t in config.ALLOWED_TABLES}
        tables = sorted(r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'"))
    finally:
        conn.close()
    return {"size": st.st_size, "mtime_ns": st.st_mtime_ns, "counts": counts, "tables": tables}


def md_escape(text, limit: int = 300) -> str:
    t = str(text if text is not None else "").replace("\n", " ").replace("|", "\\|")
    return t if len(t) <= limit else t[: limit - 3] + "..."
