# 01 架構

> 依 [ADR-0009](adr/0009-standalone-cli-oauth-slim-workflow.md) 更新：P1 直接採用**獨立桌面視窗**為主外殼，核心透過 **`ToolRegistry` 雙接頭**同時服務前端手動操作（本機 HTTP API）與背景託管的**官方 CLI 執行期**（`claude`／`codex`／`gemini` OAuth 訂閱登入，走本機 MCP）；同時天然保留 Antigravity 外掛相容性。

## 1. 分層

```mermaid
flowchart TB
  subgraph Shell["外殼層（獨立桌面優先 ＋ 開發外掛相容）"]
    direction LR
    D["主外殼（P1–P2）：獨立桌面視窗 (Tauri v2 / WebView2)"]
    CLI["背景託管官方 CLI (claude / codex / gemini) — 官方 OAuth 吃訂閱流量"]
    AG["開發／進階外殼：Antigravity MCP 外掛"]
  end
  subgraph UI["UI 元件 ui/（React，海報工作台，無聊天室氣泡牆）"]
    V["四步驟分頁：口白 / 配音 / 剪接 / 交付 ＋ 副導紅筆提案"]
    HB["HostBridge 介面：HttpHostBridge（桌面／瀏覽器）｜ExtAppsBridge（選配）"]
  end
  subgraph Engine["核心引擎 engine/（Python，無 UI）"]
    API["http / mediaserver：本機狀態 API、SSE 事件推播、影音 Range 串流（需 token）"]
    MCP["mcp/：本機 MCP 伺服器（stdio ＋ streamable HTTP，工具固定全註冊）"]
    TR["core/tool_registry：統一工具註冊表（Pydantic 驗證、locked 保護、白話錯誤）"]
    RT["runtime/：官方 CLI 執行期託管（登入引導、按需喚醒、閒置釋放）"]
    ST["stages/：ingest / narrate / voice / arrange / deliver"]
    CORE["core/：專案存取、Command Bus、事件紀錄、schema 與 migration、過期追蹤"]
    MEDIA["media/：單次讀母帶代理檔、既有 SRT／底部差異 OCR、鏡頭切分、對齊、備案出片"]
    SRCH["search/ & prefs/：搜尋排序與偏好學習"]
    HW["hw/：硬體偵測與資源限制"]
  end

  D --> V --> HB --> API
  HB -- "需要副導 AI 時送出指令" --> RT --> CLI
  CLI -- "MCP 工具呼叫" --> MCP
  AG -- "MCP 工具呼叫" --> MCP
  API --> TR
  MCP --> TR
  TR --> ST --> CORE
  ST --> MEDIA --> HW
  ST --> SRCH
```

**核心原則**：
1. **所有功能只寫一次**：登記在 `ToolRegistry`，前端手動操作走本機 HTTP 直連（0 毫秒協定繞路，無 AI 也能從頭剪到出剪映草稿），AI 操作走本機 MCP 進同一個 `ToolRegistry`。
2. **合規吃個人／團隊訂閱 OAuth**：不自行冒用 OAuth Token 直打模型商未開放端點，而是比照 `shioaji-pro-app` 模式，由引擎 `runtime/` 在背景呼叫正版官方 `claude`、`codex` 或 `gemini` CLI 子行程（JSON 串流模式），掛載本機 MCP 與 `plugin/skills/` 執行任務。P3 可再加掛公司 Vertex AI / API Key 直連 `ToolRegistry` 的轉接器。

## 2. 桌面主模式與開發外掛模式對照

| 面向 | 獨立桌面主模式（P1 直接交付同事） | Antigravity 外掛模式（工程除錯／重度使用者） |
|---|---|---|
| 視窗與版面 | Tauri v2（WebView2）完整視窗（開發期亦可用瀏覽器開 `127.0.0.1`），1280px 海報版面完整舒展 | Antigravity 對話 ＋ 本機 MCP 工具 |
| AI 互動呈現 | **無聊天室氣泡牆**（依 `docs/08`）：僅快捷動詞按鈕＋「對這一顆說點什麼…」輸入線，結果呈現為**副導紅筆提案**或時間軸變更 | Antigravity 原生對話窗 |
| AI 登入與費用 | 背景託管官方 `claude`／`codex`／`gemini` CLI，一鍵開瀏覽器完成官方 OAuth，吃既有訂閱額度 | 使用者自己的 Antigravity 訂閱 |
| 手動操作路徑 | `HttpHostBridge` 直打引擎本機 HTTP API → `ToolRegistry` → `Command Bus` | 同左（若開本機畫面）或透過 MCP 工具 |
| 規則載入 | `plugin/skills/*/SKILL.md` 自動餵給官方 CLI | 同一批 `plugin/skills/*/SKILL.md` |

### HostBridge 介面（UI 只依賴這層）

```ts
export interface AiStatus {
  state: "idle" | "running" | "error";
  provider?: "claude" | "codex" | "gemini" | "api";
  summary?: string;                 // 例：「副導正在挑選第 3 段候選畫面…」
}

export interface HostBridge {
  callTool(name: string, args: Record<string, unknown>): Promise<ToolResult>;
  sendPrompt(text: string, context?: ContextItem[]): Promise<void>; // 觸發背景副導 AI
  onStateChanged(cb: (snapshot: StudioSnapshot) => void): () => void; // SSE 即時同步狀態與紅筆提案
  onAiStatusChanged(cb: (status: AiStatus) => void): () => void;    // 防止盲等與重複連點
  mediaUrl(assetId: string, kind: "proxy" | "thumb" | "audio"): string;
  capabilities(): HostCapabilities;
}
```

## 3. 行程與資源模型（針對 8 GB 舊電腦最佳化）

