# 看盤視窗

以 [富邦新一代 API](https://www.fbs.com.tw/TradeAPI/) 製作的本機看盤與下單工具。瀏覽器操作，可打包成單一 exe 帶到任何 Windows 電腦使用。

> ⚠️ 本程式可對真實帳戶下單。正式使用前請先在測試環境熟悉操作；損益計算為估算，請以券商對帳單為準。本專案非富邦官方軟體。

## 功能

| 頁籤 | 內容 |
|---|---|
| 看盤下單 | 加權指數、台指期近月（日盤/夜盤）、庫存持股即時行情與損益；證券（整股/零股、現股/融資/融券/現沖）與期貨（台指/小台/微台）下單、委託回報、刪單；收盤後預掛單，開盤自動送出 |
| 漲停雷達 | 全市場快照找出接近漲停的股票，依漲停時間排序；輸入金額一鍵「追漲停」 |
| ETF 折溢價 | 證交所預估淨值與折溢價、當日變化走勢、前 10 大持股 |
| 蛛網策略 | 網格交易：參數設定、歷史回測（損益、費用、最大回撤）、自動執行與停損 |

- 行情以 WebSocket 即時推播為主，斷線自動重連並改用 REST 輪詢
- 安全設計：每筆委託需確認、單筆與策略部位上限（`config.json`）、只接受本機連線、API 需自訂標頭防跨站送單

## 使用打包好的 exe

1. 把 `看盤視窗.exe` 放到一個資料夾，雙擊執行，瀏覽器會自動開啟 http://127.0.0.1:5001
2. 個人憑證（`身分證號.pfx`）放到 exe 旁的 `certs` 資料夾，或在登入頁輸入路徑
3. 測試環境免申請，登入頁選「測試環境」即可

詳細說明見 [使用說明.txt](使用說明.txt)。

## 開發

需求：Windows、Python 3.8–3.13（富邦 SDK 尚不支援 3.14）

```powershell
powershell -ExecutionPolicy Bypass -File setup.ps1    # 建立 .venv、安裝套件、下載富邦 SDK 與測試憑證
.venv\Scripts\python.exe app.py                        # 執行（http://127.0.0.1:5001）
powershell -ExecutionPolicy Bypass -File build.ps1    # 打包成 dist\看盤視窗.exe
```

| 檔案 | 說明 |
|---|---|
| `app.py` | Flask 路由與程式進入點 |
| `core.py` | 登入狀態、設定、版號、看盤資料整理 |
| `stream.py` | WebSocket 即時行情推播 |
| `trading.py` | 證券 / 期貨下單、委託查詢、刪單 |
| `preorder.py` | 收盤後預掛單排程 |
| `screener.py` | 漲停雷達 |
| `etf.py` | ETF 折溢價與持股 |
| `spider.py` | 蛛網（網格）策略：回測與自動執行 |
| `templates/`、`static/` | 網頁介面 |

## 不會上傳到 GitHub 的檔案

`config.json`、`data/`、`log/`（含身分證字號與帳號）、`certs/`、`*.pfx`、建置產物，見 [.gitignore](.gitignore)。
