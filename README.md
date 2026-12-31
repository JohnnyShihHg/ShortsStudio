# Shorts Studio（短片剪輯工作台）

把「**東森 AI 說故事**」長片（16:9 成品＋劇本）一站式變成 **45–180 秒（常見 45–60 秒）的 9:16 Short** 的**免安裝綠色桌面工具（`ShortsStudio_Portable`）**。
支援**雙主力模式**：**① 原片精華濃縮（提取劇本精華、直接沿用原片口白與配樂直通粗剪預覽）** 與 **② 重寫／混編旁白（MiniMax TTS 配音＋SUNO 配樂對齊）**；自動產生**免費版剪映（6.0～最新版）相容草稿**、**一鍵補鏡截圖＋Flow `Veo 3.1-Lite` 提示詞包**與 **9:16 成品 mp4／SRT**。

> 專案代號：`shorts-studio`　｜　建立：2026-12-30　｜　目前階段：**P0 基礎與技術驗證**

## 使用者

| 角色 | 說明 |
|---|---|
| 剪輯同事（主要使用者） | **不懂技術**。主流程要能用按鈕完成，對話是加分 |
| 工程（專案負責人） | 安裝、設定、維護；AutoSub 字幕工具作者 |
| 開發 AI（Neon） | 依 `AGENTS.md` 與 `tasks/` 開發 |

## 一句話架構

**核心引擎（Python `ToolRegistry` 雙接頭，無 UI）＋ 獨立桌面外殼**：
- **P1–P2 獨立桌面 MVP（主外殼）**：Tauri v2（WebView2）桌面視窗呈現完整海報介面（`docs/08`，無傳統聊天室氣泡牆，僅極簡輸入線＋副導紅筆提案）；手動操作經本機 HTTP API 直連引擎（零延遲、無 AI 亦可獨立完成）；AI 能力由背景**託管官方 CLI 執行期**（`claude`／`codex`／`gemini` CLI，官方瀏覽器 OAuth 登入使用訂閱流量）透過**本機 MCP 伺服器**呼叫同一組工具。同一個 MCP 伺服器亦直接相容 Antigravity 外掛供工程開發除錯。
- **P3 進階擴充**：企業統一計費 API Key／Vertex AI Google OAuth 直連 `ToolRegistry`、自動更新與程式碼簽章、主動品管紅筆提醒。
- 系列外觀（`series/*.yaml`：台標、字幕樣式、遮罩、節奏）與快捷按鈕提示詞皆為設定檔；產出物以 `based_on` 追蹤過期狀態。
- 交付物：**剪映草稿**（主要）＋ SRT／mp4（備案）。語音引擎沿用 AutoSub（sherpa-onnx，CPU）。

## 文件導覽

| 文件 | 內容 |
|---|---|
| [AGENTS.md](AGENTS.md) | **給 Neon 的開發規則**，每次開工先讀 |
| [docs/notes/2026-12-30-share-survey.md](docs/notes/2026-12-30-share-survey.md) | **同事實際流程調查**（最重要的背景） |
| [docs/00-vision.md](docs/00-vision.md) | 目標、主流程、非目標 |
| [docs/01-architecture.md](docs/01-architecture.md) | 分層、外掛 → 獨立 App、目錄、跨電腦 |
| [docs/02-workflow-engine.md](docs/02-workflow-engine.md) | 輕量流程協調、系列模板與過期追蹤 |
| [docs/03-data-model.md](docs/03-data-model.md) | 資料結構 |
| [docs/04-mcp-tools.md](docs/04-mcp-tools.md) | MCP 工具與 UI 介面 |
| [docs/05-preference-learning.md](docs/05-preference-learning.md) | 偏好學習 |
| [docs/06-packaging.md](docs/06-packaging.md) | 安裝包與部署 |
| [docs/07-roadmap.md](docs/07-roadmap.md) | 階段與關卡 |
| [docs/08-ux-design.md](docs/08-ux-design.md) | **介面與體驗設計**（明亮、海報感、不要 AI 味） |
| [docs/adr/](docs/adr/) | 決策紀錄（最新：ADR-0010） |
| [tasks/](tasks/) | **各階段任務** |
| [DEVLOG.md](DEVLOG.md) | 開發日誌 |

