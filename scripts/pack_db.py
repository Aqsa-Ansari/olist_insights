"""Compress data/olist.db to data/olist.db.gz for deployment: python scripts/pack_db.py"""
import gzip
import shutil
from pathlib import Path

db = Path(__file__).resolve().parent.parent / "data" / "olist.db"
with db.open("rb") as src, gzip.open(db.with_name("olist.db.gz"), "wb") as dst:
    shutil.copyfileobj(src, dst)
print(f"Wrote {db}.gz ({db.with_name('olist.db.gz').stat().st_size / 1e6:.0f} MB; GitHub's limit is 100 MB per file)")
