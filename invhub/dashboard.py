"""儀表板：單一 HTML 檔（資料內嵌、不需網路、不需伺服器即可開啟）。

`serve` 只是把輸出目錄掛在本機 HTTP 上，方便內網多人瀏覽；
每次請求都讀磁碟上的最新檔案，排程重新產生後不必重啟服務。
"""
import functools
import http.server
import json
from datetime import datetime
from pathlib import Path

from . import store
from .config import Config, Paths
from .reconcile import STATUS_LABELS, arrivals, latest_report_date, unknown_senders

TREND_DAYS = 14


def collect(paths: Paths, cfg: Config) -> dict:
    conn = store.connect(paths.db)
    as_of = latest_report_date(conn)
    names = {w.code: w.name for w in cfg.warehouses}
    data = {"as_of": as_of, "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
            "warehouses": [{"code": w.code, "name": w.name} for w in cfg.warehouses],
            "status_labels": STATUS_LABELS}
    if as_of is None:
        conn.close()
        return data

    arr = arrivals(conn, cfg, as_of)
    expected = [a for a in arr if a["state"] != "pending"]
    dates = [r[0] for r in conn.execute(
        "SELECT DISTINCT report_date FROM stock WHERE report_date <= ? ORDER BY report_date DESC LIMIT ?",
        (as_of, TREND_DAYS))][::-1]

    def per_date(sql):
        return {(r[0], r[1]): r[2] for r in conn.execute(sql)}

    stock = per_date("SELECT warehouse, report_date, SUM(qty) FROM stock GROUP BY 1, 2")
    codes = [w.code for w in cfg.warehouses if any((w.code, d) in stock for d in dates)]
    flow_in = dict(conn.execute("SELECT report_date, SUM(qty) FROM inbound GROUP BY 1").fetchall())
    flow_out = dict(conn.execute("SELECT report_date, SUM(qty) FROM outbound GROUP BY 1").fetchall())
    def today(table):
        return conn.execute(
            f"SELECT COUNT(*), COALESCE(SUM(qty), 0) FROM {table} WHERE report_date = ?", (as_of,)).fetchone()

    recon = [dict(r) for r in conn.execute(
        "SELECT warehouse, item_no, wh_qty, erp_qty, diff, status FROM reconciliation WHERE as_of = ?", (as_of,))]
    by_wh = {}
    for r in recon:
        row = by_wh.setdefault(r["warehouse"], {"code": r["warehouse"], "name": names.get(r["warehouse"], ""),
                                                **{k: 0 for k in STATUS_LABELS}})
        row[r["status"]] += 1
    matched = sum(1 for r in recon if r["status"] == "match")

    issues = [dict(r) for r in conn.execute("""
        SELECT m.warehouse, m.report_date, pi.sheet, pi.message
        FROM parse_issues pi JOIN source_files sf ON sf.id = pi.source_file_id JOIN messages m USING (message_id)
        ORDER BY m.report_date DESC LIMIT 50""")]
    ins, outs, stk = today("inbound"), today("outbound"), today("stock")
    data.update({
        "arrivals": arr,
        "kpi": {"arrived": sum(a["state"] == "arrived" for a in expected), "expected": len(expected),
                "inbound_lines": ins[0], "inbound_qty": ins[1], "outbound_lines": outs[0], "outbound_qty": outs[1],
                "stock_qty": stk[1], "match_rate": matched / len(recon) if recon else None,
                "items_compared": len(recon)},
        "trend": {"dates": dates, "series": [
            {"code": c, "name": names[c], "values": [stock.get((c, d)) for d in dates]} for c in codes]},
        "flow": {"dates": dates, "inbound": [flow_in.get(d, 0) for d in dates],
                 "outbound": [flow_out.get(d, 0) for d in dates]},
        "recon": {"by_wh": [by_wh[c] for c in sorted(by_wh)],
                  "rows": sorted((r for r in recon if r["status"] != "match"), key=lambda r: -abs(r["diff"] or 0))},
        "unknown": unknown_senders(conn),
        "issues": issues,
    })
    conn.close()
    return data


def export(paths: Paths, cfg: Config, out: str | None = None) -> str:
    paths.ensure()
    target = Path(out) if out else paths.output / "dashboard.html"
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(collect(paths, cfg), ensure_ascii=False).replace("</", "<\\/")
    target.write_text(TEMPLATE.replace("/*__DATA__*/null", payload), encoding="utf-8")
    return str(target)


def serve(paths: Paths, host: str = "127.0.0.1", port: int = 8080) -> None:
    paths.ensure()
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(paths.output))
    with http.server.ThreadingHTTPServer((host, port), handler) as httpd:
        print(f"儀表板：http://{host}:{port}/dashboard.html（Ctrl+C 結束）")
        httpd.serve_forever()


TEMPLATE = (Path(__file__).parent / "dashboard_template.html").read_text(encoding="utf-8")
