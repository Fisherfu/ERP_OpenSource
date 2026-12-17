"""擷取信件：收件匣（.eml）→ 判定倉庫 → 存下附件（含解壓 ZIP）。

倉庫一律依「寄件者」判定，不猜檔名：多家倉庫常用同一套 WMS，
附件檔名可能一模一樣。不在主檔裡的寄件者不會被靜默略過，
而是記為 unknown_sender，出現在儀表板上等人確認。

Demo 從 data/inbox/*.eml 讀取；正式環境可用 fetch_imap() 先把信抓進收件匣。
"""
import hashlib
import imaplib
import os
import zipfile
from datetime import datetime
from email import policy
from email.parser import BytesParser
from email.utils import parseaddr, parsedate_to_datetime
from io import BytesIO
from pathlib import Path

from . import store
from .config import Config, Paths

ACCEPTED = {".xlsx", ".xlsm", ".csv"}


def _safe_name(name: str) -> str:
    name = Path(name.replace("\\", "/")).name          # 防 zip-slip：只取檔名
    return "".join("_" if ch in '<>:"/\\|?*' else ch for ch in name) or "unnamed"


def _save_attachment(data: bytes, filename: str, dest: Path) -> list[Path]:
    dest.mkdir(parents=True, exist_ok=True)
    if filename.lower().endswith(".zip"):
        saved = []
        with zipfile.ZipFile(BytesIO(data)) as zf:
            for info in zf.infolist():
                name = _safe_name(info.filename)
                if info.is_dir() or Path(name).suffix.lower() not in ACCEPTED:
                    continue
                out = dest / name
                out.write_bytes(zf.read(info))
                saved.append(out)
        return saved
    if Path(filename).suffix.lower() not in ACCEPTED:
        return []
    out = dest / _safe_name(filename)
    out.write_bytes(data)
    return [out]


def ingest(paths: Paths, cfg: Config) -> dict:
    paths.ensure()
    conn = store.connect(paths.db)
    seen = {r[0] for r in conn.execute("SELECT message_id FROM messages")}
    stats = {"new": 0, "files": 0, "unknown_sender": 0, "no_attachment": 0, "skipped": 0}

    for eml in sorted(paths.inbox.glob("*.eml")):
        msg = BytesParser(policy=policy.default).parsebytes(eml.read_bytes())
        mid = (msg["Message-ID"] or f"<{eml.name}>").strip()
        if mid in seen:
            stats["skipped"] += 1
            continue
        seen.add(mid)
        sender = parseaddr(str(msg["From"] or ""))[1].lower()
        subject = str(msg["Subject"] or "")
        sent = parsedate_to_datetime(msg["Date"]) if msg["Date"] else None
        wh = cfg.by_sender(sender)
        report_date = cfg.report_date(subject, sent)

        files: list[Path] = []
        if wh is None:
            status = "unknown_sender"
        else:
            folder = paths.attachments / wh.code / (report_date or "unknown") / hashlib.sha1(mid.encode()).hexdigest()[:10]
            for part in msg.iter_attachments():
                if part.get_filename():
                    files += _save_attachment(part.get_payload(decode=True), part.get_filename(), folder)
            status = "ok" if files else "no_attachment"

        conn.execute(
            "INSERT INTO messages VALUES (?,?,?,?,?,?,?,?)",
            (mid, sender, subject, sent.isoformat() if sent else None,
             wh.code if wh else None, report_date, status, datetime.now().isoformat(timespec="seconds")),
        )
        conn.executemany(
            "INSERT OR IGNORE INTO source_files (message_id, path) VALUES (?, ?)",
            [(mid, str(f.relative_to(paths.data))) for f in files],
        )
        stats["new"] += 1
        stats["files"] += len(files)
        if status != "ok":
            stats[status] += 1
    conn.commit()
    conn.close()
    return stats


def fetch_imap(paths: Paths, since: str) -> int:
    """（選用）從 IMAP 信箱把 since（YYYY-MM-DD）之後的信存進收件匣。

    連線資訊取自環境變數 INVHUB_IMAP_HOST / INVHUB_IMAP_USER / INVHUB_IMAP_PASSWORD。
    """
    paths.ensure()
    box = imaplib.IMAP4_SSL(os.environ["INVHUB_IMAP_HOST"])
    box.login(os.environ["INVHUB_IMAP_USER"], os.environ["INVHUB_IMAP_PASSWORD"])
    box.select("INBOX", readonly=True)
    imap_date = datetime.strptime(since, "%Y-%m-%d").strftime("%d-%b-%Y")
    _, data = box.search(None, "SINCE", imap_date)
    count = 0
    for num in data[0].split():
        _, parts = box.fetch(num, "(RFC822)")
        raw = parts[0][1]
        name = hashlib.sha1(raw).hexdigest()[:16] + ".eml"
        target = paths.inbox / name
        if not target.exists():
            target.write_bytes(raw)
            count += 1
    box.logout()
    return count
