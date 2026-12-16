"""Controlled policy ingest; document text is data, not instructions."""
import json
import os
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

import httpx
import pyarrow as pa
from tokenizers import Tokenizer

from storage import SCHEMAS, digest
from transforms import contract

DOC = SCHEMAS["documents"]
REV = DOC.append(pa.field("revision",pa.string()))


def docs_bronze(lake,run,_):
    base=Path(os.getenv("DOCS_DIR","/app/docs"))
    old=lake.arrow("bronze/documents",REV).to_pylist()
    seen={r["revision"] for r in old}
    new, desired=[],[]
    for file in sorted(base.glob("*.json")):
        try:
            data=json.loads(file.read_text(encoding="utf-8"))
            if not isinstance(data,dict):
                raise ValueError("object expected")
            row={f: data.get(f) if isinstance(data.get(f),str) else None for f in DOC.names}
        except (ValueError,TypeError):
            # Preserve a bad row for the contract; never publish a partial index.
            row={f:None for f in DOC.names}
        revision=digest([file.name,row])
        desired.append(revision)
        if revision not in seen:
            new.append(row|{"revision":revision})
    _,changed=lake.write("bronze/documents",new,REV,append=True)
    lake.put(f"runs/{run}/doc-input.json",{"revisions":desired})
    return {"changed":changed,"rowCount":len(new)}


def docs_silver(lake,run,_):
    state=lake.get(f"runs/{run}/doc-input.json")
    if state is None:
        raise ValueError("Run docs_bronze first")
    index={r["revision"]:r for r in lake.arrow("bronze/documents",REV).to_pylist()}
    rows=[{k:index[r][k] for k in DOC.names} for r in state["revisions"]]
    version,changed=lake.write("silver/documents",rows,DOC)
    lake.put(f"runs/{run}/docs_silver.json",{"versions":{"documents":version}})
    return {"changed":changed,"rowCount":len(rows)}


def docs_contract(lake,run,_):
    return contract(lake,run,docs=True)


def chunks(tokenizer,text,limit=128):
    # Split original text using tokenizer offsets. Count again with special
    # tokens, because WordPiece can re-tokenize at a new chunk boundary.
    offsets=tokenizer.encode(text,add_special_tokens=False).offsets
    if not offsets:
        return [text] if text.strip() else []
    out=[]
    i=0
    while i<len(offsets):
        t=min(i+limit-2,len(offsets))
        while t>i:
            start=offsets[i][0]
            end=offsets[t-1][1]
            part=text[start:end]
            if part and len(tokenizer.encode(part).ids)<=limit:
                break
            t-=1
        if t<=i:
            raise ValueError("Cannot tokenize document safely within model limit")
        out.append(part)
        i=t
    return out


def docs_embed(lake,run,_):
    state=lake.get(f"runs/{run}/docs_silver.json")
    if not state or state!=lake.get(f"runs/{run}/docs-approved.json"):
        raise ValueError("Embedding requires docs contract approval")
    v=state["versions"]["documents"]
    docs=lake.arrow("silver/documents",DOC,v).to_pylist()
    tok=Tokenizer.from_file(os.environ["TOKENIZER_PATH"])
    points=[]
    for doc in docs:
        for i,part in enumerate(chunks(tok,doc["content"])):
            ident=doc["id"] if i==0 else f'{doc["id"]}#{i}'
            payload={k:doc[k] for k in ("title","category","min_role")}
            payload.update(doc_id=doc["id"],chunk_index=i,content=part)
            points.append({"id":str(uuid5(NAMESPACE_URL,ident)),"payload":payload})
    fingerprint=digest([point["payload"] for point in points])
    wanted={p["id"] for p in points}
    with httpx.Client(base_url=os.environ["QDRANT_URL"],headers={"api-key":os.environ["QDRANT_API_KEY"]},timeout=25) as q, \
         httpx.Client(base_url=os.environ["LITELLM_BASE_URL"],headers={"Authorization":"Bearer "+os.environ["PIPELINE_LLM_KEY"]},timeout=80) as llm:
        collection=q.get("/collections/docs")
        if collection.status_code==404:
            q.put("/collections/docs",json={"vectors":{"size":384,"distance":"Cosine"}}).raise_for_status()
            collection=q.get("/collections/docs")
        collection.raise_for_status()
        result=collection.json()["result"]
        actual=result["config"]["params"]["vectors"]
        if actual.get("size")!=384 or actual.get("distance","").lower()!="cosine":
            raise ValueError("Existing docs collection must be 384/Cosine")
        for name in ("doc_id","category","min_role"):
            if name not in result.get("payload_schema",{}):
                q.put("/collections/docs/index?wait=true",json={"field_name":name,"field_schema":"keyword"}).raise_for_status()
        existing=set()
        offset=None
        while True:
            request={"limit":256,"with_payload":False,"with_vector":False}
            if offset is not None:
                request["offset"]=offset
            ans=q.post("/collections/docs/points/scroll",json=request)
            ans.raise_for_status()
            page=ans.json()["result"]
            existing.update(str(p["id"]) for p in page["points"])
            offset=page.get("next_page_offset")
            if offset is None:
                break
        previous=lake.get("state/docs-index.json") or {}
        if previous.get("fingerprint")==fingerprint and wanted==existing:
            return {"changed":False,"rowCount":len(points)}
        # Validate every embedding before changing the live collection.
        for i in range(0,len(points),16):
            batch=points[i:i+16]
            r=llm.post("/v1/embeddings",json={"model":"embed","input":[p["payload"]["content"] for p in batch]})
            r.raise_for_status()
            vectors=sorted(r.json()["data"],key=lambda x:x["index"])
            if [x["index"] for x in vectors]!=list(range(len(batch))) or any(len(v["embedding"])!=384 for v in vectors):
                raise ValueError("Embedding response has incorrect indices or dimensions")
            for p,v in zip(batch,vectors):
                p["vector"]=v["embedding"]
        for i in range(0,len(points),16):
            q.put("/collections/docs/points?wait=true",json={"points":points[i:i+16]}).raise_for_status()
        stale=sorted(existing-wanted)
        for i in range(0,len(stale),256):
            q.post("/collections/docs/points/delete?wait=true",json={"points":stale[i:i+256]}).raise_for_status()
    lake.put("state/docs-index.json",{"fingerprint":fingerprint,"count":len(points),"version":v})
    return {"changed":True,"rowCount":len(points),"outputs":[{"name":"qdrant/docs","rowCount":len(points)}]}
