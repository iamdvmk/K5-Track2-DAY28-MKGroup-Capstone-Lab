"""Integration evidence for generated fixtures in the dedicated local test project.

Usage: DOCKER_BIN=docker python3 scripts/verify-data-local.py
Only touches synthetic records in project vin-day28-phat, never the team stack.
"""
import json
import os
import re
import subprocess
import time
from datetime import datetime,timezone

DC=[os.getenv("DOCKER_BIN","docker"),"compose","-p","vin-day28-phat"]
HELPER="""import httpx,os,sys
path,run=sys.argv[1:]
headers={"Authorization":"Bearer "+os.environ["PIPELINE_TOKEN"]}
r=httpx.request("POST" if run else "GET","http://127.0.0.1:8000"+path,headers=headers,json={"airflow_run_id":run} if run else None,timeout=45)
print(r.status_code)
print(r.text)
"""


def call(path,run=""):
    proc=subprocess.run(DC+["exec","-T","pipeline","python","-c",HELPER,path,run],
                        check=True,text=True,capture_output=True,stdin=subprocess.DEVNULL)
    status,body=proc.stdout.split("\n",1)
    return int(status),json.loads(body)


def sql(query):
    return subprocess.run(DC+["exec","-T","postgres","psql","-XAt","-v","ON_ERROR_STOP=1",
                               "-U","postgres","-d","capstone","-c",query],
                          check=True,text=True,capture_output=True,stdin=subprocess.DEVNULL).stdout.strip()


def post(step,run,status=200):
    code,body=call("/steps/"+step,run)
    if code!=status:
        raise AssertionError((step,code,body))
    return body


def table_count(name):
    code,body=call("/tables")
    assert code==200
    return next((t["rows"] for t in body["tables"] if t["name"]==name),0)


def wait_for_cdc(min_rows):
    deadline=time.monotonic()+180
    while time.monotonic()<deadline:
        post("bronze",f"smoke-drain-{time.time_ns()}")
        if table_count("bronze/cdc")>=min_rows:
            return table_count("bronze/cdc")
        time.sleep(2)
    raise AssertionError("CDC did not produce enough events")


def run_post_bronze(run, expected=200):
    post("silver",run)
    proof=post("contract",run,expected)
    if expected!=200:
        assert any(x["name"]=="accounts_credit_cap" for x in proof["detail"]["failed"])
        post("gold",run,409)
        return
    post("gold",run)
    post("publish",run)


def need(path):
    status,result=call(path)
    assert status==200, (path,status,result)
    return result


def main():
    print(datetime.now(timezone.utc).isoformat(),flush=True)
    counts=sql("SELECT (SELECT count(*) FROM crm.accounts),(SELECT count(*) FROM erp.orders),(SELECT count(*) FROM erp.credit_requests)")
    p=[int(x) for x in counts.split("|")]
    assert p[0]>=200 and p[1]>=2000 and p[2]>=300
    cdc=wait_for_cdc(sum(p))
    print("CP2 initial CDC snapshot:",counts,"bronze rows:",cdc,flush=True)
    a=sql("SELECT id FROM crm.accounts WHERE segment='sme' AND credit_vnd<399000000 ORDER BY id LIMIT 1")
    assert re.fullmatch("C-[0-9]+",a)
    stamp=str(time.time_ns())
    run_post_bronze(stamp+"-initial")
    first=need("/facts/"+a)
    version=first["gold_version"]
    before=first["credit_vnd"]
    assert sum(i["accounts"] for i in need("/gold/region_summary")["rows"])==p[0]
    try:
        t=time.monotonic()
        sql(f"UPDATE crm.accounts SET credit_vnd={before+1_000_000},updated_at=now() WHERE id='{a}'")
        cdc=wait_for_cdc(cdc+1)
        print("CP2 CDC update available in Bronze after",round(time.monotonic()-t,2),"s",flush=True)
        run_post_bronze(stamp+"-valid")
        valid=need("/facts/"+a)
        assert valid["credit_vnd"]==before+1_000_000 and valid["gold_version"]>version
        print("CP3 valid change published: gold version",valid["gold_version"],flush=True)
        sql(f"UPDATE crm.accounts SET credit_vnd=401000000,updated_at=now() WHERE id='{a}'")
        cdc=wait_for_cdc(cdc+1)
        run_post_bronze(stamp+"-invalid",422)
        assert need("/facts/"+a)==valid
        assert need("/publication")["gold_version"]==valid["gold_version"]
        print("CP3 invalid cap: HTTP 422, quarantined, Gold unchanged",flush=True)
    finally:
        sql(f"UPDATE crm.accounts SET credit_vnd={before},updated_at=now() WHERE id='{a}'")
    cdc=wait_for_cdc(cdc+1)
    run_post_bronze(stamp+"-restored")
    restored=need("/facts/"+a)
    assert restored["credit_vnd"]==before and restored["gold_version"]>valid["gold_version"]
    print("CP3 source corrected: version",restored["gold_version"],flush=True)
    # Add and delete a dedicated synthetic account, not an existing team row.
    temp_id="C-"+str(time.time_ns())
    try:
        sql(f"INSERT INTO crm.accounts (id,display_name,region,segment,status,credit_vnd) VALUES ('{temp_id}','Smoke test','Test','sme','active',0)")
        cdc=wait_for_cdc(cdc+1)
        run_post_bronze(stamp+"-inserted")
        assert need("/facts/"+temp_id)["account_id"]==temp_id
    finally:
        sql(f"DELETE FROM crm.accounts WHERE id='{temp_id}'")
    cdc=wait_for_cdc(cdc+1)
    run_post_bronze(stamp+"-deleted")
    assert call("/facts/"+temp_id)[0]==404
    assert not post("bronze",stamp+"-empty-1")["changed"]
    assert not post("bronze",stamp+"-empty-2")["changed"]
    assert table_count("bronze/cdc")==cdc
    events=need("/lineage/events?limit=100")["events"]
    assert any(e["eventType"]=="FAIL" and e["job"]["name"]=="contract" for e in events)
    assert any(e["eventType"]=="COMPLETE" and e["job"]["name"]=="gold" and e["rowCount"] for e in events)
    print("CP3 delete respected, Bronze replay unchanged, lineage START/COMPLETE/FAIL present",flush=True)


if __name__=="__main__":
    main()
