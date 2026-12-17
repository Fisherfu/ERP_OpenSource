"""產生示範資料：虛構倉庫的報表信件（.eml）與模擬 ERP 庫存。

所有公司、網域、料號與數量皆為虛構。刻意放入實務上會遇到的狀況：

- 五種報表格式：繁中、簡中加抬頭列、英文 ZIP 加兩層標題、CSV、自訂工作表名稱
- 遠山物流最後兩天沒寄報表（缺件）
- 南風冷鏈在主檔中但來源尚未建立（pending）
- 一封不在主檔裡的寄件者來信（不明來源）
- 青松物流某天早上寄錯、下午寄更正版（以較新的為準）
- 一筆數量寫「待確認」的資料（解析問題）
- ERP 與倉庫之間的數量差異、單邊才有的料號、未對應倉庫的 ERP 庫別
"""
import csv
import io
import random
import shutil
import sqlite3
import zipfile
from datetime import date, datetime, timedelta, timezone
from email.message import EmailMessage
from email.utils import format_datetime

from openpyxl import Workbook

from .config import Paths

TZ = timezone(timedelta(hours=8))
TO = "inventory@demo-company.example"
CUSTOMERS = ["Contoso", "Fabrikam", "Northwind", "Adatum"]
SHIP_TO = ["台北營業所", "新竹工廠", "台中門市", "高雄發貨中心"]
XLSX = ("application", "vnd.openxmlformats-officedocument.spreadsheetml.sheet")


# ---------------------------------------------------------------- 模擬倉庫進出
class WarehouseSim:
    def __init__(self, rng: random.Random, items: list[dict], start: date):
        self.rng, self.items = rng, items
        self.lots: dict[tuple[str, str], dict] = {}
        for it in items:
            for k in range(rng.randint(1, 3)):
                self.lots[(it["item_no"], f"L{k:02d}{rng.randint(1000, 9999)}")] = {
                    "item": it, "qty": rng.randint(4, 60) * 50,
                    "inbound_date": start - timedelta(days=rng.randint(5, 120))}

    def step(self, d: date) -> dict:
        rng = self.rng
        inbound, outbound = [], []
        for n in range(rng.randint(2, 5)):
            it = rng.choice(self.items)
            lot = f"L{d:%y%m%d}{n:02d}"
            qty = rng.randint(2, 40) * 50
            self.lots[(it["item_no"], lot)] = {"item": it, "qty": qty, "inbound_date": d}
            inbound.append({"date": d, "doc": f"IN{d:%Y%m%d}{n + 1:03d}", "item": it, "lot": lot, "qty": qty})
        for n in range(rng.randint(3, 7)):
            avail = [k for k, v in self.lots.items() if v["qty"] > 0]
            if not avail:
                break
            key = rng.choice(avail)
            lot = self.lots[key]
            qty = min(lot["qty"], rng.randint(4, 30) * 50)
            lot["qty"] -= qty
            outbound.append({"date": d, "doc": f"OUT{d:%Y%m%d}{n + 1:03d}", "item": lot["item"],
                             "lot": key[1], "qty": qty, "ship_to": rng.choice(SHIP_TO)})
        self.lots = {k: v for k, v in self.lots.items() if v["qty"] > 0}
        stock = [{"item": v["item"], "lot": k[1], "qty": v["qty"], "inbound_date": v["inbound_date"]}
                 for k, v in sorted(self.lots.items())]
        return {"inbound": inbound, "outbound": outbound, "stock": stock}