## 外部資源（唯讀）

| 資源 | 位置 |
|---|---|
| 同事工作資料夾（劇本、長片、Short 草稿、口白、素材） | `\\10.3.19.234\給12樓攝影中心\攝影暫存區\羅令媛`（**只讀，絕不寫入**） |
| AutoSub（可攜版） | 同上 `\AutoSub_Portable` |
| 剪映字幕樣式 | 同上 `\【東森AI說故事】\YT影片-排播\Shorts-設定.txt` |
| 台標素材 | 同上 `\【壓框素材】`、`\【東森AI說故事】\shorts-壓霸位置-*.png` |

## 使用者決定紀錄

| # | 問題 | 決定／狀態 |
|---|---|---|
| Q1 | 輸出比例 | ✅ 9:16（母帶 16:9） |
| Q3 | 選圖範圍 | ✅ 主要從長片挑；外部素材入口（Flow／Gemini 補鏡頭） |
| Q4 | 測試樣本 | ✅ 共用資料夾已有大量歷史資料（見上） |
| Q5 | 字幕 | ✅ 字幕在剪映；我們產生的剪映草稿會預先放好字幕（依 AutoSub 對齊），另附 SRT |
| Q6 | AI 登入與付費方式 | ✅ **ADR-0009**：P1 桌面端背景託管官方 CLI（`claude`／`codex`／`gemini`）走官方 OAuth 吃訂閱流量；企業 API／Vertex AI 直連列 P3 選配 |
| Q7 | AI 標示 | ✅ 系列台標含「AI示意」 |
| Q8 | 乾淨母帶 | ✅ 拿不到 → 一律遮蔽燒入字幕 |
| Q9／Q10 | 聲音與雙作業模式 | ✅ **2026-12-31 訪談定案（ADR-0010）**：兩種主力並重——**(A) 原片精華濃縮**（45–60s，上限 180s 超長拆 EP2，直接用原片口白＋原片配樂）与 **(B) 重寫／混編旁白**（新配音＋**SUNO** 配樂） |
| Q11 | 上字工具 | ✅ 剪映 |
| Q12 | 濃縮 | ✅ AI 先擬口白、同事修正；需可音畫錯開 |
| Q13 | 關鍵時刻 | ✅ 不做 |
| Q14 | AutoSub | ✅ 原始碼 `D:\AutoSub`（GitHub `JohnnyShihHg/AutoSub`）：`core/aligner.py`、`asr_engine.py`、`txt_parser.py` 可沿用；本專案**不直接改** AutoSub |
| Q15 | 系列素材 | ✅ 在【壓框素材】；結尾卡原始檔待確認 |
| Q16 | 口白配音用什麼 TTS | ✅ **2026-12-31 訪談定案**：原片原聲 或 **MiniMax Text-to-Speech**（配樂用原片或 **SUNO**） |
| Q17 | 同事電腦與剪映版本 | ✅ **2026-12-31 訪談定案**：**Intel 第四代處理器（i5-4570 等級）**；跨多台 Windows 皆用**剪映免費版（同時有舊版 6.0 與最新版）** → 嚴禁 VIP 特效遮罩，優先交付**免安裝綠色版 `ShortsStudio_Portable`** |
| Q18 | 介面風格 | ✅ 明亮、電影海報感、不要 AI 味、不要卡片與說明 → [docs/08-ux-design.md](docs/08-ux-design.md) |
| Q19 | 第一個試做案例 | ✅ 《天秤之下：死者之書的審判》（長片已完成），以同事是否喜歡為驗收 |
| Q20 | 剪接節奏 | ✅ **比同事現行稍快一點**（不要超快）：預設 standard，可見鏡頭平均約 2.2 秒（同事約 2.5–3 秒）；可切換快／緩 |

> 明天要問同事的問題：[docs/questions-for-editor.md](docs/questions-for-editor.md)