- **常駐主行程**：桌面外殼啟動 `shorts-studio-engine serve` 作為 sidecar，僅綁定 `127.0.0.1:<隨機埠>`（附啟動隨機 token），同時提供：
  1. `/api/*`：UI 狀態讀取、手動操作（直連 `ToolRegistry`）、SSE 狀態推播；
  2. `/media/*`：支援 `Accept-Ranges: bytes`（HTTP `206`）的代理影片、音檔與縮圖串流；
  3. `/mcp`（或 `shorts-studio-engine mcp` stdio）：供官方 CLI 執行期與外部 MCP 客戶端連線。
- **按需喚醒與記憶體保護**：
  - 官方 CLI 子行程（`claude`／`codex`／`gemini`）**只在按下 AI 動詞按鈕或送出指令時喚醒**，任務完成閒置後即結束行程，不常駐搶佔記憶體。
  - `sherpa-onnx`（配音對齊）與 `RapidOCR`（無 SRT 時的字幕條辨識）**隨用隨載、跑完立刻卸載（釋放 ONNX Session）**，使引擎待機記憶體維持在 ~100 MB 等級。
  - 長時間媒體工作（代理檔轉檔、切鏡）在背景工作佇列以 Windows `BELOW_NORMAL_PRIORITY_CLASS` 與限制執行緒（`threads=2`）執行，不卡死桌面與剪映。
- **單一寫入鎖**：同一專案資料夾以 `.lock` 保證同時僅一個引擎實例可寫入。

## 4. 目錄規劃

```
engine/                 Python 套件 shorts_studio（uv 專案，PyInstaller --onedir 打包）
  shorts_studio/
    core/               project、tool_registry、commands、events、schemas、migrations
    runtime/            cli_runner（託管 claude / codex / gemini CLI 登入與無頭呼叫）
    stages/             ingest、narrate、voice、arrange（含確定性 build_timeline）、deliver
    media/              proxy、scenes、sheets、script_docx、ocr、lines、align、annotate、reframe、render、qc
    search/             index、scorers/
    prefs/              events → stats → rules
    mcp/                server（薄轉接 ToolRegistry，固定工具清單）
    httpserver/         本機 REST + SSE + Range mediaserver（僅 127.0.0.1 + token）
    hw/                 硬體與剪映環境偵測
    vendor/autosub/     唯讀引入自 AutoSub 的對齊與切句核心模組（註明來源版本）
    cli.py              shorts-studio-engine 指令（serve / mcp / ingest / render / doctor）
  tests/
ui/                     React + Vite；四步驟海報工作台、雙緩衝播放器、HttpHostBridge
desktop/                Tauri v2 桌面外殼（管理 engine sidecar、原生選檔對話框、視窗生命週期）
plugin/                 共用 Skills（plugin/skills/*/SKILL.md）與 Antigravity 外掛設定範本
series/                 系列模板（ebc-ai-story.yaml）
taxonomies/             分鏡分類法（ai-story.yaml，內部英文穩定 ID＋繁中顯示名）
schemas/                產出物 JSON Schema（含版本）
templates/capcut/       剪映草稿骨架範本（依版本，去個人資訊）
dataset/                歷史資料集清單（只存路徑與解析結果，不存影片）
installer/              安裝檔建置腳本（桌面 App ＋ 引擎 ＋ vendor/ffmpeg ＋ ONNX 模型）
docs/  tasks/  spikes/
```

## 5. 跨電腦與網路磁碟設計重點

| 問題 | 做法 |
|---|---|
| 母帶在 NAS（`\\10.3.19.234\...`），掛載路徑或歸檔位置變動 | 專案存「媒體根目錄 ID ＋ 相對路徑」與指紋（`size + head64k_sha1 + tail64k_sha1`，不依賴易變動的 `mtime`）；檔案從「排播」移至「已上架」找不到時自動於根目錄下重定位 |
| 劇本 docx 與無台標母帶常在不同子資料夾 | 選長片後若同資料夾無 docx，自動於 `01 腳本` 根目錄依片名關鍵字搜尋候選劇本供一鍵確認 |
| 避免重複跨網路讀 800 MB 母帶 | Ingest 單次順序讀取網路母帶產出本機 540p 代理檔與切點；後續縮圖、預覽皆讀本機代理檔 |
| 專案存放位置不打擾非技術使用者 | 新建專案預設自動建於本機 `%USERPROFILE%\Videos\ShortsStudio\<日期-片名>\`，內部一律相對路徑，整包搬移可重開 |
| 剪映草稿目錄每台不同 | `doctor` 自動偵測 CapCut 與剪映專業版預設草稿路徑及設定檔實際草稿目錄，支援於設定頁覆寫 |
| 程式、設定、資料分離 | 程式：`%LOCALAPPDATA%\Programs\ShortsStudio`；設定與個人偏好：`%APPDATA%\ShortsStudio`；模型：`%LOCALAPPDATA%\ShortsStudio\models` |

## 6. 與既有工具的關係

- **AutoSub**（工程自製，`D:\AutoSub`）：唯讀複製其 `aligner.py`、`asr_engine.py`、`txt_parser.py` 至 `engine/shorts_studio/vendor/autosub/`（註明來源 commit，不修改 `D:\AutoSub`），沿用 `sherpa-onnx paraformer-zh-int8`＋`silero_vad` 模型；長片若已有 AutoSub 產出的 `.srt` 直接優先採用，0 秒跳過全片 OCR。
- **剪映**：最終收尾工具；本工具從同事真實草稿骨架產生新草稿資料夾（含 `draft_content.json` 與 `draft_meta_info.json`），絕不修改既有草稿。
- **共用資料夾**：嚴格唯讀，絕不寫入或搬動。
