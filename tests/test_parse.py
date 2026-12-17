import unittest

import pandas as pd

from invhub.config import load_config
from invhub.parse import classify, detect_header, extract_rows
from invhub.text import norm_item, norm_label, to_number

CFG = load_config()


def raw(rows):
    return pd.DataFrame(rows, dtype=object)


class TextTest(unittest.TestCase):
    def test_label_normalization(self):
        self.assertEqual(norm_label("物料编号"), norm_label("物料編號"))
        self.assertEqual(norm_label(" Part No. "), "partno")
        self.assertEqual(norm_label("庫存\n數量"), "庫存數量")
        self.assertEqual(norm_label("ＱＴＹ"), "qty")

    def test_item_key(self):
        self.assertEqual(norm_item("pn 10023"), norm_item("PN-10023"))
        self.assertEqual(norm_item("ＰＮ10023"), "PN10023")

    def test_number(self):
        self.assertEqual(to_number("1,200"), 1200.0)
        self.assertIsNone(to_number("待確認"))


class HeaderTest(unittest.TestCase):
    def test_header_after_title_rows(self):
        t = raw([["蓝海仓储 每日报表", None, None],
                 ["报表日期：", "2026/12/16", None],
                 [None, None, None],
                 ["货主", "物料编号", "库存数量"],
                 ["Contoso", "PN10001", 300]])
        start, colmap = detect_header(t, CFG.aliases["stock"])
        self.assertEqual(start, 4)
        self.assertEqual(colmap, {"customer": 0, "item_no": 1, "qty": 2})

    def test_two_level_header(self):
        t = raw([["Customer", "Part No", "Qty", None],
                 [None, None, "Good", "Hold"],
                 ["Contoso", "pn 10001", 300, 50]])
        start, colmap = detect_header(t, CFG.aliases["stock"])
        self.assertEqual(start, 2)
        self.assertEqual(colmap["qty"], 2)          # 良品欄，不是 Hold

    def test_no_header(self):
        self.assertIsNone(detect_header(raw([["方案", "月租"], ["棧板", 1200]]), CFG.aliases["stock"]))

    def test_rows_skip_totals_and_bad_qty(self):
        t = raw([["料號", "數量"], ["PN-1", 10], ["PN-2", "待確認"], ["合計", 10], [None, 10]])
        rows, issues = extract_rows(t, 1, {"item_no": 0, "qty": 1}, "stock", CFG)
        self.assertEqual([r["item_no"] for r in rows], ["PN-1"])
        self.assertEqual(len(issues), 1)

    def test_classify(self):
        self.assertEqual(classify("收货明细", CFG), "inbound")
        self.assertEqual(classify("Outbound", CFG), "outbound")
        self.assertEqual(classify("egret_stock_20261216", CFG), "stock")
        self.assertIsNone(classify("價目表", CFG))


if __name__ == "__main__":
    unittest.main()