# ---------------------------------------------------------------- 檔案輸出
def _xlsx(sheets: list[dict]) -> bytes:
    """sheets: [{name, rows, merges}]"""
    wb = Workbook()
    wb.remove(wb.active)
    for s in sheets:
        ws = wb.create_sheet(s["name"])
        for row in s["rows"]:
            ws.append(row)
        for rng in s.get("merges", []):
            ws.merge_cells(rng)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _fmt_a(day, d, sheet_names=("入庫明細", "出庫明細", "庫存明細"), title=None):
    """青松物流（繁中、標題在第一列、庫存附合計列）；遠山物流沿用此格式但工作表名不同。"""
    head = [[title]] if title else []
    ins = head + [["入庫日期", "入庫單號", "客戶", "料號", "客戶料號", "批號", "數量"]] + [
        [r["date"], r["doc"], r["item"]["customer"], r["item"]["item_no"], r["item"]["cust_no"], r["lot"], r["qty"]]
        for r in day["inbound"]]
    outs = head + [["出庫日期", "出庫單號", "客戶", "料號", "客戶料號", "批號", "數量", "收貨單位"]] + [
        [r["date"], r["doc"], r["item"]["customer"], r["item"]["item_no"], r["item"]["cust_no"], r["lot"], r["qty"], r["ship_to"]]
        for r in day["outbound"]]
    stock = head + [["客戶", "料號", "客戶料號", "批號", "入庫日期", "庫存數量"]] + [
        [r["item"]["customer"], r["item"]["item_no"], r["item"]["cust_no"], r["lot"], r["inbound_date"], r.get("raw_qty", r["qty"])]
        for r in day["stock"]]
    stock.append(["合計", None, None, None, None, sum(r["qty"] for r in day["stock"])])
    return [("daily_report_%s.xlsx" % f"{d:%Y%m%d}", _xlsx([
        {"name": sheet_names[0], "rows": ins}, {"name": sheet_names[1], "rows": outs},
        {"name": sheet_names[2], "rows": stock}]), XLSX)]


def _fmt_b(day, d):
    """藍海倉儲（簡體、上方三列抬頭、料號不帶連字號、日期為文字）。"""
    def pn(it):
        return it["item_no"].replace("-", "")
    head = [["蓝海仓储 每日报表"], ["报表日期：", f"{d:%Y/%m/%d}"], []]
    ins = head + [["收货日期", "收货单号", "货主", "物料编号", "批次号", "实收数量"]] + [
        [f"{r['date']:%Y/%m/%d}", r["doc"], r["item"]["customer"], pn(r["item"]), r["lot"], r["qty"]] for r in day["inbound"]]
    outs = head + [["发货日期", "发货单号", "货主", "物料编号", "批次号", "发货数量", "收货人"]] + [
        [f"{r['date']:%Y/%m/%d}", r["doc"], r["item"]["customer"], pn(r["item"]), r["lot"], r["qty"], r["ship_to"]]
        for r in day["outbound"]]
    stock = head + [["货主", "物料编号", "批次号", "库存数量"]] + [
        [r["item"]["customer"], pn(r["item"]), r["lot"], r["qty"]] for r in day["stock"]]
    return [(f"BS_{d:%Y%m%d}.xlsx", _xlsx([
        {"name": "收货明细", "rows": ins}, {"name": "发货明细", "rows": outs}, {"name": "库存", "rows": stock}]), XLSX)]


def _fmt_c(day, d, rng):
    """北辰供應鏈（英文、ZIP、庫存為兩層標題：Qty → Good / Hold、料號小寫加空白）。"""
    def pn(it):
        return it["item_no"].lower().replace("-", " ")
    ins = [["Receipt Date", "ASN No", "Customer", "Part No", "Lot No", "Received Qty"]] + [
        [r["date"], r["doc"], r["item"]["customer"], pn(r["item"]), r["lot"], r["qty"]] for r in day["inbound"]]
    outs = [["Ship Date", "Order No", "Customer", "Part No", "Lot No", "Shipped Qty", "Consignee"]] + [
        [r["date"], r["doc"], r["item"]["customer"], pn(r["item"]), r["lot"], r["qty"], r["ship_to"]] for r in day["outbound"]]
    stock = [["Customer", "Part No", "Customer Part No", "Lot No", "Inbound Date", "Qty", None],
             [None, None, None, None, None, "Good", "Hold"]] + [
        [r["item"]["customer"], pn(r["item"]), r["item"]["cust_no"], r["lot"], r["inbound_date"], r["qty"],
         rng.choice([0, 0, 0, 50, 100])] for r in day["stock"]]
    merges = ["A1:A2", "B1:B2", "C1:C2", "D1:D2", "E1:E2", "F1:G1"]
    book = _xlsx([{"name": "Inbound", "rows": ins}, {"name": "Outbound", "rows": outs},
                  {"name": "Stock", "rows": stock, "merges": merges}])
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(f"Inventory_Report_{d:%Y%m%d}.xlsx", book)
    return [(f"Inventory_Report_{d:%Y%m%d}.zip", buf.getvalue(), ("application", "zip"))]


