"""Create a stable JSON fixture, or seed an initialized Postgres database."""
import argparse
import hashlib
import json
import os
import random
from datetime import datetime, timedelta, timezone

REGIONS = ("Hà Nội", "Đông Bắc", "Tây Bắc", "Bắc Trung Bộ", "Nam Trung Bộ",
           "Tây Nguyên", "Đông Nam Bộ", "Tây Nam Bộ")
CAPS = {"sme": 400, "mid": 2000, "enterprise": 10000}


def fixture(seed):
    rng = random.Random(seed)
    day = datetime(2026, 12, 15, tzinfo=timezone.utc)
    stamp = lambda: (day - timedelta(days=rng.randrange(90), minutes=rng.randrange(1440))).isoformat()
    accounts, orders, requests = [], [], []
    for i in range(208):
        segment = rng.choice(tuple(CAPS))
        accounts.append(dict(id=f"C-{1001+i}", display_name=f"Công ty TNHH {rng.choice(('An Phú','Minh Tâm','Việt Thành','Thịnh Vượng','Hưng Phát','Bình Minh','Tân Lộc','Đại Phúc'))} {i+1:03}",
                             region=REGIONS[i % 8], segment=segment, status=rng.choice(("active","active","paused","pending")),
                             credit_vnd=rng.randint(0, CAPS[segment]) * 1_000_000, updated_at=stamp()))
    for i in range(2080):
        a = accounts[i % len(accounts)]
        orders.append(dict(id=f"O-{10001+i}", account_id=a["id"], amount_vnd=rng.randint(1, 1200)*1_000_000,
                           status=rng.choice(("draft","confirmed","paid","paid")), updated_at=stamp()))
    for i in range(312):
        a = accounts[i % len(accounts)]
        requests.append(dict(id=f"R-{100001+i}", account_id=a["id"],
                             requested_vnd=rng.randint(1, min(CAPS[a["segment"]], 5000))*1_000_000,
                             reason=rng.choice(("Mở rộng phân phối","Tăng đơn theo mùa","Dự trữ hàng quý tới")),
                             status=rng.choice(("submitted","approved","rejected")), idempotency_key=f"seed-{100001+i}", updated_at=stamp()))
    return {"accounts": accounts, "orders": orders, "credit_requests": requests}


def load_db(payload, dsn):
    import psycopg
    from psycopg import sql
    with psycopg.connect(dsn) as conn, conn.cursor() as cur:
        for name, records in payload.items():
            schema = "crm" if name == "accounts" else "erp"
            fields = tuple(records[0])
            statement = sql.SQL("INSERT INTO {} ({}) VALUES ({}) ON CONFLICT (id) DO NOTHING").format(
                sql.Identifier(schema,name), sql.SQL(",").join(map(sql.Identifier,fields)),
                sql.SQL(",").join(sql.Placeholder() for _ in fields))
            cur.executemany(statement, [tuple(row[k] for k in fields) for row in records])


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--seed", type=int, default=int(os.getenv("DATA_SEED",28)))
    p.add_argument("--load", action="store_true")
    args = p.parse_args()
    payload = fixture(args.seed)
    data = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",",":")).encode()
    if args.load:
        load_db(payload, os.getenv("SEED_DATABASE_URL", ""))
        print("counts:", {k:len(v) for k,v in payload.items()}, "sha256:", hashlib.sha256(data).hexdigest())
    else:
        import sys
        sys.stdout.buffer.write(data + b"\n")
