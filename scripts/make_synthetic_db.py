"""Create a small, fake, Olist-shaped database (same tables/columns as the real one).

Used by the automated tests and for trying the app before you load the real data:
    python scripts/make_synthetic_db.py --out data/demo.db
    (then set OLIST_DB_PATH=data/demo.db)
"""
from __future__ import annotations

import argparse
import random
import sqlite3
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import config  # noqa: E402

STATES = ["SP", "RJ", "MG", "RS", "PR", "SC", "BA", "DF", "GO", "PE", "CE", "ES"]
CITIES = {"SP": ["sao paulo", "campinas"], "RJ": ["rio de janeiro", "niteroi"], "MG": ["belo horizonte"],
          "RS": ["porto alegre"], "PR": ["curitiba"], "SC": ["florianopolis"], "BA": ["salvador"],
          "DF": ["brasilia"], "GO": ["goiania"], "PE": ["recife"], "CE": ["fortaleza"], "ES": ["vitoria"]}
CATS = [("beleza_saude", "health_beauty"), ("cama_mesa_banho", "bed_bath_table"),
        ("esporte_lazer", "sports_leisure"), ("informatica_acessorios", "computers_accessories"),
        ("moveis_decoracao", "furniture_decor"), ("utilidades_domesticas", "housewares"),
        ("relogios_presentes", "watches_gifts"), ("telefonia", "telephony"),
        ("brinquedos", "toys"), ("automotivo", "auto")]
STATUSES = ["delivered"] * 18 + ["shipped", "canceled", "processing", "invoiced"]
PAY = ["credit_card"] * 6 + ["boleto"] * 2 + ["voucher", "debit_card"]


def fmt(d: datetime | None) -> str | None:
    return d.strftime("%Y-%m-%d %H:%M:%S") if d else None


def build(path: Path, n_orders: int = 600, seed: int = 7) -> None:
    rnd = random.Random(seed)
    if path.exists():
        path.unlink()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    T = config.TABLE_COLUMNS
    for t, cols in T.items():
        conn.execute(f'CREATE TABLE "{t}" ({", ".join(chr(34)+c+chr(34) for c in cols)})')

    conn.executemany("INSERT INTO product_category_name_translation VALUES (?,?)", CATS)
    sellers = []
    for i in range(25):
        st = rnd.choice(STATES)
        sellers.append((f"seller{i:03d}", f"{rnd.randint(1000, 99999):05d}", rnd.choice(CITIES[st]), st))
    conn.executemany("INSERT INTO sellers VALUES (?,?,?,?)", sellers)
    products = []
    for i in range(80):
        cat = rnd.choice(CATS)[0] if rnd.random() > 0.03 else None
        products.append((f"prod{i:04d}", cat, rnd.randint(20, 60), rnd.randint(100, 2000), rnd.randint(1, 6),
                         rnd.randint(100, 5000), rnd.randint(10, 60), rnd.randint(5, 40), rnd.randint(10, 40)))
    conn.executemany("INSERT INTO products VALUES (?,?,?,?,?,?,?,?,?)", products)

    customers, orders, items, pays, reviews = [], [], [], [], []
    start = datetime(2017, 1, 1)
    for i in range(n_orders):
        st = rnd.choice(STATES)
        cid, uid = f"cust{i:05d}", f"uniq{(i % int(n_orders * 0.9)):05d}"
        customers.append((cid, uid, f"{rnd.randint(1000, 99999):05d}", rnd.choice(CITIES[st]), st))
        status = rnd.choice(STATUSES)
        purchase = start + timedelta(days=rnd.randint(0, 600), hours=rnd.randint(0, 23), minutes=rnd.randint(0, 59))
        approved = purchase + timedelta(hours=rnd.randint(1, 20))
        carrier = approved + timedelta(days=rnd.randint(1, 4))
        est = purchase + timedelta(days=rnd.randint(10, 30))
        delivered = carrier + timedelta(days=rnd.randint(2, 25)) if status == "delivered" else None
        orders.append((f"order{i:05d}", cid, status, fmt(purchase), fmt(approved), fmt(carrier), fmt(delivered), fmt(est)))
        for k in range(rnd.choice([1, 1, 1, 2, 3])):
            p = rnd.choice(products)
            items.append((f"order{i:05d}", k + 1, p[0], rnd.choice(sellers)[0], fmt(approved + timedelta(days=3)),
                          round(rnd.uniform(10, 400), 2), round(rnd.uniform(5, 60), 2)))
        total = round(sum(x[5] + x[6] for x in items if x[0] == f"order{i:05d}"), 2)
        for s in range(rnd.choice([1, 1, 1, 2])):
            pays.append((f"order{i:05d}", s + 1, rnd.choice(PAY), rnd.randint(1, 10), round(total / (1 + s), 2)))
        if status != "canceled" or rnd.random() < 0.3:
            for r in range(rnd.choice([1, 1, 1, 1, 2])):
                reviews.append((f"rev{i:05d}{r}", f"order{i:05d}", rnd.choice([5, 5, 5, 4, 4, 3, 2, 1]),
                                None, "texto da avaliacao" if rnd.random() < 0.4 else None,
                                fmt(purchase + timedelta(days=15)), fmt(purchase + timedelta(days=17))))
    geo = []
    for _ in range(300):
        st = rnd.choice(STATES)
        geo.append((f"{rnd.randint(1000, 99999):05d}", round(rnd.uniform(-33, 3), 6),
                    round(rnd.uniform(-60, -35), 6), rnd.choice(CITIES[st]), st))
    conn.executemany("INSERT INTO customers VALUES (?,?,?,?,?)", customers)
    conn.executemany("INSERT INTO orders VALUES (?,?,?,?,?,?,?,?)", orders)
    conn.executemany("INSERT INTO order_items VALUES (?,?,?,?,?,?,?)", items)
    conn.executemany("INSERT INTO order_payments VALUES (?,?,?,?,?)", pays)
    conn.executemany("INSERT INTO order_reviews VALUES (?,?,?,?,?,?,?)", reviews)
    conn.executemany("INSERT INTO geolocation VALUES (?,?,?,?,?)", geo)
    conn.commit()
    conn.close()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(config.DATA_DIR / "demo.db"))
    ap.add_argument("--orders", type=int, default=600)
    a = ap.parse_args()
    build(Path(a.out), a.orders)
    print("Synthetic database written to", a.out)