def _fmt_d(day, d):
    """白鷺快倉（只寄庫存 CSV、UTF-8 BOM、數量含千分位）。"""
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["SKU", "Lot", "Customer", "On Hand"])
    for r in day["stock"]:
        w.writerow([r["item"]["item_no"], r["lot"], r["item"]["customer"], f"{r['qty']:,}"])
    return [(f"egret_stock_{d:%Y%m%d}.csv", buf.getvalue().encode("utf-8-sig"), ("application", "octet-stream"))]


def _email(sender_name, sender, subject, sent: datetime, mid: str, attachments) -> bytes:
    msg = EmailMessage()
    msg["From"] = f"{sender_name} <{sender}>"
    msg["To"] = TO
    msg["Subject"] = subject
    msg["Date"] = format_datetime(sent)
    msg["Message-ID"] = mid
    msg.set_content("您好，附件為本日報表，請查收。\n（本信為示範資料，由系統自動產生）")
    for name, data, (maintype, subtype) in attachments:
        msg.add_attachment(data, maintype=maintype, subtype=subtype, filename=name)
    return msg.as_bytes()


# ---------------------------------------------------------------- 主程式
def _items(rng: random.Random, n: int = 48) -> list[dict]:
    items = []
    for i in range(n):
        cust = CUSTOMERS[i % len(CUSTOMERS)]
        items.append({"item_no": f"PN-{10001 + i}", "customer": cust,
                      "cust_no": f"{cust[:3].upper()}-{rng.randint(1000, 9999)}"})
    return items


def _clean(paths: Paths) -> None:
    for p in (paths.inbox, paths.attachments, paths.output):
        if p.exists():
            shutil.rmtree(p)
    for p in (paths.db, paths.erp_db):
        p.unlink(missing_ok=True)


