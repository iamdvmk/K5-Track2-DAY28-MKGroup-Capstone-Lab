"""Data service implementing docs/CONTRACTS.md without modifying that file."""
import logging
import os
import secrets
from contextlib import asynccontextmanager
from threading import Lock
from uuid import NAMESPACE_URL, uuid4, uuid5

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Response
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Gauge, generate_latest
from pydantic import BaseModel, Field

from cdc import drain
from day28_common import metrics
from documents import docs_bronze, docs_silver, docs_contract, docs_embed
from storage import Lake, digest, now
from transforms import ContractFailure, contract, current, gold, manifest, open_db, publish, silver

LOG=logging.getLogger("day28.pipeline")
STEPS=Counter(metrics.PIPELINE_STEPS_TOTAL,"Data pipeline step outcomes",("step","outcome"))
VERSION=Gauge(metrics.PIPELINE_GOLD_VERSION,"Published account facts Delta version")
PUBLISHED=Gauge(metrics.PIPELINE_PUBLISHED_SECONDS,"Timestamp of last successful publication")
LAG=Gauge(metrics.PIPELINE_CDC_DELAY_SECONDS,"CDC delay at publication")
BRONZE_TS=Gauge("day28_pipeline_bronze_last_run_seconds","Unix timestamp of last successful Bronze heartbeat")
LOCK=Lock()


def expose(row):
    if row:
        VERSION.set(row["gold_version"])
        PUBLISHED.set(row["published_at"].timestamp())
        LAG.set(row["cdc_delay_seconds"])


@asynccontextmanager
async def lifespan(app):
    with open_db() as conn:
        expose(current(conn))
    yield


app=FastAPI(title="Day28 Data pipeline",lifespan=lifespan)


class StepRequest(BaseModel):
    airflow_run_id: str=Field(min_length=1,max_length=240)


def authorized(authorization: str=Header(default="")):
    wanted=os.getenv("PIPELINE_TOKEN","")
    if not wanted or not secrets.compare_digest(authorization.encode(),("Bearer "+wanted).encode()):
        raise HTTPException(401,"Invalid pipeline token",headers={"WWW-Authenticate":"Bearer"})


def bronze(lake,run,_):
    result=drain(lake)
    table=lake.table("bronze/cdc")
    version=table.version() if table else None
    last=lake.get("state/processed-bronze.json") or {}
    result["pending"]=version is not None and version!=last.get("version")
    BRONZE_TS.set(now().timestamp())
    return result


def publish_step(lake,run,_):
    result=publish(lake,run,_)
    with open_db() as conn:
        expose(current(conn))
    state=lake.get(f"runs/{run}/silver.json")
    if state:
        lake.put("state/processed-bronze.json",{"version":state["bronze_version"]})
    return result


STEPS_IMPL={"bronze":bronze,"silver":silver,"contract":lambda lake,run,_:contract(lake,run),
            "gold":gold,"publish":publish_step,"docs_bronze":docs_bronze,"docs_silver":docs_silver,
            "docs_contract":docs_contract,"docs_embed":docs_embed}
OUTPUT_NAMES={"bronze":"bronze/cdc","publish":"serving/account_features",
              "docs_bronze":"bronze/documents","docs_silver":"silver/documents"}
TABLES=["bronze/cdc","bronze/documents","silver/accounts","silver/orders","silver/credit_requests",
        "silver/documents","gold/account_facts","gold/region_summary"]


@app.get("/health")
def health():
    return {"status":"ok"}


@app.get("/metrics")
def read_metrics():
    return Response(generate_latest(),media_type=CONTENT_TYPE_LATEST)


