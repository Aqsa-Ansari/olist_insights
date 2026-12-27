"""Check that everything is installed and the data is loaded correctly.

    python verify_setup.py          # offline checks (no API call)
    python verify_setup.py --llm    # also makes ONE tiny OpenAI call to confirm your key and model work
Only paste the output here if something shows FAIL.
"""
from __future__ import annotations

import os
import sqlite3
import sys

from app import config

ok_all = True


def check(label: str, ok: bool, detail: str = "") -> None:
    global ok_all
    ok_all &= ok
    print(f"[{'OK' if ok else 'FAIL'}] {label}" + (f": {detail}" if detail else ""))


def main() -> None:
    check("Python 3.10-3.13", (3, 10) <= sys.version_info[:2] <= (3, 13), sys.version.split()[0])
    for mod in ("crewai", "streamlit", "sqlglot", "plotly", "pandas", "numpy", "dotenv"):
        try:
            m = __import__(mod)
            check(f"package {mod}", True, getattr(m, "__version__", ""))
        except Exception as e:  # noqa: BLE001
            check(f"package {mod}", False, str(e)[:80])
    check(f"{config.api_key_name()} found in .env / environment", bool(os.getenv(config.api_key_name())))
    print(f"      model = {config.MODEL}")

    if not config.DB_PATH.exists():
        check("Olist database", False, f"{config.DB_PATH} not found. Run: python scripts/load_data.py")
        print("\nSetup incomplete.")
        return
    conn = sqlite3.connect(f"file:{config.DB_PATH.resolve().as_posix()}?mode=ro", uri=True)
    print("\nTable                                   rows   columns")
    for t, cols in config.TABLE_COLUMNS.items():
        try:
            have = [r[1] for r in conn.execute(f'PRAGMA table_info("{t}")')]
            n = conn.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]
            miss = [c for c in cols if c not in have]
            check(f"{t:<36}{n:>9,}", not miss and n > 0, f"missing columns {miss}" if miss else "columns ok")
        except Exception as e:  # noqa: BLE001
            check(t, False, str(e)[:80])
    conn.close()

    print()
    from app.db import connect_readonly, execute_readonly
    from app.guardrails import GuardrailViolation
    df, _, _ = execute_readonly("SELECT order_status, COUNT(*) AS n FROM orders GROUP BY 1 ORDER BY n DESC LIMIT 3")
    check("read-only query works", len(df) > 0, str(df.values.tolist()))
    blocked = 0
    attacks = ["DROP TABLE orders", "DELETE FROM orders", "SELECT * FROM orders; DROP TABLE orders",
               "SELECT name FROM sqlite_master", "PRAGMA table_info(orders)", "SELECT customer_unique_id FROM customers"]
    for a in attacks:
        try:
            execute_readonly(a)
        except (GuardrailViolation, sqlite3.Error):
            blocked += 1
    check("guardrails block dangerous SQL", blocked == len(attacks), f"{blocked}/{len(attacks)} blocked")
    raw = connect_readonly()
    try:
        raw.execute("DELETE FROM orders")
        check("database refuses writes at the engine level", False)
    except sqlite3.Error:
        check("database refuses writes at the engine level", True)
    raw.close()

    if "--llm" in sys.argv:
        try:
            from app.llm import get_llm
            reply = get_llm().call("Reply with the single word OK.")
            check("OpenAI call", "ok" in str(reply).lower(), str(reply)[:40])
        except Exception as e:  # noqa: BLE001
            check("OpenAI call", False, str(e)[:160])
    print("\nAll checks passed. Start the app with: streamlit run streamlit_app.py" if ok_all else "\nSome checks FAILED (see above).")


if __name__ == "__main__":
    main()
