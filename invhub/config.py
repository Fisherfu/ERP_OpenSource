"""設定與路徑。

倉庫主檔與欄位別名放在 config/*.toml，程式不寫死任何倉庫。
資料目錄預設為專案下的 data/，可用環境變數 INVHUB_DATA 指定。
SQLite 需要真正的檔案鎖，請勿放在雲端同步資料夾（Google Drive、OneDrive 等）。
"""
import os
import re
import tomllib
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

from .text import norm_label

ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = ROOT / "config"


@dataclass(frozen=True)
class Paths:
    data: Path

    @classmethod
    def from_env(cls) -> "Paths":
        return cls(Path(os.getenv("INVHUB_DATA", ROOT / "data")).resolve())

    @property
    def inbox(self) -> Path:
        return self.data / "inbox"

    @property
    def attachments(self) -> Path:
        return self.data / "attachments"

    @property
    def db(self) -> Path:
        return self.data / "warehouse.db"

    @property
    def erp_db(self) -> Path:
        return self.data / "erp_mock.db"

    @property
    def output(self) -> Path:
        return self.data / "output"

    @property
    def logs(self) -> Path:
        return self.data / "logs"

    def ensure(self) -> "Paths":
        for p in (self.inbox, self.attachments, self.output, self.logs):
            p.mkdir(parents=True, exist_ok=True)
        return self


@dataclass
class Warehouse:
    code: str
    name: str
    status: str
    senders: list[str]
    erp_locations: list[str]
    kinds: list[str] = field(default_factory=lambda: ["inbound", "outbound", "stock"])


@dataclass
class Config:
    warehouses: list[Warehouse]
    aliases: dict[str, dict[str, set[str]]]     # kind → field → 正規化後的別名
    sheet_keywords: dict[str, list[str]]        # kind → 正規化後的關鍵字
    skip_words: set[str]
    subject_pattern: re.Pattern
    erp: dict

    # ---- 查詢 ----
    def by_code(self, code: str) -> Warehouse | None:
        return next((w for w in self.warehouses if w.code == code), None)

    def by_sender(self, address: str) -> Warehouse | None:
        address = address.strip().lower()
        for w in self.warehouses:
            if address in (s.lower() for s in w.senders):
                return w
        return None

    def location_map(self) -> dict[str, str]:
        """ERP 庫別 → 倉庫代號。"""
        return {loc: w.code for w in self.warehouses for loc in w.erp_locations}

    def report_date(self, subject: str, sent: datetime | None) -> str | None:
        m = self.subject_pattern.search(subject or "")
        if m:
            try:
                return date(int(m[1]), int(m[2]), int(m[3])).isoformat()
            except ValueError:
                pass
        return sent.date().isoformat() if sent else None


def load_config(config_dir: Path = CONFIG_DIR) -> Config:
    wh = tomllib.loads((config_dir / "warehouses.toml").read_text(encoding="utf-8"))
    col = tomllib.loads((config_dir / "columns.toml").read_text(encoding="utf-8"))

    warehouses = [Warehouse(**w) for w in wh["warehouse"]]
    codes = [w.code for w in warehouses]
    if len(codes) != len(set(codes)):
        raise ValueError("warehouses.toml 有重複的倉庫代號")

    common = col.get("common", {})
    aliases = {}
    for kind in ("inbound", "outbound", "stock"):
        merged = {**common, **col.get(kind, {})}
        aliases[kind] = {f: {norm_label(a) for a in names} for f, names in merged.items()}

    return Config(
        warehouses=warehouses,
        aliases=aliases,
        sheet_keywords={k: [norm_label(x) for x in v] for k, v in col["sheet_keywords"].items()},
        skip_words={norm_label(x) for x in col["skip_rows"]["words"]},
        subject_pattern=re.compile(wh["report_date"]["subject_pattern"]),
        erp=wh.get("erp", {"type": "sqlite_mock"}),
    )
