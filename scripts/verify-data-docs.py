"""Smoke test H4 contract using isolated policy fixtures, not Thành's H3 corpus.

Pipe into Python inside the dedicated test pipeline container only.
"""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import httpx
from tokenizers import Tokenizer

from documents import chunks, docs_bronze, docs_contract, docs_embed, docs_silver
from storage import Lake


def main():
    tok=Tokenizer.from_file(os.environ["TOKENIZER_PATH"])
    text="Quy trình thẩm định hạn mức tín dụng yêu cầu tra cứu giao dịch đã thanh toán. "*60
    pieces=chunks(tok,text)
    assert len(pieces)>1 and max(len(tok.encode(x).ids) for x in pieces)<=128
    print("Long Vietnamese input: all",len(pieces),"chunks <=128 tokens")
    with TemporaryDirectory(prefix="day28-h3-test-") as loc:
        os.environ["DOCS_DIR"]=loc
        a=Path(loc)/"DOC-CREDIT-91.json"
        b=Path(loc)/"DOC-OPS-91.json"
        a.write_text(json.dumps({"id":"DOC-CREDIT-91","title":"Phê duyệt tín dụng",
             "category":"credit","min_role":"viewer","content":"Trưởng bộ phận tín dụng được phê duyệt yêu cầu nâng hạn mức tín dụng sau khi thẩm định."},ensure_ascii=False),encoding="utf-8")
        b.write_text(json.dumps({"id":"DOC-OPS-91","title":"Quy trình nội bộ",
             "category":"ops","min_role":"analyst","content":"Hướng dẫn vận hành kho nội bộ và kiểm kê theo khu vực."},ensure_ascii=False),encoding="utf-8")
        lake=Lake()
        # Use dedicated Qdrant project (the fixed name 'docs' is shared by real MCP).
        def one():
            run=uuid4().hex
            docs_bronze(lake,run,None)
            docs_silver(lake,run,None)
            assert docs_contract(lake,run,None)["checks"]>=6
            return docs_embed(lake,run,None)
        assert one()["rowCount"]==2
        assert one()["changed"] is False
        with httpx.Client(timeout=60) as c:
            r=c.post(os.environ["LITELLM_BASE_URL"]+"/v1/embeddings",
                     headers={"Authorization":"Bearer "+os.environ["PIPELINE_LLM_KEY"]},
                     json={"model":"embed","input":["Ai được phê duyệt hạn mức tín dụng?"]})
            r.raise_for_status()
            vec=r.json()["data"][0]["embedding"]
            assert len(vec)==384
            headers={"api-key":os.environ["QDRANT_API_KEY"]}
            url=os.environ["QDRANT_URL"]+"/collections/docs/"
            r=c.post(url+"points/query",headers=headers,json={"query":vec,"limit":3,"with_payload":True,
                "filter":{"must":[{"key":"min_role","match":{"value":"viewer"}}]}})
            r.raise_for_status()
            hits=r.json()["result"]["points"]
            assert [x["payload"]["doc_id"] for x in hits]==["DOC-CREDIT-91"]
            print("Real LiteLLM embed 384d → Qdrant filtered credit answer; analyst-only doc excluded")
            b.unlink()
            assert one()["rowCount"]==1
            r=c.post(url+"points/count",headers=headers,json={"exact":True})
            r.raise_for_status()
            assert r.json()["result"]["count"]==1
            print("Removed policy removed from collection; replays unchanged")


if __name__=="__main__":
    main()
