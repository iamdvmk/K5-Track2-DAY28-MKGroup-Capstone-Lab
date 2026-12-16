"""Scheduler for the two Data workflows. No dependencies beyond Airflow stdlib."""
from datetime import datetime, timedelta, timezone
import json
import os
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from airflow import DAG
from airflow.exceptions import AirflowException, AirflowFailException
from airflow.operators.python import PythonOperator, ShortCircuitOperator

START = datetime(2026, 1, 1, tzinfo=timezone.utc)
OPTIONS = {"start_date": START, "catchup": False, "max_active_runs": 1,
           "default_args":{"retries":2,"retry_delay":timedelta(seconds=20),
                           "execution_timeout":timedelta(minutes=9)}}


def step(name, run_id, **_):
    base = os.environ["PIPELINE_URL"].rstrip("/")
    request = Request(base + "/steps/" + name, method="POST",
                      headers={"Authorization":"Bearer "+os.environ["PIPELINE_TOKEN"],
                               "Content-Type":"application/json"},
                      data=json.dumps({"airflow_run_id":run_id}).encode())
    try:
        with urlopen(request, timeout=480) as response:
            return json.load(response)
    except HTTPError as exc:
        if exc.code in (400,401,403,404,409,422):
            # Fatal business/contract error: show the failed task, no retry.
            raise AirflowFailException(f"Pipeline {name} rejected the run (HTTP {exc.code})") from None
        raise AirflowException(f"Pipeline {name} unavailable (HTTP {exc.code})") from None
    except (URLError,TimeoutError):
        raise AirflowException(f"Pipeline {name} timed out") from None


def new_data(run_id, **ctx):
    result=step("bronze",run_id,**ctx)
    # 'pending' covers a previous failure after Bronze already wrote.
    return result.get("changed",False) or result.get("pending",False)


with DAG("day28_cdc_to_gold",schedule="* * * * *",**OPTIONS) as cdc:
    bronze=ShortCircuitOperator(task_id="cdc_to_bronze",python_callable=new_data)
    silver=PythonOperator(task_id="bronze_to_silver",python_callable=step,op_kwargs={"name":"silver"})
    contract=PythonOperator(task_id="contract_check",python_callable=step,op_kwargs={"name":"contract"})
    gold=PythonOperator(task_id="silver_to_gold",python_callable=step,op_kwargs={"name":"gold"})
    publish=PythonOperator(task_id="publish",python_callable=step,op_kwargs={"name":"publish"})
    bronze >> silver >> contract >> gold >> publish

with DAG("day28_policy_to_qdrant",schedule="*/10 * * * *",**OPTIONS) as policy:
    chain=[PythonOperator(task_id=name,python_callable=step,op_kwargs={"name":name})
           for name in ("docs_bronze","docs_silver","docs_contract","docs_embed")]
    for left,right in zip(chain,chain[1:]):
        left >> right
