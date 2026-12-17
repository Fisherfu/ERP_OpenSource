# invhub — 多倉庫進銷存整合 Demo

把外部物流倉每天寄來、格式各不相同的進出貨與庫存報表，自動整理成一份統一的進銷存資料，
與 ERP 庫存比對，並產生儀表板。

![儀表板截圖](docs/screenshot.png)

> 本 repo 的倉庫、客戶、料號、網域與數量**全部為虛構示範資料**。
> 線上看儀表板：下載 [`docs/index.html`](docs/index.html) 後直接用瀏覽器開啟（單一檔案、不需網路）。

## 解決什麼問題

貨放在多家第三方物流倉（3PL）的公司，常見的日常是：

- 每家倉庫每天用**自己的 WMS** 寄來報表，Excel、CSV、ZIP 都有；
  標題列可能在第 1 列也可能在第 4 列，欄位叫「料號」「物料编号」「Part No」各說各話。
- 有人每天打開十幾個附件，複製貼上整理成一張表。
- ERP 的庫存靠人工登打，和倉庫實際數字對不上時，很難查出差在哪。
- 某家倉庫哪天**沒寄**，往往要好幾天後才有人發現。

invhub 把這整段變成每天自動跑的流程：

| 步驟 | 做什麼 |
|---|---|
| 1. 擷取信件 | 讀取收件匣，**依寄件者**判定是哪家倉庫，存下附件並解壓 ZIP |
| 2. 建立資料庫 | 自動找出標題列、合併兩層標題、對應欄位別名，收斂成統一的進／銷／存 Schema |
| 3. ERP 比對 | 與 ERP 庫存逐料號比對：一致、數量不符、僅 ERP 有、僅倉庫有 |
| 4. 產生儀表板 | 單一 HTML：到件狀況、庫存趨勢、每日進出、比對結果、差異明細 |

```text
倉庫 A ─┐                                      ┌─▶ SQLite（進／銷／存，可追溯回原始信件）
倉庫 B ─┼─ email ─▶ ① 擷取 ─▶ ② 解析・正規化 ─┤
倉庫 C ─┘   (Excel/CSV/ZIP)                    └─▶ ③ ERP 比對 ◀── ERP 庫存快照（唯讀）
                                                        │
                                                        ▼
                                              ④ 儀表板 ＋ 執行摘要
```

## 快速開始

需要 Python 3.11 以上。

```bash
pip install -r requirements.txt
python -m invhub demo        # 產生 14 天的示範資料並跑完整流程
python -m invhub serve       # http://127.0.0.1:8080/dashboard.html
```

`demo` 會產生五家虛構倉庫的報表信件，刻意包含實務上會遇到的狀況：

| 倉庫 | 報表格式 | 刻意放入的狀況 |
|---|---|---|
| WH-A 青松物流 | 繁中 Excel，含合計列 | 某天早上寄錯、下午寄更正版 → 以較新的為準 |
| WH-B 藍海倉儲 | **簡體**、上方三列抬頭、料號不帶連字號 | |
| WH-C 北辰供應鏈 | 英文、**ZIP**、庫存表為**兩層標題**（Qty → Good / Hold） | 料號寫成 `pn 10023` |
| WH-D 白鷺快倉 | **只寄庫存 CSV**，數量含千分位 | |
| WH-E 遠山物流 | 自訂工作表名稱（進貨／出貨／存貨） | 最後兩天**沒寄** → 缺件；一筆數量寫「待確認」 |
| WH-F 南風冷鏈 | — | 主檔有列、來源尚未建立 → 待建立（不算缺件） |
| （不明） | — | 一封不在主檔裡的寄件者來信 → 列出待確認 |

ERP 端是 SQLite 模擬的庫存快照，包含人工登打常見的落差，以及一個沒有對應任何倉庫的委外加工庫別。

## 指令