def seed(paths: Paths, days: int = 14, end: date | None = None, seed_value: int = 42) -> dict:
    end = end or (date.today() - timedelta(days=1))
    start = end - timedelta(days=days - 1)
    rng = random.Random(seed_value)
    _clean(paths)
    paths.ensure()

    items = _items(rng)
    pools = {code: rng.sample(items, 18) for code in ("WH-A", "WH-B", "WH-C", "WH-D", "WH-E", "WH-F")}
    sims = {code: WarehouseSim(rng, pools[code], start) for code in pools}
    spec = {
        "WH-A": ("青松物流", "reports@qingsong-3pl.example", "青松物流 進出存日報 {d:%Y-%m-%d}"),
        "WH-B": ("蓝海仓储", "noreply@bluesea-wms.example", "[蓝海WMS] 日报 {d:%Y%m%d}"),
        "WH-C": ("Beichen SCM", "wms@beichen-scm.example", "Beichen SCM Daily Inventory Report {d:%Y-%m-%d}"),
        "WH-D": ("Egret Hub", "stock@egret-hub.example", "Egret Hub stock {d:%Y.%m.%d}"),
        "WH-E": ("遠山物流", "edi@yuanshan-log.example", "遠山物流日報表_{d:%Y%m%d}"),
    }
    count = 0
    final = {}
    for i in range(days):
        d = start + timedelta(days=i)
        for code, sim in sims.items():
            day = sim.step(d)
            final[code] = day
            if code not in spec:
                continue                                   # WH-F：來源尚未建立，不寄信
            if code == "WH-E" and d > end - timedelta(days=2):
                continue                                   # 遠山物流最後兩天缺件
            name, sender, subj = spec[code]
            domain = sender.split("@")[1]
            sent = datetime(d.year, d.month, d.day, 6, rng.randint(0, 50), tzinfo=TZ) + timedelta(days=1)
            if code == "WH-A":
                files = _fmt_a(day, d)
            elif code == "WH-B":
                files = _fmt_b(day, d)
            elif code == "WH-C":
                files = _fmt_c(day, d, rng)
            elif code == "WH-D":
                files = _fmt_d(day, d)
            else:
                if i == days - 5 and day["stock"]:         # 一筆數量無法解析
                    day = {**day, "stock": [{**day["stock"][0], "raw_qty": "待確認"}] + day["stock"][1:]}
                files = _fmt_a(day, d, ("進貨", "出貨", "存貨"), title="遠山物流 日報表")

            if code == "WH-A" and i == days - 3 and day["stock"]:
                # 早上寄出的版本有一筆庫存打錯，下午寄更正版
                wrong = {**day, "stock": [{**day["stock"][0], "qty": day["stock"][0]["qty"] + 500}] + day["stock"][1:]}
                _write(paths, code, d, 1, _email(name, sender, subj.format(d=d), sent,
                                                 f"<{code}-{d:%Y%m%d}-1@{domain}>", _fmt_a(wrong, d)))
                sent = sent + timedelta(hours=9)
                _write(paths, code, d, 2, _email(name, sender, "【更正】" + subj.format(d=d), sent,
                                                 f"<{code}-{d:%Y%m%d}-2@{domain}>", files))
                count += 2
                continue
            _write(paths, code, d, 1, _email(name, sender, subj.format(d=d), sent,
                                             f"<{code}-{d:%Y%m%d}-1@{domain}>", files))
            count += 1

    # 不在主檔中的寄件者
    promo = _xlsx([{"name": "價目表", "rows": [["方案", "月租"], ["棧板倉儲", 1200]]}])
    _write(paths, "UNKNOWN", end, 1, _email(
        "某倉儲業務", "sales@random-vendor.example", f"年終倉儲優惠方案 {end:%Y-%m-%d}",
        datetime(end.year, end.month, end.day, 10, 0, tzinfo=TZ) + timedelta(days=1),
        f"<promo-{end:%Y%m%d}@random-vendor.example>", [("price_list.xlsx", promo, XLSX)]))
    count += 1

    erp_rows = _erp(rng, final, items, end, paths)
    return {"emails": count, "start": start.isoformat(), "end": end.isoformat(), "erp_rows": erp_rows}


def _write(paths: Paths, code: str, d: date, seq: int, data: bytes) -> None:
    (paths.inbox / f"{d:%Y%m%d}_{code}_{seq}.eml").write_bytes(data)


def _erp(rng: random.Random, final: dict, items: list[dict], end: date, paths: Paths) -> int:
    """依各倉最後一天的真實庫存產生 ERP 快照，再加入人工登打常見的落差。"""
    locations = {"WH-A": "L100", "WH-B": "L200", "WH-C": "L300", "WH-D": "L400", "WH-E": "L500", "WH-F": "L600"}
    rows = []
    for code, loc in locations.items():
        totals: dict[str, float] = {}
        for r in final[code]["stock"]:
            totals[r["item"]["item_no"]] = totals.get(r["item"]["item_no"], 0) + r["qty"]
        for item_no, qty in totals.items():
            x = rng.random()
            if x < 0.80:
                rows.append((loc, item_no, qty))
            elif x < 0.92:
                rows.append((loc, item_no, max(0, qty + rng.choice([-1, 1]) * rng.randint(1, 10) * 50)))
            # 其餘：ERP 漏登（僅倉庫有）
        others = [it["item_no"] for it in items if it["item_no"] not in totals]
        for item_no in rng.sample(others, 2):              # ERP 有、倉庫沒有
            rows.append((loc, item_no, rng.randint(2, 20) * 50))
    for item_no in rng.sample([it["item_no"] for it in items], 5):
        rows.append(("L900", item_no, rng.randint(2, 20) * 50))   # 委外加工庫：未對應任何倉庫

    conn = sqlite3.connect(paths.erp_db)
    conn.executescript("""
        DROP TABLE IF EXISTS erp_stock;
        CREATE TABLE erp_stock (snapshot_date TEXT, location TEXT, item_no TEXT, qty REAL);
    """)
    conn.executemany("INSERT INTO erp_stock VALUES (?,?,?,?)", [(end.isoformat(), *r) for r in rows])
    conn.commit()
    conn.close()
    return len(rows)
