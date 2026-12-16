"""CP4 tests with an isolated PG16 container; no shared volumes, real keys or LLM calls.

Usage: .venv/bin/python scripts/verify-cp4-local.py
Requires dependencies in services/tools/requirements.txt plus pytest and downloaded tokenizer.
"""
import json
import os
from pathlib import Path
import subprocess
import time
from uuid import uuid4
from datetime import datetime, timezone

import httpx

ROOT = Path(__file__).resolve().parents[1]
NAME = 'day28-cp4-test-' + uuid4().hex[:10]


def docker(*args, input=None):
    return subprocess.run(['docker', *args], input=input, text=True, capture_output=True, check=True).stdout.strip()


def main():
    image = os.getenv('CP4_POSTGRES_IMAGE', 'pgvector/pgvector:0.8.7-pg16')
    network, qdrant = NAME + '-net', NAME + '-qdrant'
    docker('network', 'create', network)
    try:
        docker('run', '-d', '--name', NAME, '--network', network, '--label', 'day28.cp4.disposable=true',
            '--memory', '384m', '-p', '127.0.0.1::5432', '-e', 'POSTGRES_HOST_AUTH_METHOD=trust',
            image, 'postgres', '-c', 'wal_level=logical')
        for _ in range(60):
            ready = subprocess.run(['docker', 'exec', NAME, 'pg_isready', '-U', 'postgres'], capture_output=True)
            if ready.returncode == 0:
                break
            time.sleep(1)
        else:
            raise RuntimeError('Temporary Postgres did not become ready')
        # The postgres image briefly starts an init server before its final one.
        time.sleep(2)
        sql = r"""CREATE DATABASE capstone;
\connect capstone
CREATE ROLE cdc LOGIN REPLICATION;
CREATE ROLE ingest LOGIN;
CREATE ROLE agent_app LOGIN PASSWORD 'cp4-test-only';
CREATE SCHEMA crm; CREATE SCHEMA erp; CREATE SCHEMA serving;
GRANT USAGE ON SCHEMA crm,erp,serving TO cdc,ingest,agent_app;
"""
        for filename in ['20-schema.sql', '30-grants.sql', '40-publication.sql']:
            sql += (ROOT / 'infra/postgres/init' / filename).read_text() + '\n'
        sql += """INSERT INTO crm.accounts VALUES ('C-1001','Khách giả CP4','Bắc','sme','active',100000000,now());
INSERT INTO erp.orders VALUES ('O-1','C-1001',1000000,'paid',now());
"""
        docker('exec', '-i', NAME, 'psql', '-U', 'postgres', '-v', 'ON_ERROR_STOP=1', input=sql)
        port = json.loads(docker('inspect', NAME))[0]['NetworkSettings']['Ports']['5432/tcp'][0]['HostPort']
        docker('run', '-d', '--name', qdrant, '--network', network, '--memory', '256m',
            '-p', '127.0.0.1::6333', '-e', 'QDRANT__SERVICE__API_KEY=cp4-test-qdrant-only',
            'qdrant/qdrant:v1.20.3')
        qport = json.loads(docker('inspect', qdrant))[0]['NetworkSettings']['Ports']['6333/tcp'][0]['HostPort']
        qurl = 'http://127.0.0.1:' + qport
        with httpx.Client(base_url=qurl, headers={'api-key': 'cp4-test-qdrant-only'}, timeout=10) as q:
            for _ in range(60):
                try:
                    if q.get('/readyz').status_code == 200:
                        break
                except httpx.HTTPError:
                    pass
                time.sleep(.3)
            q.put('/collections/docs', json={'vectors': {'size': 384, 'distance': 'Cosine'}}).raise_for_status()
            points = []
            for i, (doc, role, chunk, content) in enumerate([
                ('DOC-CREDIT-01', 'viewer', 1, 'cuối'), ('DOC-CREDIT-01', 'viewer', 0, 'đầu'),
                ('DOC-CREDIT-05', 'analyst', 0, 'chỉ analyst'), ('DOC-PRIVACY-05', 'admin', 0, 'chỉ admin')], 1):
                points.append({'id': i, 'vector': [1.0] + [0.0]*383, 'payload': {
                    'doc_id': doc, 'title': 'Fixture CP4', 'category': 'credit', 'min_role': role,
                    'chunk_index': chunk, 'content': content}})
            q.put('/collections/docs/points?wait=true', json={'points': points}).raise_for_status()
        env = os.environ | {'CP4_TEST_DB_PORT': port, 'CP4_TEST_NETWORK': network,
            'CP4_TEST_PG_NAME': NAME, 'CP4_TEST_QDRANT_NAME': qdrant, 'CP4_TEST_QDRANT_URL': qurl}
        result = subprocess.run([str(ROOT / '.venv/bin/python'), '-m', 'pytest', 'tests/cp4', '-q'],
                                cwd=ROOT, env=env, capture_output=True, text=True)
        output = result.stdout + result.stderr
        print(output, end='')
        evidence = ROOT / 'evidence/cp4-local-tests.txt'
        evidence.parent.mkdir(exist_ok=True)
        evidence.write_text('UTC: ' + datetime.now(timezone.utc).isoformat() + '\n'
            + 'Branch: ' + subprocess.check_output(['git', 'branch', '--show-current'], cwd=ROOT, text=True).strip() + '\n'
            + 'Postgres image: ' + image + '\nQdrant: qdrant/qdrant:v1.20.3\n'
            + 'MCP: official SDK 1.26.0, image day28-tools:cp4-test (Python 3.12)\n'
            + 'Scope: disposable PG/Qdrant + real MCP HTTP; mocked pipeline/embedding HTTP and A2A worker in unit tests.\n'
            + 'Shared volumes and real provider keys: not used.\n'
            + output + f'\nExit code: {result.returncode}\n', encoding='utf-8')
        return result.returncode
    finally:
        # Only remove explicitly named resources from this run.
        subprocess.run(['docker', 'rm', '-f', '-v', NAME, qdrant], capture_output=True)
        subprocess.run(['docker', 'network', 'rm', network], capture_output=True)


if __name__ == '__main__':
    raise SystemExit(main())
