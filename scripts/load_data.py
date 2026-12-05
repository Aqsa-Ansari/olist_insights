"""Load the 9 Olist CSV files into data/olist.db (SQLite).

Usage (from the project root):
    python scripts/load_data.py              # looks for the CSVs (or the Kaggle .zip) in data/
    python scripts/load_data.py --csv-dir "C:/path/to/csvs"
"""
from __future__ import annotations

import argparse
import sqlite3
import sys
import zipfile
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import config  # noqa: E402

STR_COLS = {"customer_zip_code_prefix", "seller_zip_code_prefix", "geolocation_zip_code_prefix"}
INDEXES = [
    ("orders", "order_id"), ("orders", "customer_id"), ("orders", "order_status"),
    ("order_items", "order_id"), ("order_items", "product_id"), ("order_items", "seller_id"),
    ("order_payments", "order_id"), ("order_reviews", "order_id"),
    ("products", "product_id"), ("sellers", "seller_id"),
    ("customers", "customer_id"), ("customers", "customer_unique_id"),
    ("customers", "customer_state"), ("geolocation", "geolocation_zip_code_prefix"),
]


def _extract_zips(csv_dir: Path) -> None:
    for z in csv_dir.glob("*.zip"):
        with zipfile.ZipFile(z) as zf:
            names = [n for n in zf.namelist() if n.lower().endswith(".csv")]
            if names:
                print(f"Extracting {z.name} ...")
                for n in names:
                    target = csv_dir / Path(n).name
                    if not target.exists():
                        target.write_bytes(zf.read(n))


def build_database(csv_dir: Path, db_path: Path) -> dict[str, int]:
    _extract_zips(csv_dir)
    missing = [f for f in config.CSV_TO_TABLE if not (csv_dir / f).exists()]
    if missing:
        raise SystemExit("Missing CSV files in %s:\n  %s" % (csv_dir, "\n  ".join(missing)))

    tmp = db_path.with_suffix(".tmp")
    if tmp.exists():
        tmp.unlink()
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(tmp)
    counts: dict[str, int] = {}
    try:
        for fname, table in config.CSV_TO_TABLE.items():
            print(f"Loading {fname} -> {table} ...", flush=True)
            expected = config.TABLE_COLUMNS[table]
            first = True
            total = 0
            for chunk in pd.read_csv(csv_dir / fname, chunksize=100_000,
                                     dtype={c: str for c in STR_COLS}):
                chunk.columns = [c.strip().lstrip("\ufeff") for c in chunk.columns]
                if first:
                    absent = [c for c in expected if c not in chunk.columns]
                    if absent:
                        raise SystemExit(f"{fname} is missing expected columns: {absent}")
                chunk = chunk[expected]
                chunk.to_sql(table, conn, if_exists="replace" if first else "append", index=False)
                first = False
                total += len(chunk)
            counts[table] = total
        print("Creating indexes ...")
        for table, col in INDEXES:
            conn.execute(f'CREATE INDEX IF NOT EXISTS idx_{table}_{col} ON "{table}"("{col}")')
        conn.commit()
        conn.execute("VACUUM")
    finally:
        conn.close()
    if db_path.exists():
        db_path.unlink()
    tmp.rename(db_path)
    return counts


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv-dir", default=str(config.DATA_DIR))
    ap.add_argument("--db", default=str(config.DB_PATH))
    a = ap.parse_args()
    counts = build_database(Path(a.csv_dir), Path(a.db))
    print("\nDone. Row counts:")
    for t, n in counts.items():
        print(f"  {t:<38}{n:>10,}")
    print(f"\nDatabase written to {a.db}\nNext: python verify_setup.py")


if __name__ == "__main__":
    main()