def emit(lake,run_id,step,attempt,stage,rows=0,outputs=None):
    t=now()
    run_uuid=str(uuid5(NAMESPACE_URL,"day28:"+run_id+":"+step+":"+attempt))
    datasets=outputs or ([{"name":OUTPUT_NAMES[step],"rowCount":rows}] if step in OUTPUT_NAMES else [])
    event={"eventType":stage,"eventTime":t.isoformat().replace("+00:00","Z"),"producer":"https://github.com/iamdvmk/K5-Track2-DAY28-MKGroup-Capstone-Lab",
           "schemaURL":"https://openlineage.io/spec/2-0-2/OpenLineage.json#/$defs/RunEvent",
           "job":{"namespace":"day28","name":step},"run":{"runId":run_uuid,"facets":{}},"rowCount":rows,"inputs":[],
           "outputs":[{"namespace":"day28","facets":{},"outputFacets":{"outputStatistics":{"rowCount":d["rowCount"]}},
                       **d} for d in datasets]}
    lake.put(f"lineage/{t:%Y%m%d}/{t.strftime('%H%M%S%f')}-{attempt}-{stage}.json",event)


@app.post("/steps/{step}",dependencies=[Depends(authorized)])
def execute(step:str,request:StepRequest):
    fn=STEPS_IMPL.get(step)
    if not fn:
        raise HTTPException(404,"Unknown step")
    with LOCK:
        l=Lake()
        run=digest(request.airflow_run_id)
        attempt=uuid4().hex
        emit(l,request.airflow_run_id,step,attempt,"START")
        try:
            result=fn(l,run,request.airflow_run_id)
        except ContractFailure as exc:
            emit(l,request.airflow_run_id,step,attempt,"FAIL")
            STEPS.labels(step,"contract_failure").inc()
            raise HTTPException(422,{"message":"Data contract failed","failed":exc.failures}) from None
        except ValueError as exc:
            emit(l,request.airflow_run_id,step,attempt,"FAIL")
            STEPS.labels(step,"failure").inc()
            LOG.warning("Step %s rejected (%s)",step,type(exc).__name__)
            raise HTTPException(409,"Step precondition or input failed; check pipeline run state") from None
        except Exception as exc:
            STEPS.labels(step,"failure").inc()
            LOG.error("Step %s failed (%s)",step,type(exc).__name__)
            try:
                emit(l,request.airflow_run_id,step,attempt,"FAIL")
            except Exception:
                LOG.error("Could not write FAILED lineage for %s",step)
            raise HTTPException(502,"Pipeline dependency failed") from None
        emit(l,request.airflow_run_id,step,attempt,"COMPLETE",result.get("rowCount",0),result.get("outputs"))
        STEPS.labels(step,"success").inc()
        return result


@app.get("/publication",dependencies=[Depends(authorized)])
def publication():
    with open_db() as conn:
        data=manifest(current(conn))
    if data is None:
        raise HTTPException(404,"No Gold publication")
    return data


@app.get("/facts/{account_id}",dependencies=[Depends(authorized)])
def facts(account_id:str):
    with open_db() as conn:
        row=conn.execute("SELECT * FROM serving.account_features WHERE account_id=%s",(account_id,)).fetchone()
    if not row:
        raise HTTPException(404,"Account not in published Gold")
    return row


@app.get("/gold/region_summary",dependencies=[Depends(authorized)])
def region_summary():
    with open_db() as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        pub=current(conn)
        if pub is None:
            raise HTTPException(404,"No Gold publication")
        rows=conn.execute("""
            SELECT region,count(*) AS accounts,sum(credit_vnd)::bigint AS credit_total_vnd,
            sum(confirmed_total_vnd)::bigint AS confirmed_total_vnd
            FROM serving.account_features GROUP BY region ORDER BY region
        """).fetchall()
    return {"gold_version":pub["gold_version"],"rows":rows}


@app.get("/tables",dependencies=[Depends(authorized)])
def tables():
    lake=Lake()
    result=[]
    for name in TABLES:
        t=lake.table(name)
        if t is not None:
            result.append({"name":name,"version":t.version(),"rows":t.count()})
    return {"tables":result}


@app.get("/lineage/events",dependencies=[Depends(authorized)])
def lineage(limit:int=Query(10,ge=1,le=100)):
    lake=Lake()
    keys=sorted(lake.keys("lineage/"),reverse=True)[:limit]
    return {"events":[lake.get(k) for k in keys]}
