import json
import unittest

from generate import CAPS, fixture


class FixtureTests(unittest.TestCase):
    def test_reproducible(self):
        def render(n):
            return json.dumps(fixture(n),sort_keys=True,ensure_ascii=False)
        self.assertEqual(render(28),render(28))
        self.assertNotEqual(render(28),render(29))

    def test_contract(self):
        data = fixture(28)
        ac = {x["id"]:x for x in data["accounts"]}
        self.assertGreaterEqual(len(ac),200)
        self.assertEqual(len({x["region"] for x in ac.values()}),8)
        self.assertGreaterEqual(len(data["orders"]),2000)
        self.assertGreaterEqual(len(data["credit_requests"]),300)
        for row in ac.values():
            self.assertIn(row["segment"],CAPS)
            self.assertLessEqual(row["credit_vnd"],CAPS[row["segment"]]*1_000_000)
            self.assertEqual(row["credit_vnd"]%1_000_000,0)
        for table,col in (("orders","amount_vnd"),("credit_requests","requested_vnd")):
            for row in data[table]:
                self.assertIn(row["account_id"],ac)
                self.assertEqual(row[col]%1_000_000,0)
        self.assertEqual(len({r["idempotency_key"] for r in data["credit_requests"]}),len(data["credit_requests"]))


if __name__ == "__main__":
    unittest.main()
