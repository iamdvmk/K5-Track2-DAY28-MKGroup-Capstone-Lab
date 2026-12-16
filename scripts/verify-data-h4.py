"""Read-only H4 check. Run inside the pipeline container after the H3 DAG."""
import json
import os
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

import httpx
from tokenizers import Tokenizer

QUESTION = "Ai được phê duyệt hạn mức tín dụng?"
COLLECTION = "/collections/docs"
# Expected access from the contract, independent of the consumer implementation.
EXPECTED_ROLES = {
    "viewer": ["viewer"],
    "research": ["viewer"],
    "analyst": ["viewer", "analyst"],
    "admin": ["viewer", "analyst", "admin"],
}


def check():
    corpus = {
        row["id"]: row
        for path in Path("/app/docs").glob("DOC-*.json")
        for row in [json.loads(path.read_text(encoding="utf-8"))]
    }
    assert len(corpus) >= 40
    tok = Tokenizer.from_file(os.environ["TOKENIZER_PATH"])
    with (
        httpx.Client(base_url=os.environ["QDRANT_URL"],
                     headers={"api-key": os.environ["QDRANT_API_KEY"]}, timeout=30) as q,
        httpx.Client(base_url=os.environ["LITELLM_BASE_URL"],
                     headers={"Authorization": "Bearer " + os.environ["PIPELINE_LLM_KEY"]},
                     timeout=90) as llm,
        httpx.Client(base_url="http://127.0.0.1:8000", timeout=30) as pipeline,
    ):
        def get(client, path, **kw):
            return client.get(path, **kw).raise_for_status().json()

        def query(path, **payload):
            return q.post(COLLECTION + path, json=payload).raise_for_status().json()["result"]

        def scan(filters=None):
            points = []
            payload = {"limit": 128, "with_payload": True, "with_vector": False}
            if filters is not None:
                payload["filter"] = filters
            while True:
                page = query("/points/scroll", **payload)
                points.extend(page["points"])
                offset = page["next_page_offset"]
                if offset is None:
                    return points
                payload["offset"] = offset

        def eq(key, value):
            return {"key": key, "match": {"value": value}}

        def role_filter(role):
            return {"key": "min_role", "match": {"any": EXPECTED_ROLES[role]}}

        collection = get(q, COLLECTION)["result"]
        vectors = collection["config"]["params"]["vectors"]
        assert vectors["size"] == 384 and vectors["distance"].lower() == "cosine"
        assert {"doc_id", "min_role", "category"} <= collection["payload_schema"].keys()
        points = scan()
        assert {p["payload"]["doc_id"] for p in points} == set(corpus)
        chunk_counts = Counter()
        max_tokens = 0
        for point in points:
            row = point["payload"]
            doc_id, i = row["doc_id"], row["chunk_index"]
            assert row["min_role"] == corpus[doc_id]["min_role"]
            assert row["category"] == corpus[doc_id]["category"]
            assert point["id"] == str(uuid5(NAMESPACE_URL, f"{doc_id}#{i}" if i else doc_id))
            max_tokens = max(max_tokens, len(tok.encode(row["content"]).ids))
            chunk_counts[doc_id] += 1
        assert 0 < max_tokens <= 128

        encoded = llm.post("/v1/embeddings", json={"model": "embed", "input": [QUESTION]})
        vector = encoded.raise_for_status().json()["data"][0]["embedding"]
        assert len(vector) == 384
        checks = {}
        for role in ("viewer", "research", "analyst", "admin"):
            allowed = set(EXPECTED_ROLES[role])
            visible = {p["payload"]["doc_id"] for p in scan({"must": [role_filter(role)]})}
            assert visible == {doc_id for doc_id, doc in corpus.items() if doc["min_role"] in allowed}
            for doc_id in ("DOC-CREDIT-05", "DOC-PRIVACY-05"):
                found = scan({"must": [role_filter(role), eq("doc_id", doc_id)]})
                assert len(found) == (chunk_counts[doc_id] if doc_id in visible else 0)
            ranked = query("/points/query", query=vector, limit=12, with_payload=True,
                           filter={"must": [role_filter(role), eq("category", "credit")]})["points"]
            assert ranked and all(x["payload"]["min_role"] in allowed for x in ranked)
            hits = list(dict.fromkeys(x["payload"]["doc_id"] for x in ranked))
            assert {"DOC-CREDIT-01", "DOC-CREDIT-03"} & set(hits)
            checks[role] = {"visible_docs": len(visible), "credit_doc_ids": hits[:4],
                            "lookup_analyst_doc": "DOC-CREDIT-05" in visible,
                            "lookup_admin_doc": "DOC-PRIVACY-05" in visible}

        auth = {"Authorization": "Bearer " + os.environ["PIPELINE_TOKEN"]}
        assert get(pipeline, "/health") == {"status": "ok"}
        metrics = pipeline.get("/metrics").raise_for_status().text
        assert "day28_pipeline_gold_version" in metrics
        assert "day28_pipeline_bronze_last_run_seconds" in metrics
        assert 'day28_pipeline_steps_total{outcome="success",step="docs_embed"}' in metrics
        assert pipeline.get("/publication").status_code == 401
        publication = get(pipeline, "/publication", headers=auth)
        account = get(pipeline, "/facts/C-1001", headers=auth)
        assert account["account_id"] == "C-1001"
        assert account["gold_version"] == publication["gold_version"]
        regional = get(pipeline, "/gold/region_summary", headers=auth)
        assert regional["rows"] and regional["gold_version"] == publication["gold_version"]
        tables = {x["name"]: x["rows"] for x in get(pipeline, "/tables", headers=auth)["tables"]}
        assert tables["silver/documents"] == len(corpus)
        assert tables["gold/account_facts"] == sum(x["accounts"] for x in regional["rows"])
        recent = get(pipeline, "/lineage/events?limit=40", headers=auth)["events"]
        stages = {x["job"]["name"] for x in recent if x["eventType"] == "COMPLETE"}
        assert {"docs_bronze", "docs_silver", "docs_contract", "docs_embed"} <= stages
    return {
        "verified_at_utc": datetime.now(timezone.utc).isoformat(),
        "documents": len(corpus), "chunks": len(points), "max_chunk_tokens": max_tokens,
        "vector_dimensions": len(vector), "roles": checks,
        "data_api": {"unauthenticated_status": 401, "gold_version": publication["gold_version"],
                     "gold_accounts": tables["gold/account_facts"], "sample_fact": "C-1001",
                     "health_and_metrics": "pass", "document_lineage": "pass"},
        "scope": "Airflow, Data API, LiteLLM and Qdrant only; not MCP/agent end-to-end",
    }


if __name__ == "__main__":
    print(json.dumps(check(), ensure_ascii=False, indent=2))
