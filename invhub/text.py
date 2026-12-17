"""文字正規化：標題比對與料號比對共用。"""
import math
import re
import unicodedata
from datetime import date, datetime

# 報表標題常見的簡體字。只收標題會用到的字，不做全文轉換。
_S2T = str.maketrans(
    "编号数库货发户单仓码称规产实质种类际计总进务厂报认态",
    "編號數庫貨發戶單倉碼稱規產實質種類際計總進務廠報認態",
)
_LABEL_NOISE = re.compile(r"[\s_\-:：()（）/.#\[\]【】]+")
_ITEM_NOISE = re.compile(r"[^0-9A-Z]+")


def is_blank(v) -> bool:
    return v is None or (isinstance(v, float) and math.isnan(v)) or str(v).strip() == ""


def norm_label(v) -> str:
    """標題正規化：全形→半形、簡→繁、小寫、去空白與標點。"""
    if is_blank(v):
        return ""
    s = unicodedata.normalize("NFKC", str(v)).translate(_S2T).lower()
    return _LABEL_NOISE.sub("", s)


def norm_item(v) -> str:
    """料號比對鍵：`pn 10023`、`PN-10023`、`ＰＮ10023` 都視為 `PN10023`。"""
    if is_blank(v):
        return ""
    return _ITEM_NOISE.sub("", unicodedata.normalize("NFKC", str(v)).upper())


def clean_cell(v):
    """儲存格 → 乾淨的值：空白變 None，整數型的浮點數去掉 `.0`。"""
    if is_blank(v):
        return None
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    if isinstance(v, (datetime, date)):
        return v
    return str(v).strip()


def to_number(v):
    if is_blank(v):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = unicodedata.normalize("NFKC", str(v)).replace(",", "").strip()
    try:
        return float(s)
    except ValueError:
        return None


def to_iso_date(v):
    if is_blank(v):
        return None
    if isinstance(v, datetime):
        return v.date().isoformat()
    if isinstance(v, date):
        return v.isoformat()
    s = unicodedata.normalize("NFKC", str(v)).strip()
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%Y.%m.%d", "%Y%m%d", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(s, fmt).date().isoformat()
        except ValueError:
            pass
    return None
