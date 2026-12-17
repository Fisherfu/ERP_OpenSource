"""到件檢查與 ERP 比對。

到件檢查以倉庫主檔為準，而不是「曾經寄過信的來源」：
一家從未寄送的倉庫不會出現在任何寄件紀錄裡，若從紀錄反推，永遠不會被列為缺件。

ERP 比對只納入當日有回報的倉庫。缺件倉庫若也拿來比，ERP 那邊的庫存會全部變成
「僅 ERP 有」，看起來像大量差異，其實只是報表沒到。
"""
import pandas as pd

from . import store
from .config import Config, Paths
from .erp import connector
from .text import norm_item

STATUS_LABELS = {
    "match": "一致",
    "qty_mismatch": "數量不符",
    "erp_only": "僅 ERP 有",
    "wh_only": "僅倉庫有",
}


def latest_report_date(conn) -> str | None:
    return conn.execute("SELECT MAX(report_date) FROM stock").fetchone()[0]


def arrivals(conn, cfg: Config, as_of: str) -> list[dict]:
    """每家倉庫在 as_of 當天的到件狀況。"""
    arrived = {r[0] for r in conn.execute(
        "SELECT DISTINCT warehouse FROM messages WHERE report_date = ? AND status = 'ok'", (as_of,))}
    last = dict(conn.execute(
        "SELECT warehouse, MAX(report_date) FROM messages WHERE status = 'ok' GROUP BY warehouse").fetchall())
    out = []
    for w in cfg.warehouses:
        if w.status == "pending":
            state = "pending"
        else:
            state = "arrived" if w.code in arrived else "missing"
        out.append({"code": w.code, "name": w.name, "state": state, "last_report": last.get(w.code)})
    return out


def unknown_senders(conn, as_of: str | None = None) -> list[dict]:
    sql = "SELECT sender, subject, report_date FROM messages WHERE status = 'unknown_sender'"
    params = ()
    if as_of:
        sql += " AND report_date = ?"
        params = (as_of,)
    return [dict(r) for r in conn.execute(sql + " ORDER BY sent_at DESC", params)]


def compare(wh: pd.DataFrame, erp: pd.DataFrame, location_map: dict[str, str],
            reported: set[str]) -> tuple[pd.DataFrame, list[str]]:
    """純函式，方便測試。

    wh  欄位：warehouse, item_no, qty
    erp 欄位：location, item_no, qty
    回傳 (比對結果, 未對應倉庫的 ERP 庫別)
    """
    erp = erp.copy()
    erp["warehouse"] = erp["location"].map(location_map)
    unmapped = sorted(erp.loc[erp["warehouse"].isna(), "location"].unique().tolist())
    erp = erp[erp["warehouse"].isin(reported)]
    wh = wh[wh["warehouse"].isin(reported)].copy()

    for df in (wh, erp):
        df["item_key"] = df["item_no"].map(norm_item)
    w = wh.groupby(["warehouse", "item_key"], as_index=False).agg(wh_item=("item_no", "first"), wh_qty=("qty", "sum"))
    e = erp.groupby(["warehouse", "item_key"], as_index=False).agg(erp_item=("item_no", "first"), erp_qty=("qty", "sum"))

    m = w.merge(e, on=["warehouse", "item_key"], how="outer")
    m["item_no"] = m["erp_item"].fillna(m["wh_item"])        # 顯示時以 ERP 料號為準
    m["diff"] = m["wh_qty"].fillna(0) - m["erp_qty"].fillna(0)
    m["status"] = "match"
    m.loc[m["diff"].abs() > 1e-9, "status"] = "qty_mismatch"
    m.loc[m["wh_qty"].isna(), "status"] = "erp_only"
    m.loc[m["erp_qty"].isna(), "status"] = "wh_only"
    cols = ["warehouse", "item_key", "item_no", "wh_qty", "erp_qty", "diff", "status"]
    return m[cols].sort_values(["warehouse", "item_key"]).reset_index(drop=True), unmapped


def reconcile(paths: Paths, cfg: Config, as_of: str | None = None, excel: bool = True) -> dict:
    conn = store.connect(paths.db)
    as_of = as_of or latest_report_date(conn)
    if as_of is None:
        conn.close()
        return {"as_of": None, "note": "資料庫尚無庫存資料，請先執行 ingest 與 build"}

    wh = pd.read_sql_query("SELECT warehouse, item_no, qty FROM stock WHERE report_date = ?", conn, params=(as_of,))
    reported = set(wh["warehouse"].unique())
    erp = connector(cfg, paths).stock_snapshot(as_of)
    result, unmapped = compare(wh, erp, cfg.location_map(), reported)

    conn.execute("DELETE FROM reconciliation WHERE as_of = ?", (as_of,))
    conn.executemany("INSERT INTO reconciliation VALUES (?,?,?,?,?,?,?,?)",
                     [(as_of, *r) for r in result.astype(object).where(result.notna(), None).itertuples(index=False)])
    conn.commit()
    conn.close()

    counts = result["status"].value_counts().to_dict()
    if excel:
        paths.ensure()
        out = paths.output / f"reconciliation_{as_of}.xlsx"
        view = result.assign(status=result["status"].map(STATUS_LABELS)).rename(columns={
            "warehouse": "倉庫", "item_key": "比對鍵", "item_no": "料號", "wh_qty": "倉庫數量",
            "erp_qty": "ERP 數量", "diff": "差異（倉庫−ERP）", "status": "結果"})
        view.to_excel(out, index=False)
    return {"as_of": as_of, "compared_warehouses": sorted(reported), "unmapped_locations": unmapped,
            "counts": counts, "total": len(result)}
