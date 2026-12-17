import unittest

import pandas as pd

from invhub.reconcile import compare


class CompareTest(unittest.TestCase):
    def setUp(self):
        self.wh = pd.DataFrame([
            ("WH-A", "PN-1", 100), ("WH-A", "pn 1", 50),     # 同料號不同寫法 → 合併為 150
            ("WH-A", "PN-2", 30), ("WH-A", "PN-3", 10),
            ("WH-B", "PN-9", 99),                            # WH-B 未回報，不比對
        ], columns=["warehouse", "item_no", "qty"])
        self.erp = pd.DataFrame([
            ("L100", "PN-1", 150), ("L100", "PN-2", 20), ("L100", "PN-4", 5),
            ("L200", "PN-9", 99), ("L900", "PN-1", 1),
        ], columns=["location", "item_no", "qty"])
        self.locs = {"L100": "WH-A", "L200": "WH-B"}

    def test_statuses(self):
        res, unmapped = compare(self.wh, self.erp, self.locs, reported={"WH-A"})
        got = dict(zip(res["item_key"], res["status"]))
        self.assertEqual(got, {"PN1": "match", "PN2": "qty_mismatch", "PN3": "wh_only", "PN4": "erp_only"})
        self.assertEqual(unmapped, ["L900"])
        self.assertEqual(res.loc[res["item_key"] == "PN2", "diff"].item(), 10)

    def test_missing_warehouse_not_compared(self):
        res, _ = compare(self.wh, self.erp, self.locs, reported={"WH-A"})
        self.assertNotIn("WH-B", set(res["warehouse"]))


if __name__ == "__main__":
    unittest.main()
