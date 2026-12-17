"""建立資料庫：解析尚未處理的附件，寫入統一 Schema 的資料表（增量）。

同倉同日收到多封信時（倉庫寄出更正報表），以寄件時間最晚的為準，
較舊那封的資料會被移除並標記 superseded，避免重複計算庫存。
解析規則（columns.toml）改過之後，請用 --rebuild 重新解析全部附件。
"""
from collections import defaultdict
from datetime import datetime

from . import store
from .config import Config, Paths
from .parse import parse_file


def build(paths: Paths, cfg: Config, rebuild: bool = False) -> dict:
    conn = store.connect(paths.db)
    if rebuild:
        store.reset(conn)

    pending = conn.execute("""
        SELECT sf.id, sf.path, m.message_id, m.warehouse, m.report_date, m.sent_at
        FROM source_files sf JOIN messages m USING (message_id)
        WHERE sf.loaded = 0 ORDER BY m.sent_at, sf.id
    """).fetchall()
    by_msg = defaultdict(list)
    for row in pending:
        by_msg[(row["sent_at"] or "", row["message_id"], row["warehouse"], row["report_date"])].append(row)

    stats = {"files": 0, "rows": 0, "issues": 0, "superseded": 0}
    now = datetime.now().isoformat(timespec="seconds")
    for (sent_at, mid, code, report_date), files in sorted(by_msg.items()):
        same_day = conn.execute("""
            SELECT sf.id, m.sent_at FROM source_files sf JOIN messages m USING (message_id)
            WHERE m.warehouse = ? AND m.report_date = ? AND m.message_id <> ? AND sf.loaded = 1 AND sf.superseded = 0
        """, (code, report_date, mid)).fetchall()

        if any((r["sent_at"] or "") > sent_at for r in same_day):       # 已有較新的報表 → 這封作廢
            conn.executemany("UPDATE source_files SET loaded=1, superseded=1, loaded_at=? WHERE id=?",
                             [(now, f["id"]) for f in files])
            stats["superseded"] += len(files)
            continue
        older = [r["id"] for r in same_day]                     # 這封較新 → 舊的作廢
        store.delete_by_files(conn, older)
        conn.executemany("UPDATE source_files SET superseded=1 WHERE id=?", [(i,) for i in older])
        stats["superseded"] += len(older)

        wh = cfg.by_code(code)
        for f in files:
            try:
                results = parse_file(paths.data / f["path"], wh, cfg)
            except Exception as e:  # 單一檔案壞掉不影響其他檔案
                conn.execute("INSERT INTO parse_issues VALUES (?,?,?)", (f["id"], None, f"讀檔失敗：{e}"))
                stats["issues"] += 1
                results = []
            for res in results:
                for r in res.rows:
                    r.update(warehouse=code, report_date=report_date, source_file_id=f["id"], source_sheet=res.sheet)
                if res.kind and res.rows:
                    store.insert_rows(conn, res.kind, res.rows)
                    stats["rows"] += len(res.rows)
                conn.executemany("INSERT INTO parse_issues VALUES (?,?,?)",
                                 [(f["id"], res.sheet, msg) for msg in res.issues])
                stats["issues"] += len(res.issues)
            conn.execute("UPDATE source_files SET loaded=1, loaded_at=? WHERE id=?", (now, f["id"]))
            stats["files"] += 1
    conn.commit()
    conn.close()
    return stats
