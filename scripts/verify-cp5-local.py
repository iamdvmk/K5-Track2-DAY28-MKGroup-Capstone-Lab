"""Run CP5 graph/API tests against a disposable Postgres, no real LLM calls."""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import time
from uuid import uuid4

ROOT=Path(__file__).resolve().parents[1]
NAME='day28-cp5-test-'+uuid4().hex[:10]


def main():
    subprocess.run(['docker','run','-d','--name',NAME,'--memory','256m','-p','127.0.0.1::5432',
        '-e','POSTGRES_HOST_AUTH_METHOD=trust','pgvector/pgvector:0.8.7-pg16'],check=True,capture_output=True)
    try:
        for _ in range(60):
            if subprocess.run(['docker','exec',NAME,'pg_isready','-U','postgres'],capture_output=True).returncode==0:
                break
            time.sleep(1)
        else:
            raise RuntimeError('Temporary Postgres unavailable')
        time.sleep(2)
        subprocess.run(['docker','exec','-i',NAME,'psql','-U','postgres','-v','ON_ERROR_STOP=1'],
            input="CREATE ROLE agent_state LOGIN PASSWORD 'cp5-test-only'; CREATE DATABASE agent OWNER agent_state;",
            text=True,capture_output=True,check=True)
        info=json.loads(subprocess.check_output(['docker','inspect',NAME]))[0]
        port=info['NetworkSettings']['Ports']['5432/tcp'][0]['HostPort']
        result=subprocess.run([str(ROOT/'.venv/bin/python'),'-m','pytest','tests/cp5','-q'],cwd=ROOT,
            env=os.environ|{'CP5_TEST_DB_PORT':port},capture_output=True,text=True)
        output=result.stdout+result.stderr
        print(output,end='')
        (ROOT/'evidence/cp5-local-tests.txt').write_text('UTC: '+datetime.now(timezone.utc).isoformat()
            +'\nScope: API/real LangGraph; fake model/MCP; persistent Postgres checkpoint and approval ledger across new pools.\n'
            +output+f'\nExit code: {result.returncode}\n')
        return result.returncode
    finally:
        subprocess.run(['docker','rm','-f','-v',NAME],capture_output=True)


if __name__=='__main__':
    raise SystemExit(main())
