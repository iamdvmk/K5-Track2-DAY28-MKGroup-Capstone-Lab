"""Connected backend/sandbox checks without any LLM requests or ERP writes."""
from datetime import datetime, timezone
import json
import os
from pathlib import Path

from dotenv import load_dotenv
import httpx

ROOT=Path(__file__).resolve().parents[1]
load_dotenv(ROOT/'.env')


def main():
    report={'utc':datetime.now(timezone.utc).isoformat(),'scope':'Real adapters, no LLM calls or ERP writes','checks':[]}
    with httpx.Client(base_url='http://127.0.0.1:28101',timeout=45) as client:
        headers={}
        for role in ('analyst','viewer'):
            r=client.post('/auth/login',json={'username':role,'password':os.environ[role.upper()+'_PASSWORD']})
            r.raise_for_status()
            headers[role]={'Authorization':'Bearer '+r.json()['access_token']}
        for tool in ('read_erp','create_credit_request'):
            assert client.post('/tools/call',headers=headers['viewer'],json={'tool':tool}).status_code==403
        assert client.post('/tools/call',headers=headers['analyst'],json={'tool':'create_credit_request'}).status_code==409
        assert client.post('/chat/resume',headers=headers['viewer'],json={'thread_id':'foreign','approve':True}).status_code==403
        report['checks'].append({'backend_role_and_write_gate':'passed'})
        probe=client.get('/sandbox/probe',headers=headers['analyst']).raise_for_status().json()
        assert probe['runtime'] in ('runc','runsc')
        def run(code):
            return client.post('/tools/call',headers=headers['analyst'],json={'tool':'run_python','args':{'code':code}}).raise_for_status().json()['result']
        result=run('print(sum(range(1,101)))\nprint(sum(1 for n in range(2,50) if all(n%d for d in range(2,int(n**0.5)+1))))')
        assert result['exit_code']==0 and result['stdout'].split()==['5050','15']
        network=run("import urllib.request; urllib.request.urlopen('http://1.1.1.1',timeout=3)")
        assert network['exit_code']!=0
        report['checks'].append({'sandbox_math_and_network':'passed','probe':probe,'calculation':result,'network':network})
        crm=client.post('/tools/call',headers=headers['viewer'],json={'tool':'read_crm','args':{'limit':1}}).raise_for_status().json()['result']
        assert crm['rows']
        report['checks'].append({'viewer_crm':'passed'})
    report['result']='passed'
    (ROOT/'evidence/cp5-adapters.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps(report,ensure_ascii=False,indent=2))


if __name__=='__main__':
    main()
