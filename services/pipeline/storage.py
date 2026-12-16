"""Immutable step artifacts live in S3; published state is a Postgres snapshot."""
import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path

import boto3
import pyarrow as pa
from botocore.config import Config
from botocore.exceptions import ClientError
from deltalake import DeltaTable, write_deltalake
from deltalake.exceptions import TableNotFoundError

BRONZE = pa.schema([
    ("topic",pa.string()), ("partition_id",pa.int32()), ("offset_id",pa.int64()),
    ("key_id",pa.string()), ("op",pa.string()), ("after_json",pa.string()), ("source_ms",pa.int64()),
])
STRING = pa.string()
LONG = pa.int64()
SCHEMAS = {
    "accounts": pa.schema([(k,STRING) for k in ("id","display_name","region","segment","status","updated_at")] + [("credit_vnd",LONG)]),
    "orders": pa.schema([(k,STRING) for k in ("id","account_id","status","updated_at")] + [("amount_vnd",LONG)]),
    "credit_requests": pa.schema([(k,STRING) for k in ("id","account_id","reason","status","idempotency_key","updated_at")] + [("requested_vnd",LONG)]),
    "documents": pa.schema([(k,STRING) for k in ("id","title","category","min_role","content")]),
}
FACTS = ("account_id","display_name","region","segment","credit_vnd",
         "confirmed_orders","confirmed_total_vnd","open_requests")
FACT_SCHEMA = pa.schema([(k,STRING if i<4 else LONG) for i,k in enumerate(FACTS)])
REGION_SCHEMA = pa.schema([("region",STRING),("accounts",LONG),("credit_total_vnd",LONG),("confirmed_total_vnd",LONG)])
TOPICS = {"vin.crm.accounts":"accounts","vin.erp.orders":"orders","vin.erp.credit_requests":"credit_requests"}


def now():
    return datetime.now(timezone.utc)


def digest(data):
    return hashlib.sha256(json.dumps(data,sort_keys=True,ensure_ascii=False,separators=(",",":")).encode()).hexdigest()


class Lake:
    def __init__(self):
        self.bucket = os.getenv("LAKE_BUCKET","lake")
        self.root = os.getenv("LAKE_ROOT","").rstrip("/")
        endpoint = os.getenv("S3_ENDPOINT","http://minio:9000")
        self.region = os.getenv("AWS_REGION","us-east-1")
        self.opts = {"AWS_ENDPOINT_URL":endpoint, "AWS_REGION":self.region,
                     "AWS_ACCESS_KEY_ID":os.environ["AWS_ACCESS_KEY_ID"],
                     "AWS_SECRET_ACCESS_KEY":os.environ["AWS_SECRET_ACCESS_KEY"],
                     "AWS_ALLOW_HTTP":str(endpoint.startswith('http:')).lower(),
                     "AWS_S3_ALLOW_UNSAFE_RENAME":"true"}
        self.s3 = boto3.client("s3",endpoint_url=endpoint,region_name=self.region,
                               config=Config(s3={"addressing_style":"path"}))

    def uri(self,name):
        return (self.root or f"s3://{self.bucket}")+"/"+name

    def get(self,key):
        if self.root:
            path = Path(self.root)/key
            return json.loads(path.read_bytes()) if path.is_file() else None
        try:
            with self.s3.get_object(Bucket=self.bucket,Key=key)["Body"] as body:
                return json.load(body)
        except ClientError as exc:
            if exc.response["Error"]["Code"] in ("NoSuchKey","404","NotFound"):
                return None
            raise

    def put(self,key,data):
        encoded = json.dumps(data,ensure_ascii=False,sort_keys=True,default=str).encode()
        if self.root:
            p = Path(self.root)/key
            p.parent.mkdir(parents=True,exist_ok=True)
            tmp = p.with_suffix(".tmp")
            tmp.write_bytes(encoded)
            tmp.replace(p)
        else:
            self.s3.put_object(Bucket=self.bucket,Key=key,Body=encoded,ContentType="application/json")

    def keys(self,prefix):
        if self.root:
            return sorted(str(p.relative_to(self.root)) for p in (Path(self.root)/prefix).rglob("*.json"))
        pages = self.s3.get_paginator("list_objects_v2").paginate(Bucket=self.bucket,Prefix=prefix)
        return [o["Key"] for page in pages for o in page.get("Contents",[])]

    def table(self,name,version=None):
        try:
            return DeltaTable(self.uri(name),version=version,storage_options=None if self.root else self.opts)
        except TableNotFoundError:
            return None

    def arrow(self,name,schema,version=None):
        table=self.table(name,version)
        return table.to_pyarrow_table() if table is not None else pa.Table.from_pylist([],schema=schema)

    def write(self,name,rows,schema,append=False):
        new = pa.Table.from_pylist(rows,schema=schema)
        previous = self.table(name)
        if not append and previous is not None:
            # Stable in-memory sort: parquet partition/file order is not contractual.
            old = previous.to_pyarrow_table()
            key = schema.names[0]
            if old.select(schema.names).sort_by(key).equals(new.sort_by(key)):
                return previous.version(), False
        if append and not rows:
            return previous.version() if previous else None, False
        write_deltalake(self.uri(name),new,mode="append" if append else "overwrite",
                        storage_options=None if self.root else self.opts)
        return self.table(name).version(), True
