"""SQLite 儲存層。"""
import sqlite3
from pathlib import Path

from .schema import FIELDS, TRACE

_TYPES = {"qty": "REAL", "source_file_id": "INTEGER", "source_row": "INTEGER"}


def _table_ddl(kind: str) -> str:
    cols = TRACE[:2] + FIELDS[kind] + TRACE[2:]
    body = ",\n  ".join(f"{c} {_TYPES.get(c, 'TEXT')}" for c in cols)
    return (f"CREATE TABLE IF NOT EXISTS {kind} (\n  id INTEGER PRIMARY KEY,\n  {body}\n);\n"
            f"CREATE INDEX IF NOT EXISTS ix_{kind}_wh_date ON {kind}(warehouse, report_date);\n")


DDL = "".join(_table_ddl(k) for k in FIELDS) + """
CREATE TABLE IF NOT EXISTS messages (
  message_id  TEXT PRIMARY KEY,
  sender      TEXT,
  subject     TEXT,
  sent_at     TEXT,
  warehouse   TEXT,
  report_date TEXT,
  status      TEXT,        -- ok / unknown_sender / no_attachment
  ingested_at TEXT
);
CREATE TABLE IF NOT EXISTS source_files (
  id          INTEGER PRIMARY KEY,
  message_id  TEXT REFERENCES messages(message_id),
  path        TEXT UNIQUE,
  loaded      INTEGER NOT NULL DEFAULT 0,
  superseded  INTEGER NOT NULL DEFAULT 0,   -- 同倉同日有較新的信（更正報表）
  loaded_at   TEXT
);
CREATE TABLE IF NOT EXISTS parse_issues (
  source_file_id INTEGER,
  sheet          TEXT,
  message        TEXT
);
CREATE TABLE IF NOT EXISTS reconciliation (
  as_of     TEXT,
  warehouse TEXT,
  item_key  TEXT,
  item_no   TEXT,
  wh_qty    REAL,
  erp_qty   REAL,
  diff      REAL,
  status    TEXT            -- match / qty_mismatch / erp_only / wh_only
);
"""


def connect(db: Path) -> sqlite3.Connection:
    db.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    conn.executescript(DDL)
    return conn


def insert_rows(conn, kind: str, rows: list[dict]) -> None:
    cols = TRACE[:2] + FIELDS[kind] + TRACE[2:]
    sql = f"INSERT INTO {kind} ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})"
    conn.executemany(sql, [tuple(r.get(c) for c in cols) for r in rows])


def delete_by_files(conn, file_ids: list[int]) -> None:
    if not file_ids:
        return
    marks = ",".join("?" * len(file_ids))
    for kind in FIELDS:
        conn.execute(f"DELETE FROM {kind} WHERE source_file_id IN ({marks})", file_ids)
    conn.execute(f"DELETE FROM parse_issues WHERE source_file_id IN ({marks})", file_ids)


def reset(conn) -> None:
    """--rebuild：清掉解析結果，保留已擷取的信件與附件，重新解析。"""
    for kind in FIELDS:
        conn.execute(f"DELETE FROM {kind}")
    conn.execute("DELETE FROM parse_issues")
    conn.execute("UPDATE source_files SET loaded = 0, superseded = 0, loaded_at = NULL")
    conn.commit()
