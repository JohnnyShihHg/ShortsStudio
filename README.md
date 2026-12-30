# Shorts Studio（短片剪輯工作台）

把「**東森 AI 說故事**」長片（16:9 成品＋劇本）變成 **約 40 秒的 9:16 Short** 的本機工具。
**AI 擬口白 → 同事修改 → 配音 → AI 依口白挑鏡頭、定裁切 → 同事調整（按鈕／對話／手拖）→ 產生剪映草稿**，同事打開剪映收尾上字。

> 專案代號：`shorts-studio`　｜　建立：2026-12-30　｜　目前階段：**P0 基礎與技術驗證**

## 使用者

| 角色 | 說明 |
|---|---|
| 剪輯同事（主要使用者） | **不懂技術**。主流程要能用按鈕完成，對話是加分 |
| 工程（專案負責人） | 安裝、設定、維護；AutoSub 字幕工具作者 |
| 開發 AI（Neon） | 依 `AGENTS.md` 與 `tasks/` 開發 |

## 一句話架構

**核心引擎（Python，無 UI）＋ 可替換的外殼**：
- **P1–P2 外掛模式**：MCP 伺服器掛進 Antigravity，側欄 MCP App，**按鈕為主**（按鈕背後送預設指令給 AI）。
- **P3 獨立模式**：Tauri 桌面 App＋自帶聊天室，沿用同一核心與 UI；若 P1 試用顯示同事用 Antigravity 有困難，P3 提前。
- 流程（`workflows/*.yaml`）、系列外觀（`series/*.yaml`：台標、字幕樣式、遮罩）都是設定檔。
- 交付物：**剪映草稿**（主要）＋ mp4／SRT（備案）。語音引擎沿用 AutoSub（sherpa-onnx，CPU）。

## 文件導覽

| 文件 | 內容 |
|---|---|
| [AGENTS.md](AGENTS.md) | **給 Neon 的開發規則**，每次開工先讀 |
| [docs/notes/2026-12-30-share-survey.md](docs/notes/2026-12-30-share-survey.md) | **同事實際流程調查**（最重要的背景） |
| [docs/00-vision.md](docs/00-vision.md) | 目標、主流程、非目標 |
| [docs/01-architecture.md](docs/01-architecture.md) | 分層、外掛 → 獨立 App、目錄、跨電腦 |
| [docs/02-workflow-engine.md](docs/02-workflow-engine.md) | 流程引擎與 `ai-story-short-v1` |
| [docs/03-data-model.md](docs/03-data-model.md) | 資料結構 |
| [docs/04-mcp-tools.md](docs/04-mcp-tools.md) | MCP 工具與 UI 介面 |
| [docs/05-preference-learning.md](docs/05-preference-learning.md) | 偏好學習 |
| [docs/06-packaging.md](docs/06-packaging.md) | 安裝包與部署 |
| [docs/07-roadmap.md](docs/07-roadmap.md) | 階段與關卡 |
| [docs/08-ux-design.md](docs/08-ux-design.md) | **介面與體驗設計**（明亮、海報感、不要 AI 味） |
| [docs/adr/](docs/adr/) | 決策紀錄（最新：ADR-0008） |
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
| Q6 | P3 的 AI 供應商與付費 | ❓ P3 前決定 |
| Q7 | AI 標示 | ✅ 系列台標含「AI示意」 |
| Q8 | 乾淨母帶 | ✅ 拿不到 → 一律遮蔽燒入字幕 |
| Q9／Q10 | 聲音 | ✅ **修正**：Short 用**新寫的口白＋TTS＋配樂**（調查結果），原片聲音為次要選項 |
| Q11 | 上字工具 | ✅ 剪映 |
| Q12 | 濃縮 | ✅ AI 先擬口白、同事修正；需可音畫錯開 |
| Q13 | 關鍵時刻 | ✅ 不做 |
| Q14 | AutoSub | ✅ 原始碼 `D:\AutoSub`（GitHub `JohnnyShihHg/AutoSub`）：`core/aligner.py`、`asr_engine.py`、`txt_parser.py` 可沿用；本專案**不直接改** AutoSub |
| Q15 | 系列素材 | ✅ 在【壓框素材】；結尾卡原始檔待確認 |
| Q16 | 口白配音用什麼 TTS | ⏳ 可能是 Gemini 的？待問同事（[問題清單](docs/questions-for-editor.md)）；P1 先支援匯入 MP3 |
| Q17 | 同事電腦與剪映版本 | ⏳ 公司電腦規格低（AutoSub 以 i5-4570／內顯／8 GB 為目標）；版本待問 |
| Q18 | 介面風格 | ✅ 明亮、電影海報感、不要 AI 味、不要卡片與說明 → [docs/08-ux-design.md](docs/08-ux-design.md) |
| Q19 | 第一個試做案例 | ✅ 《天秤之下：死者之書的審判》（長片已完成），以同事是否喜歡為驗收 |
| Q20 | 剪接節奏 | ✅ **比同事現行稍快一點**（不要超快）：預設 standard，可見鏡頭平均約 2.2 秒（同事約 2.5–3 秒）；可切換快／緩 |

> 明天要問同事的問題：[docs/questions-for-editor.md](docs/questions-for-editor.md)
