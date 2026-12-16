"""Offline Silver/contract/Gold test with generated fixtures and real Delta files."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/"services"/"pipeline"),str(ROOT/"data"/"generator")]
from generate import fixture
from storage import BRONZE, FACT_SCHEMA, Lake, SCHEMAS, TOPICS
from transforms import ContractFailure, contract, gold, silver


class DataTransforms(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        os.environ.update(LAKE_ROOT=self.temp.name,AWS_ACCESS_KEY_ID="local-test",AWS_SECRET_ACCESS_KEY="local-test",
                          CONTRACT_DIR=str(ROOT/"contracts"))
        self.lake=Lake()
        self.data=fixture(28)
        events=[]
        for topic, name in TOPICS.items():
            for i,row in enumerate(self.data[name]):
                events.append(dict(topic=topic,partition_id=0,offset_id=i,key_id=row["id"],op="r",
                                   after_json=json.dumps(row),source_ms=0))
        self.lake.write("bronze/cdc",events,BRONZE,append=True)
        self.account=next(x for x in self.data["accounts"] if x["segment"]=="sme")

    def latest(self):
        return self.lake.arrow("gold/account_facts",FACT_SCHEMA).to_pylist()

    def event(self,op,row,offset):
        self.lake.write("bronze/cdc",[dict(topic="vin.crm.accounts",partition_id=0,offset_id=offset,
          key_id=row["id"],op=op,after_json=None if op=="d" else json.dumps(row),source_ms=0)],BRONZE,append=True)

    def test_sales_and_gold_replay(self):
        silver(self.lake,"first",None)
        self.assertGreaterEqual(contract(self.lake,"first")["checks"],15)
        first=gold(self.lake,"first",None)
        self.assertEqual(first["rowCount"],208)
        fact=next(r for r in self.latest() if r["account_id"]==self.account["id"])
        orders=[r for r in self.data["orders"] if r["account_id"]==fact["account_id"]
                and r["status"] in ("confirmed","paid")]
        self.assertEqual(fact["confirmed_orders"],len(orders))
        self.assertEqual(fact["confirmed_total_vnd"],sum(r["amount_vnd"] for r in orders))
        self.assertFalse(silver(self.lake,"repeat",None)["changed"])
        contract(self.lake,"repeat")
        replay=gold(self.lake,"repeat",None)
        self.assertEqual(first["gold_version"],replay["gold_version"])
        self.assertFalse(replay["changed"])

    def test_quarantine_and_recover(self):
        silver(self.lake,"good",None)
        contract(self.lake,"good")
        original=gold(self.lake,"good",None)
        changed=self.account|{"credit_vnd":401000000}
        self.event("u",changed,10000)
        silver(self.lake,"bad",None)
        with self.assertRaises(ContractFailure):
            contract(self.lake,"bad")
        self.assertEqual(self.lake.get("quarantine/data/bad.json")["sample_rows"][0]["id"],self.account["id"])
        with self.assertRaises(ValueError):
            gold(self.lake,"bad",None)
        self.assertEqual(self.lake.table("gold/account_facts").version(),original["gold_version"])
        self.event("u",self.account|{"credit_vnd":399000000},10001)
        silver(self.lake,"fixed",None)
        contract(self.lake,"fixed")
        self.assertGreater(gold(self.lake,"fixed",None)["gold_version"],original["gold_version"])

    def test_delete_and_older_source_clock(self):
        self.event("d",self.account,10000)
        silver(self.lake,"delete",None)
        rows=self.lake.arrow("silver/accounts",SCHEMAS["accounts"]).to_pylist()
        self.assertFalse(any(r["id"]==self.account["id"] for r in rows))


if __name__=="__main__":
    unittest.main(verbosity=2)
