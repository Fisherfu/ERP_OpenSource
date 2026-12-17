"""以示範資料跑完整流程，確認每個刻意放入的情境都有被正確處理。"""
import sqlite3
import tempfile
import unittest
from datetime import date
from pathlib import Path

from invhub.build import build
from invhub.config import Paths, load_config
from invhub.dashboard import export
from invhub.ingest import ingest
from invhub.mock import seed
from invhub.reconcile import arrivals, reconcile

END = date(2026, 12, 16)


class EndToEndTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.paths = Paths(Path(cls.tmp.name))
        cls.cfg = load_config()
        seed(cls.paths, days=10, end=END)
        cls.ingest_stats = ingest(cls.paths, cls.cfg)
        cls.build_stats = build(cls.paths, cls.cfg)
        cls.recon = reconcile(cls.paths, cls.cfg)
        cls.html = Path(export(cls.paths, cls.cfg))
        cls.conn = sqlite3.connect(cls.paths.db)

    @classmethod
    def tearDownClass(cls):
        cls.conn.close()
        cls.tmp.cleanup()

    def q(self, sql, *args):
        return self.conn.execute(sql, args).fetchall()

    def test_every_format_parsed(self):
        got = {r[0] for r in self.q("SELECT DISTINCT warehouse FROM stock")}
        self.assertEqual(got, {"WH-A", "WH-B", "WH-C", "WH-D", "WH-E"})
        self.assertEqual({r[0] for r in self.q("SELECT DISTINCT warehouse FROM inbound")},
                         {"WH-A", "WH-B", "WH-C", "WH-E"})    # WH-D 只寄庫存

    def test_unknown_sender_flagged(self):
        self.assertEqual(self.ingest_stats["unknown_sender"], 1)

    def test_corrected_report_wins(self):
        self.assertEqual(self.build_stats["superseded"], 1)
        dup = self.q("""SELECT report_date, COUNT(DISTINCT source_file_id) FROM stock
                        WHERE warehouse = 'WH-A' GROUP BY report_date HAVING COUNT(DISTINCT source_file_id) > 1""")
        self.assertEqual(dup, [])

    def test_bad_quantity_reported(self):
        msgs = [r[0] for r in self.q("SELECT message FROM parse_issues")]
        self.assertEqual(len(msgs), 1)
        self.assertIn("待確認", msgs[0])

    def test_missing_and_pending(self):
        conn = sqlite3.connect(self.paths.db)
        conn.row_factory = sqlite3.Row
        state = {a["code"]: a["state"] for a in arrivals(conn, self.cfg, END.isoformat())}
        conn.close()
        self.assertEqual(state["WH-E"], "missing")
        self.assertEqual(state["WH-F"], "pending")
        self.assertEqual(state["WH-A"], "arrived")

    def test_reconciliation(self):
        self.assertEqual(self.recon["as_of"], END.isoformat())
        self.assertNotIn("WH-E", self.recon["compared_warehouses"])
        self.assertEqual(self.recon["unmapped_locations"], ["L900"])
        self.assertTrue({"match", "qty_mismatch", "erp_only", "wh_only"} <= set(self.recon["counts"]))
        self.assertTrue((self.paths.output / f"reconciliation_{END}.xlsx").exists())

    def test_dashboard_has_data(self):
        text = self.html.read_text(encoding="utf-8")
        self.assertNotIn("/*__DATA__*/null", text)
        self.assertIn('"as_of": "2026-12-16"', text)

    def test_incremental(self):
        self.assertEqual(ingest(self.paths, self.cfg)["new"], 0)
        self.assertEqual(build(self.paths, self.cfg)["files"], 0)


if __name__ == "__main__":
    unittest.main()
