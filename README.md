# Personal AI Studio

本機工程工作台。透過瀏覽器管理專案、任務、驗收證據、決策與核准紀錄，並為 AI 協作者產生人工交接文字。以 React、TypeScript、FastAPI 與 SQLite 實作。

## Windows 快速開始

使用 Python 3.12.10、Node.js 22.15.0 和 npm 10.9.2。在專案根目錄執行：

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe --version
.\BUILD_STUDIO.cmd
.\START_STUDIO.cmd
```

第一步選用的 Python 必須是 3.12.10。若同時安裝不同修訂版本，請用 3.12.10 的執行檔建立虛擬環境。

開啟 [本機工作台](http://127.0.0.1:8765)。首次啟動時，程式會建立 `data/studio.db` 並寫入預設工具登錄。可從「系統設定」備份或停止服務，也可執行 `STOP_STUDIO.cmd` 停止服務。

## 測試與操作

```powershell
.\RUN_TESTS.cmd
```

腳本執行後端測試、TypeScript 型別檢查、Vite 建置及使用獨立資料庫的 API 端到端測試。操作流程見 [驗收指引](使用者操作驗收指引.txt)。資料與行為契約見 [功能規格](docs/SPEC.md)。
