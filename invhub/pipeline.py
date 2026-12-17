"""每日排程主程式：擷取 → 建庫 → ERP 比對 → 儀表板，最後輸出執行摘要。

每個步驟在獨立子程序中執行並設有時間上限：
- 一個步驟卡住（例如信箱連線不回應）時會被終止，整批排程仍會結束並留下摘要；
  否則排程永遠跑不完，連「失敗」都不會有人知道。
- 前一步失敗不會中止後續步驟。例如收信失敗，仍可用既有資料重新產生儀表板。
"""
import os
import subprocess
import sys
import time
from datetime import datetime

from . import store
from .config import ROOT, Config, Paths
from .reconcile import arrivals, latest_report_date, unknown_senders

STEPS = [
    ("擷取信件", "ingest", 900),
    ("建立資料庫", "build", 600),
    ("ERP 比對", "reconcile", 300),
    ("產生儀表板", "dashboard", 300),
]


def _run_step(cmd: str, timeout: int, paths: Paths) -> tuple[bool, str, float]:
    env = {**os.environ, "INVHUB_DATA": str(paths.data), "PYTHONIOENCODING": "utf-8"}
    t0 = time.monotonic()
    try:
        p = subprocess.run([sys.executable, "-m", "invhub", cmd], cwd=ROOT, env=env, capture_output=True,
                           text=True, encoding="utf-8", errors="replace", timeout=timeout)
        return p.returncode == 0, (p.stdout + p.stderr).strip(), time.monotonic() - t0
    except subprocess.TimeoutExpired:
        return False, f"超過時間上限 {timeout} 秒，已終止", time.monotonic() - t0


def run(paths: Paths, cfg: Config) -> tuple[bool, str]:
    paths.ensure()
    started = datetime.now()
    lines = [f"每日排程 {started:%Y-%m-%d %H:%M}", "", "各步驟："]
    all_ok = True
    details = []
    for label, cmd, timeout in STEPS:
        ok, out, secs = _run_step(cmd, timeout, paths)
        all_ok &= ok
        lines.append(f"  {'成功' if ok else '失敗'}　{label}（{secs:.0f} 秒）")
        if not ok:
            details += ["", f"--- {label} ---", *out.splitlines()[-12:]]

    conn = store.connect(paths.db)
    as_of = latest_report_date(conn)
    if as_of:
        arr = arrivals(conn, cfg, as_of)
        expected = [a for a in arr if a["state"] != "pending"]
        got = [a for a in expected if a["state"] == "arrived"]
        lines += ["", f"最新報表日期：{as_of}", f"當日回報倉庫：{len(got)} / {len(expected)} 家"]
        lines += [f"  缺件：{a['code']} {a['name']}（最後一份 {a['last_report'] or '無'}）"
                  for a in expected if a["state"] == "missing"]
        unknown = unknown_senders(conn, as_of)
        if unknown:
            lines.append(f"不明寄件者：{len(unknown)} 封（請確認是否為新倉庫）")
        counts = dict(conn.execute(
            "SELECT status, COUNT(*) FROM reconciliation WHERE as_of = ? GROUP BY status", (as_of,)).fetchall())
        if counts:
            total = sum(counts.values())
            lines.append(f"ERP 比對：{total} 個料號，一致 {counts.get('match', 0)}，"
                         f"差異 {total - counts.get('match', 0)}")
    conn.close()

    subject = f"[倉庫進銷存] {started:%Y-%m-%d %H:%M} 每日擷取{'正常' if all_ok else '異常'}"
    body = "\n".join([subject, "", *lines, *details])
    log = paths.logs / f"run_{started:%Y%m%d_%H%M%S}.log"
    log.write_text(body, encoding="utf-8")
    return all_ok, body
