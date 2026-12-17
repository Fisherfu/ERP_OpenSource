"""ERP 連接器。

比對只需要 ERP 提供一件事：某一天的庫存快照（庫別、料號、數量）。
Demo 使用 SQLite 模擬 ERP；接正式 ERP 時，實作一個同樣介面的類別即可，
例如以唯讀帳號查詢 SQL Server 的庫存檔。原則是只讀不寫：ERP 仍是帳務的唯一來源。
"""
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Protocol

import pandas as pd

from .config import Config, Paths


class ErpConnector(Protocol):
    def stock_snapshot(self, as_of: str) -> pd.DataFrame:
        """回傳欄位：location, item_no, qty（as_of 當日或之前最近一次的快照）。"""
        ...


class SqliteMockErp:
    """模擬 ERP：資料由 `python -m invhub seed` 產生。"""

    def __init__(self, db: Path):
        self.db = db

    def stock_snapshot(self, as_of: str) -> pd.DataFrame:
        with closing(sqlite3.connect(self.db)) as conn:   # sqlite3 的 with 只管交易、不會關閉連線
            return pd.read_sql_query(
                """SELECT location, item_no, SUM(qty) AS qty FROM erp_stock
                   WHERE snapshot_date = (SELECT MAX(snapshot_date) FROM erp_stock WHERE snapshot_date <= ?)
                   GROUP BY location, item_no""",
                conn, params=(as_of,),
            )


def connector(cfg: Config, paths: Paths) -> ErpConnector:
    kind = cfg.erp.get("type", "sqlite_mock")
    if kind == "sqlite_mock":
        return SqliteMockErp(paths.erp_db)
    raise ValueError(f"未支援的 ERP 類型：{kind}（請在 invhub/erp.py 新增連接器）")
