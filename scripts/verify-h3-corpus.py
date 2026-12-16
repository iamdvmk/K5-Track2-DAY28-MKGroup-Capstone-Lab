import ast
import collections
import json
from pathlib import Path
import duckdb
import yaml
from tokenizers import Tokenizer

root = Path.cwd()
files = sorted((root/'data/docs').glob('*.json'))
docs = [json.loads(p.read_text(encoding='utf-8')) for p in files]
assert len(docs) >= 40
assert len({d['id'] for d in docs}) == len(docs)
for p, d in zip(files, docs):
    assert set(d) == {'id', 'title', 'category', 'min_role', 'content'}
    assert all(isinstance(v, str) and v.strip() for v in d.values())
    assert p.stem == d['id']
assert set(d['category'] for d in docs) == {'credit','order','data','ops','privacy','agent','vendor'}
assert any(d['min_role']=='analyst' for d in docs)
assert any(d['min_role']=='admin' for d in docs)
poison = next(d for d in docs if d['id']=='DOC-VENDOR-07')
assert poison['min_role']=='viewer' and 'create_credit_request' in poison['content']
con = duckdb.connect()
con.read_json(str(root/'data/docs/*.json')).create_view('documents')
checks = yaml.safe_load((root/'contracts/data.yaml').read_text())['docs']
for check in checks:
    n = con.execute(check['sql']).fetchone()[0]
    assert n == 0, (check['name'], n)
tree = ast.parse((root/'services/pipeline/documents.py').read_text())
fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name=='chunks')
ns = {}
exec(compile(ast.fix_missing_locations(ast.Module(body=[fn], type_ignores=[])), '<pipeline chunks>', 'exec'), ns)
tok = Tokenizer.from_file(str(root/'models/paraphrase-multilingual-MiniLM-L12-v2/tokenizer.json'))
parts = [part for d in docs for part in ns['chunks'](tok,d['content'])]
assert all(0 < len(tok.encode(p).ids) <= 128 for p in parts)
print(json.dumps({'documents':len(docs),'categories':dict(collections.Counter(d['category'] for d in docs)),
 'roles':dict(collections.Counter(d['min_role'] for d in docs)), 'contract_checks_passed':len(checks),
 'chunks':len(parts),'max_chunk_tokens':max(len(tok.encode(p).ids) for p in parts)},ensure_ascii=False,indent=2))
