"""Delta transformations, quality gates, and the single Postgres publication transaction."""
import json
import os
from datetime import datetime, timezone
from pathlib import Path

import duckdb
import psycopg
import yaml
from psycopg.rows import dict_row

from storage import BRONZE, FACTS, FACT_SCHEMA, REGION_SCHEMA, SCHEMAS, TOPICS, digest, now

SOURCE = tuple(TOPICS.values())


class ContractFailure(Exception):
    def __init__(self, failures):
        self.failures = failures


def open_db():
    return psycopg.connect(os.environ["INGEST_DATABASE_URL"],row_factory=dict_row)


def silver(lake, run, _):
    bronze = lake.arrow("bronze/cdc",BRONZE)
    versions, counts, changed = {}, {}, False
    with duckdb.connect() as db:
        db.register("events",bronze)
        for topic,name in TOPICS.items():
            # One Debezium key stays in one Kafka partition for its lifetime.
            # Use Kafka offset as primary order; wall-clock fields are not monotonic.
            records = db.execute("""
                SELECT after_json FROM (
                   SELECT op,after_json,row_number() OVER (
                       PARTITION BY key_id ORDER BY offset_id DESC, partition_id DESC
                   ) AS r FROM events WHERE topic = ?
                ) WHERE r=1 AND op<>'d' ORDER BY after_json
            """,[topic]).fetchall()
            rows = [json.loads(r[0]) for r in records]
            for row in rows:
                ts = row.get("updated_at")
                if isinstance(ts,(int,float)):
                    row["updated_at"] = datetime.fromtimestamp(ts/1000,tz=timezone.utc).isoformat()
            versions[name],different = lake.write("silver/"+name,rows,SCHEMAS[name])
            changed |= different
            counts[name] = len(rows)
    bronze_table=lake.table("bronze/cdc")
    lake.put(f"runs/{run}/silver.json",{"versions":versions,"bronze_version":bronze_table.version() if bronze_table else None})
    return {"changed":changed,"rowCount":sum(counts.values()),
            "outputs":[{"name":"silver/"+n,"rowCount":c} for n,c in counts.items()]}


def contract(lake, run, docs=False):
    if docs:
        previous = lake.get(f"runs/{run}/docs_silver.json")
        names = ("documents",)
    else:
        previous = lake.get(f"runs/{run}/silver.json")
        names = SOURCE
    if not previous:
        raise ValueError("Run the Silver step with the same airflow_run_id first")
    versions = previous["versions"]
    config = yaml.safe_load((Path(os.getenv("CONTRACT_DIR","/app/contracts"))/"data.yaml").read_text(encoding="utf-8"))
    group = "docs" if docs else "data"
    outcome = []
    cap_rows = []
    with duckdb.connect() as db:
        count = 0
        for n in names:
            table = lake.arrow("silver/"+n,SCHEMAS[n],versions[n])
            db.register(n,table)
            count += table.num_rows
        for check in config[group]:
            result = db.execute(check["sql"]).fetchone()
            if not result or not isinstance(result[0],int) or result[0]<0:
                raise RuntimeError("Invalid contract result")
            outcome.append({"name":check["name"],"violations":result[0]})
        if not docs and any(c["name"]=="accounts_credit_cap" and c["violations"] for c in outcome):
            cap_rows = db.execute("""SELECT id,segment,credit_vnd FROM accounts
                WHERE credit_vnd > CASE segment WHEN 'sme' THEN 400000000 WHEN 'mid' THEN 2000000000 WHEN 'enterprise' THEN 10000000000 END
                ORDER BY id LIMIT 500""").to_arrow_table().to_pylist()
    report = {"run":run,"versions":versions,"checks":outcome,"checked_at":now().isoformat()}
    lake.put(f"contracts/{group}/{run}.json",report)
    failures = [c for c in outcome if c["violations"]]
    if failures:
        lake.put(f"runs/{run}/{group}-approved.json",{"rejected":True})
        lake.put(f"quarantine/{group}/{run}.json",report|{"sample_rows":cap_rows,"disposition":"rejected_silver_versions"})
        raise ContractFailure(failures)
    lake.put(f"runs/{run}/{group}-approved.json",previous)
    return {"changed":False,"checks":len(outcome),"rowCount":count}


