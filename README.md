# Shorts Studio（短片剪輯工作台）

把「母帶 ＋ 腳本」變成 45 秒（可調）短片的本機剪輯工具。
同事決定主軸 → AI 拆分鏡 → 同事選圖排列（可用自然語言指揮 AI）→ 重新出片。

> 專案代號：`shorts-studio`　｜　建立日期：2026-12-30　｜　目前階段：**P0 基礎與技術驗證**

## 一句話架構

**核心引擎（Python，無 UI）＋ 可替換的「外殼」**：
- **P1–P2 外掛模式**：核心以 MCP 伺服器形式掛進 Antigravity，對話用 Antigravity，時間軸 UI 是 MCP App（側欄）。
- **P3 獨立模式**：Tauri 桌面 App，自帶聊天室與 AI 執行迴圈，**沿用同一個核心與同一套 UI 元件**。
- 剪輯流程以設定檔（`workflows/*.yaml`）定義，流程改變時新增／調整「階段」即可，不用改核心。

## 文件導覽

| 文件 | 內容 |
|---|---|
| [AGENTS.md](AGENTS.md) | **給開發 AI（Neon）的規則**，每次開工先讀 |
| [docs/00-vision.md](docs/00-vision.md) | 目標、使用者、主流程、非目標 |
| [docs/01-architecture.md](docs/01-architecture.md) | 分層架構、外掛 → 獨立 App 演進、目錄規劃、跨電腦設計 |
| [docs/02-workflow-engine.md](docs/02-workflow-engine.md) | 可調整的流程引擎（階段、產出物、擴充方式） |
| [docs/03-data-model.md](docs/03-data-model.md) | 專案、主軸、分鏡、時間軸等資料結構與版本遷移 |
| [docs/04-mcp-tools.md](docs/04-mcp-tools.md) | MCP 工具與 UI 介面規格 |
| [docs/05-preference-learning.md](docs/05-preference-learning.md) | 分鏡偏好學習 |
| [docs/06-packaging.md](docs/06-packaging.md) | 安裝包、跨電腦部署、硬體差異 |
| [docs/07-roadmap.md](docs/07-roadmap.md) | 各階段總覽與里程碑 |
| [docs/adr/](docs/adr/) | 架構決策紀錄 |
| [docs/notes/](docs/notes/) | 討論筆記 |
| [tasks/](tasks/) | **各階段任務清單**（開發依這裡進行） |
| [DEVLOG.md](DEVLOG.md) | 開發日誌 |

## 待使用者決定（會阻擋部分任務）

| # | 問題 | 影響任務 |
|---|---|---|
| Q1 | 輸出比例：9:16 直式（需人臉追蹤裁切）或 16:9 | P1-07、P2-09 |
| Q2 | 同事拆腳本／主軸的現有格式（Word？文稿 txt？有無範本） | P1-08 |
| Q3 | 「選圖」的範圍：只選母帶鏡頭，還是也含外部圖片／圖卡／B-roll 素材庫 | P1-05、P1-13 |
| Q4 | 提供 1–2 集真實母帶＋腳本＋同事做好的成品作為測試樣本 | P0-04、P1-17 |
| Q5 | 字幕／字卡是否在 P1 範圍 | P1-07、P2-08 |
| Q6 | P3 獨立版的 AI 供應商與付費方式（公司 Vertex AI？各自 API Key？） | P3-05 |
