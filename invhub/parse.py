"""報表解析：任意格式的 Excel／CSV → 統一 Schema 的資料列。

各倉庫報表的差異集中在三件事，這裡逐一處理：
1. 標題列不在第一列（上方有公司名稱、報表日期等抬頭）→ 逐列打分找出標題列。
2. 兩層標題（上層「數量」、下層「良品／不良品」）→ 偵測子標題列並合併。
3. 欄位名稱各說各話（簡繁、中英、有無空白）→ 正規化後查 columns.toml 的別名。
"""
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

from .config import Config, Warehouse
from .schema import DATE_FIELDS, FIELDS, REQUIRED
from .text import clean_cell, is_blank, norm_item, norm_label, to_iso_date, to_number

HEADER_SCAN_ROWS = 12


@dataclass
class SheetResult:
    sheet: str
    kind: str | None
    rows: list[dict] = field(default_factory=list)
    issues: list[str] = field(default_factory=list)


# ---------------------------------------------------------------- 讀檔
def read_tables(path: Path) -> list[tuple[str, pd.DataFrame]]:
    """回傳 [(工作表名稱, 不設標題的原始表格)]。CSV 以檔名當工作表名稱。"""
    suffix = path.suffix.lower()
    if suffix in (".xlsx", ".xlsm"):
        books = pd.read_excel(path, sheet_name=None, header=None, dtype=object, engine="openpyxl")
        return list(books.items())
    if suffix == ".csv":
        for enc in ("utf-8-sig", "cp950", "gb18030"):
            try:
                return [(path.stem, pd.read_csv(path, header=None, dtype=object, encoding=enc))]
            except UnicodeDecodeError:
                continue
        raise ValueError(f"無法判斷 CSV 編碼：{path.name}")
    raise ValueError(f"不支援的檔案格式：{path.name}")


# ---------------------------------------------------------------- 判斷種類
def classify(name: str, cfg: Config) -> str | None:
    label = norm_label(name)
    for kind, words in cfg.sheet_keywords.items():
        if any(w in label for w in words):
            return kind
    return None


# ---------------------------------------------------------------- 標題列
def _match(label: str, aliases: dict[str, set[str]]) -> str | None:
    if not label:
        return None
    for f, names in aliases.items():
        if label in names:
            return f
    return None


def _labels(raw: pd.DataFrame, r: int) -> list[str]:
    return [norm_label(v) for v in raw.iloc[r].tolist()]


def _ffill(labels: list[str]) -> list[str]:
    """合併儲存格只有最左格有值，往右補齊。"""
    out, last = [], ""
    for lab in labels:
        last = lab or last
        out.append(last)
    return out


def detect_header(raw: pd.DataFrame, aliases: dict[str, set[str]]) -> tuple[int, dict[str, int]] | None:
    """找出標題列。回傳 (資料起始列, {欄位: 欄號})；找不到時回傳 None。

    在前幾列中，選出能對應最多欄位、且至少含料號與數量的那一列。
    """
    best = None
    for r in range(min(HEADER_SCAN_ROWS, len(raw))):
        colmap = {}
        for c, lab in enumerate(_labels(raw, r)):
            f = _match(lab, aliases)
            if f and f not in colmap:
                colmap[f] = c
        if all(f in colmap for f in REQUIRED) and (best is None or len(colmap) > len(best[1])):
            best = (r, colmap)
    if best is None:
        return None

    r, colmap = best
    two_level = _two_level(raw, r, colmap, aliases)
    return two_level if two_level else (r + 1, colmap)


def _two_level(raw, r, colmap, aliases):
    """標題下一列若是全文字、且料號欄為空，視為子標題並合併上下兩層。"""
    if r + 1 >= len(raw):
        return None
    nxt = raw.iloc[r + 1].tolist()
    texts = [v for v in nxt if not is_blank(v)]
    if not texts or not is_blank(nxt[colmap["item_no"]]) or any(to_number(v) is not None for v in texts):
        return None

    parent, child = _ffill(_labels(raw, r)), _labels(raw, r + 1)
    merged = {}
    for c, (p, ch) in enumerate(zip(parent, child)):
        # 有子標題：先看子標題本身，再看「上層＋下層」；沒有子標題：沿用上層（垂直合併的欄）
        for cand in ([ch, p + ch] if ch else [p]):
            f = _match(cand, aliases)
            if f:
                merged.setdefault(f, c)
                break
    return (r + 2, merged) if all(f in merged for f in REQUIRED) else None


# ---------------------------------------------------------------- 資料列
def extract_rows(raw, start, colmap, kind, cfg: Config) -> tuple[list[dict], list[str]]:
    rows, issues = [], []
    for i in range(start, len(raw)):
        cells = raw.iloc[i].tolist()
        item = clean_cell(cells[colmap["item_no"]])
        if item is None or norm_label(item) in cfg.skip_words:
            continue
        rec = {f: clean_cell(cells[colmap[f]]) if f in colmap else None for f in FIELDS[kind]}
        qty = to_number(rec["qty"])
        if qty is None:
            issues.append(f"第 {i + 1} 列數量無法解析（{rec['qty']!r}），已略過")
            continue
        rec["qty"] = qty
        for f in DATE_FIELDS & rec.keys():
            rec[f] = to_iso_date(rec[f])
        for f in FIELDS[kind]:
            if f not in DATE_FIELDS and f != "qty" and rec[f] is not None:
                rec[f] = str(rec[f])
        rec["item_key"] = norm_item(rec["item_no"])
        rec["source_row"] = i + 1
        rows.append(rec)
    return rows, issues


def parse_file(path: Path, wh: Warehouse, cfg: Config) -> list[SheetResult]:
    results = []
    tables = read_tables(path)
    for sheet, raw in tables:
        kind = classify(sheet, cfg) or classify(path.stem, cfg)
        if kind is None and len(wh.kinds) == 1:
            kind = wh.kinds[0]
        res = SheetResult(sheet=sheet, kind=kind)
        results.append(res)
        if kind is None:
            res.issues.append("無法判斷報表種類（進／銷／存），已略過")
            continue
        trimmed = raw.dropna(how="all", axis=1)      # 去掉全空的欄，欄號才對得上
        found = detect_header(trimmed, cfg.aliases[kind])
        if found is None:
            res.issues.append(f"找不到含「料號」與「數量」的標題列（{kind}）")
            continue
        start, colmap = found
        res.rows, res.issues = extract_rows(trimmed, start, colmap, kind, cfg)
    return results