def gold(lake, run, _):
    silver_state = lake.get(f"runs/{run}/silver.json")
    approval = lake.get(f"runs/{run}/data-approved.json")
    if not silver_state or silver_state != approval:
        raise ValueError("Gold requires contract approval for this run's Silver versions")
    latest_bronze = lake.table("bronze/cdc")
    if latest_bronze and latest_bronze.version() != silver_state["bronze_version"]:
        raise ValueError("Silver is stale; rerun against current Bronze")
    with duckdb.connect() as db:
        for n,v in silver_state["versions"].items():
            db.register(n,lake.arrow("silver/"+n,SCHEMAS[n],v))
        facts = db.execute("""
          WITH sales AS (
             SELECT account_id,count(*) AS confirmed_orders,sum(amount_vnd)::BIGINT AS confirmed_total_vnd
             FROM orders WHERE status IN ('confirmed','paid') GROUP BY account_id
          ), pending AS (
             SELECT account_id,count(*) AS open_requests FROM credit_requests
             WHERE status='submitted' GROUP BY account_id
          )
          SELECT a.id AS account_id,a.display_name,a.region,a.segment,a.credit_vnd,
                 coalesce(s.confirmed_orders,0) AS confirmed_orders,
                 coalesce(s.confirmed_total_vnd,0) AS confirmed_total_vnd,
                 coalesce(p.open_requests,0) AS open_requests
          FROM accounts a LEFT JOIN sales s ON a.id=s.account_id
          LEFT JOIN pending p ON a.id=p.account_id ORDER BY a.id
        """).to_arrow_table()
        db.register("facts",facts)
        regions = db.execute("""
            SELECT region,count(*) AS accounts,sum(credit_vnd)::BIGINT AS credit_total_vnd,
                   sum(confirmed_total_vnd)::BIGINT AS confirmed_total_vnd
            FROM facts GROUP BY region ORDER BY region
        """).to_arrow_table()
    # Freeze synchronized versions in a private run marker before publishing.
    version, changed = lake.write("gold/account_facts",facts.to_pylist(),FACT_SCHEMA)
    rv, region_changed = lake.write("gold/region_summary",regions.to_pylist(),REGION_SCHEMA)
    latest = lake.arrow("bronze/cdc",BRONZE,silver_state["bronze_version"])
    valid_times = [ts for ts in latest["source_ms"].to_pylist() if ts and ts>0]
    delay = max(0,now().timestamp()-max(valid_times)/1000) if valid_times else 0.0
    lake.put(f"runs/{run}/candidate.json",{"gold_version":version,"region_version":rv,"cdc_delay_seconds":delay,"approval":approval})
    return {"changed":changed or region_changed,"gold_version":version,"rowCount":facts.num_rows,
            "outputs":[{"name":"gold/account_facts","rowCount":facts.num_rows},
                       {"name":"gold/region_summary","rowCount":regions.num_rows}]}


def manifest(row):
    if not row:
        return None
    return {"gold_version":row["gold_version"],"published_at":row["published_at"].isoformat().replace("+00:00","Z"),
            "cdc_delay_seconds":row["cdc_delay_seconds"]}


def current(conn):
    return conn.execute("SELECT gold_version,region_version,published_at,cdc_delay_seconds FROM serving.publication WHERE singleton").fetchone()


def publish(lake, run, _):
    candidate=lake.get(f"runs/{run}/candidate.json")
    active = lake.get(f"runs/{run}/data-approved.json")
    if not candidate or not active or candidate.get("approval") != active:
        raise ValueError("Publish requires the approved Gold candidate from the same run")
    latest = lake.table("bronze/cdc")
    if latest and latest.version() != active["bronze_version"]:
        raise ValueError("Gold candidate is stale; rerun against current Bronze")
    version, rv = candidate["gold_version"], candidate["region_version"]
    facts = lake.arrow("gold/account_facts",FACT_SCHEMA,version).to_pylist()
    with open_db() as conn:
        conn.execute("SELECT pg_advisory_xact_lock(2803001)")
        old = current(conn)
        if old and old["gold_version"] > version:
            raise ValueError("Refusing to republish an older Gold version")
        changed = old is None or old["gold_version"] != version or old["region_version"] != rv
        if changed:
            # DELETE + insert in one transaction gives readers all old or all new,
            # and makes customers missing from the new snapshot disappear.
            conn.execute("DELETE FROM serving.account_features")
            with conn.cursor() as cur:
                cur.executemany("""
                   INSERT INTO serving.account_features
                   (account_id,display_name,region,segment,credit_vnd,confirmed_orders,
                    confirmed_total_vnd,open_requests,gold_version) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)
                """,[tuple(row[k] for k in FACTS)+(version,) for row in facts])
            conn.execute("""
                INSERT INTO serving.publication(singleton,gold_version,region_version,published_at,cdc_delay_seconds)
                VALUES(true,%s,%s,clock_timestamp(),%s)
                ON CONFLICT(singleton) DO UPDATE SET gold_version=excluded.gold_version,
                   region_version=excluded.region_version,published_at=excluded.published_at,
                   cdc_delay_seconds=excluded.cdc_delay_seconds
            """,(version,rv,candidate["cdc_delay_seconds"]))
        published = manifest(current(conn))
    # S3 and Postgres do not share a transaction. SQL is authoritative; this
    # projection can be retried after a failure without reapplying the snapshot.
    lake.put("manifests/latest.json",published)
    return {"changed":changed,"rowCount":len(facts),"publication":published}
