"""統一 Schema：所有倉庫的報表都收斂成這三種表。

欄位定義只在這裡出現一次；資料庫 DDL、解析器與儀表板都由此取用。
"""

FIELDS = {
    "inbound":  ["txn_date", "doc_no", "customer", "item_no", "customer_item_no", "lot_no", "qty"],
    "outbound": ["txn_date", "doc_no", "customer", "item_no", "customer_item_no", "lot_no", "qty", "ship_to"],
    "stock":    ["customer", "item_no", "customer_item_no", "lot_no", "inbound_date", "qty"],
}

REQUIRED = ("item_no", "qty")
DATE_FIELDS = {"txn_date", "inbound_date"}

LABELS = {
    "inbound": "進（入庫）",
    "outbound": "銷（出庫）",
    "stock": "存（庫存）",
    "txn_date": "日期",
    "doc_no": "單號",
    "customer": "客戶",
    "item_no": "料號",
    "customer_item_no": "客戶料號",
    "lot_no": "批號",
    "qty": "數量",
    "ship_to": "收貨單位",
    "inbound_date": "入庫日期",
}

# 每筆資料都帶的追溯欄位：可從任何一列追回原始信件與儲存格位置。
TRACE = ["warehouse", "report_date", "item_key", "source_file_id", "source_sheet", "source_row"]
