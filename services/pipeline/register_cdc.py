"""Seed fixture, ensure connector configuration, and wait for its task."""
import os
import time

import httpx
from generator.generate import CAPS, fixture, load_db


def main():
    data = fixture(int(os.environ.get("DATA_SEED", "28")))
    assert all(a["credit_vnd"] <= CAPS[a["segment"]]*1_000_000 for a in data["accounts"])
    load_db(data, os.environ["SEED_DATABASE_URL"])
    cfg = {
        "connector.class": "io.debezium.connector.postgresql.PostgresConnector",
        "plugin.name": "pgoutput",
        "database.hostname": "postgres",
        "database.port": "5432",
        "database.user": "cdc",
        "database.password": os.environ["CDC_PASSWORD"],
        "database.dbname": "capstone",
        "topic.prefix": "vin",
        "slot.name": "day28_slot",
        "publication.name": "day28_publication",
        "publication.autocreate.mode": "disabled",
        "table.include.list": "crm.accounts,erp.orders,erp.credit_requests",
        "snapshot.mode": "initial",
        "tombstones.on.delete": "true",
        "time.precision.mode": "connect",
        "key.converter": "org.apache.kafka.connect.json.JsonConverter",
        "value.converter": "org.apache.kafka.connect.json.JsonConverter",
        "key.converter.schemas.enable": "false",
        "value.converter.schemas.enable": "false",
        "topic.creation.default.replication.factor": "1",
        "topic.creation.default.partitions": "1",
    }
    endpoint = os.environ.get("CONNECT_URL", "http://connect:8083") + "/connectors/day28-postgres"
    with httpx.Client(timeout=15) as http:
        for _ in range(30):
            try:
                existing = http.get(endpoint + "/config")
                if existing.status_code != 200 or any(str(existing.json().get(k)) != v for k,v in cfg.items()):
                    response = http.put(endpoint + "/config", json=cfg)
                    if response.status_code not in (200,201):
                        if response.status_code in (409, 503):
                            time.sleep(2)
                            continue
                        raise RuntimeError(f"Connector registration rejected: HTTP {response.status_code}")
                break
            except httpx.TransportError:
                time.sleep(2)
        else:
            raise RuntimeError("Connect unavailable during registration")
        for _ in range(45):
            status = http.get(endpoint + "/status")
            if status.status_code == 200:
                body = status.json()
                tasks = [t["state"] for t in body["tasks"]]
                if body["connector"]["state"] == "RUNNING" and tasks and all(t == "RUNNING" for t in tasks):
                    print("day28-postgres RUNNING; seed:", {k:len(v) for k,v in data.items()}, flush=True)
                    return
                if "FAILED" in tasks:
                    raise RuntimeError("Debezium task failed; inspect local Connect worker logs")
            time.sleep(2)
        raise RuntimeError("Debezium task did not enter RUNNING")


if __name__ == "__main__":
    main()
