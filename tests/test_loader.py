import sqlite3
import zipfile

import pandas as pd

from app import config
from scripts.load_data import build_database


def test_loader_roundtrip_from_zip(synth_db, tmp_path):
    csv_dir = tmp_path / "csv"
    csv_dir.mkdir()
    src = sqlite3.connect(synth_db)
    inv = {v: k for k, v in config.CSV_TO_TABLE.items()}
    for table, fname in inv.items():
        pd.read_sql(f'SELECT * FROM "{table}"', src).to_csv(tmp_path / fname, index=False)
    src.close()
    with zipfile.ZipFile(csv_dir / "archive.zip", "w") as z:
        for fname in inv.values():
            z.write(tmp_path / fname, fname)
    db = tmp_path / "out.db"
    counts = build_database(csv_dir, db)
    assert counts["orders"] == 600 and counts["geolocation"] == 300
    c = sqlite3.connect(db)
    z0 = c.execute("SELECT customer_zip_code_prefix FROM customers WHERE customer_zip_code_prefix LIKE '0%' LIMIT 1").fetchone()
    assert z0 is None or len(z0[0]) == 5
    assert c.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='index'").fetchone()[0] >= 10
    c.close()