```bash
python -m invhub seed [--days 14] [--end 2026-12-16]   # 只產生示範資料
python -m invhub ingest                                # 擷取收件匣
python -m invhub build [--rebuild]                     # 解析附件寫入資料庫（預設增量）
python -m invhub reconcile [--date 2026-12-16]         # ERP 比對，另輸出 Excel
python -m invhub dashboard [--out path.html]           # 產生儀表板
python -m invhub run                                   # 每日排程：以上四步依序執行
python -m invhub serve [--host 0.0.0.0] [--port 8080]  # 內網瀏覽儀表板
```

資料預設放在 `data/`，可用環境變數 `INVHUB_DATA` 指定其他位置。
**SQLite 請勿放在 Google Drive、OneDrive 等雲端同步資料夾**，同步機制不支援 SQLite 需要的檔案鎖，會造成資料庫毀損。

## 接上自己的倉庫與 ERP

**新增倉庫不必改程式**，只要編輯兩個設定檔：

- [`config/warehouses.toml`](config/warehouses.toml)：倉庫主檔，含寄件者、ERP 庫別對應，以及每日是否應回報。
- [`config/columns.toml`](config/columns.toml)：欄位別名。比對前標題會先正規化（全形轉半形、簡體轉繁體、
  轉小寫、去掉空白與標點），所以新格式通常只要多加幾個別名。

**收信**：Demo 讀的是 `data/inbox/*.eml`。正式環境可用 `invhub.ingest.fetch_imap()`，
從 IMAP 信箱把信抓進收件匣，連線資訊放在環境變數裡。

**ERP**：比對只需要 ERP 提供「某日的庫存快照（庫別、料號、數量）」。
在 [`invhub/erp.py`](invhub/erp.py) 實作 `stock_snapshot()` 即可，例如用唯讀帳號查 ERP 的庫存檔。

## 設計原則

- **ERP 只讀不寫**：ERP 仍是帳務的唯一來源，本系統只負責整理與比對。
- **依寄件者判定倉庫，不猜檔名**：多家倉庫常用同一套 WMS，附件檔名可能完全相同。
- **應到清單是明列的主檔**：若從「曾經寄過信的來源」反推，一家從沒寄過的倉庫永遠不會被列為缺件。
- **缺件的倉庫不納入比對**：否則 ERP 那邊的庫存會全部變成「僅 ERP 有」，看起來像大量差異。
- **不靜默略過**：不明寄件者、無法辨識的工作表、無法解析的數量，一律記錄並顯示在儀表板上。
- **同倉同日以最新一封為準**：倉庫寄更正報表時，舊資料自動作廢，不會重複計算庫存。
- **每筆資料可追溯**：都帶倉庫、報表日期、來源檔、工作表與列號，可追回原始信件。
- **排程一定有回報**：每個步驟在子程序中執行並設有時間上限，一步失敗不會中止後續步驟。

## 專案結構

```text
invhub/
├── __main__.py      # 命令列入口
├── config.py        # 讀取 config/*.toml、資料路徑
├── text.py          # 標題與料號正規化
├── schema.py        # 統一 Schema（唯一定義處）
├── ingest.py        # 擷取信件、判定倉庫、存附件
├── parse.py         # 標題列偵測、兩層標題、欄位對應
├── build.py         # 增量建庫、更正報表處理
├── store.py         # SQLite 儲存層
├── erp.py           # ERP 連接器介面＋模擬 ERP
├── reconcile.py     # 到件檢查、ERP 比對
├── dashboard.py     # 儀表板輸出與本機服務
├── pipeline.py      # 每日排程（逾時控制、執行摘要）
└── mock.py          # 示範資料產生器
config/              # 倉庫主檔、欄位別名
tests/               # 單元測試與端到端測試
docs/                # 示範儀表板與截圖
```

## 測試

```bash
python -m unittest discover -s tests -t .
```

## 授權

**未開放授權（All rights reserved）**。原始碼公開僅供瀏覽與評估，
未經書面同意不得重製、修改、散布或作商業使用。詳見 [LICENSE](LICENSE)。
如需導入、授權或合作，歡迎透過 GitHub 聯繫。
