# 01 架構

## 1. 分層

```mermaid
flowchart TB
  subgraph Shell["外殼（可替換）"]
    direction LR
    P["外掛模式 P1–P2：Antigravity 對話 ＋ MCP App 側欄"]
    D["獨立模式 P3：Tauri App ＋ 自帶聊天室 ＋ AI 執行迴圈"]
  end
  subgraph UI["UI 元件（React，共用）"]
    V["各階段畫面：主軸編輯 / 分鏡審閱 / 選圖排列 / 出片"]
    HB["HostBridge 介面：ext-apps 實作 ｜ Tauri 實作"]
  end
  subgraph Engine["核心引擎 engine/（Python，無 UI）"]
    MCP["mcp/：MCP 伺服器（stdio ＋ 本機 http）"]
    WF["workflow/：流程引擎、階段註冊"]
    ST["stages/：outline / storyboard / select_arrange / render …"]
    CORE["core/：專案存取、Command Bus、事件紀錄、schema 與 migration"]
    MEDIA["media/：索引、逐字稿、鏡頭切分、代理檔、出片"]
    SRCH["search/：搜尋與排序（可插拔評分器）"]
    PREF["prefs/：偏好學習"]
    HW["hw/：硬體偵測"]
    MS["mediaserver：本機影音 http（Range）"]
  end
  P --> V
  D --> V
  V --> HB --> MCP
  P -- 工具呼叫 --> MCP
  D -- 工具呼叫（自己的 AI 也是 MCP 客戶端） --> MCP
  MCP --> WF --> ST --> CORE
  ST --> MEDIA
  ST --> SRCH --> PREF
  CORE -- 事件 --> PREF
  MEDIA --> HW
```

**原則：外殼只負責「誰在跟 AI 對話、畫面放在哪」。** 工具、規則、流程、偏好都在核心，兩種外殼共用。

## 2. 外掛模式 → 獨立模式

| | P1–P2 外掛模式 | P3 獨立模式 |
|---|---|---|
| 對話 | Antigravity（使用者自己的訂閱） | 自帶聊天室 |
| AI 執行迴圈 | Antigravity | `agent/`：自己的迴圈，也是 MCP 客戶端 |
| UI | MCP App（iframe，側欄） | Tauri webview（完整視窗） |
| HostBridge | `ext-apps`：`callServerTool`、`updateModelContext`、`sendMessage` | Tauri IPC ＋ 自家聊天室 API |
| 規則 | `plugin/skills/*/SKILL.md` | 同一批 SKILL.md 組成系統提示 |
| 模型費用 | 使用者 | 公司或使用者 API Key（見 ADR-0005） |

外掛模式在 P3 之後**繼續保留**，給習慣用 Antigravity 的重度使用者。完整比較見 [notes/2026-12-30-design-discussion.md](notes/2026-12-30-design-discussion.md)。

### HostBridge 介面（UI 只依賴這層）

```ts
interface HostBridge {
  callTool(name: string, args: object): Promise<ToolResult>;      // 呼叫核心（app-only 工具）
  attachContext(items: ContextItem[]): Promise<void>;             // 選取／手動修改 → 下一則訊息的上下文
  sendMessage(text: string): Promise<void>;                       // UI 按鈕直接對 AI 下指令
  onToolResult(cb: (r: ToolResult) => void): void;                // AI 驅動畫面更新
  mediaUrl(assetId: string, kind: "proxy" | "thumb"): Promise<string>;
  capabilities(): HostCapabilities;                               // 依能力隱藏按鈕
}
```

## 3. 行程模型

- 外掛模式：Antigravity 以 stdio 啟動 `shorts-studio-engine mcp`；引擎同時在 `127.0.0.1:<隨機埠>` 開影音伺服器（僅本機、需 token）。
- 獨立模式：Tauri 啟動同一個引擎作為 sidecar，透過本機 http 的 MCP（streamable HTTP）溝通。
- 長時間工作（索引、出片）由引擎內的**工作佇列**執行，進度可查詢，不阻塞工具呼叫。
- 同一個專案同時只允許一個引擎實例寫入（專案資料夾內 `.lock`）。

## 4. 目錄規劃

```
engine/                 Python 套件 shorts_studio（uv 專案）
  shorts_studio/
    core/               project、commands、events、schemas、migrations
    workflow/           engine、registry、state
    stages/<id>/        manifest.yaml、tools.py、logic.py、views（UI view id）
    media/              ingest、asr、vad、scenes、proxy、render、qc
    search/             index、scorers/
    prefs/              events → stats → rules
    mcp/                server、tool 註冊、錯誤模型
    mediaserver/
    hw/
    cli.py              shorts-studio-engine 指令（mcp / ingest / render / doctor）
  tests/
ui/                     React + Vite；views/、bridge/（extapps、tauri）
plugin/                 Antigravity 外掛範本：plugin.json、mcp_config.json.tmpl、skills/
workflows/              流程設定（kwt-short-v1.yaml …）
taxonomies/             分鏡分類法（kwt.yaml …）
schemas/                產出物 JSON Schema（含版本）
installer/              Inno Setup 腳本、建置腳本
desktop/                （P3）Tauri App
agent/                  （P3）自家 AI 執行迴圈（可能放 desktop 或 engine 內，P3 決定）
docs/  tasks/
```

## 5. 跨電腦設計重點

| 問題 | 做法 |
|---|---|
| 母帶在 NAS，每台電腦掛載代號不同 | 專案存「媒體根目錄 ID ＋ 相對路徑」；每台電腦在使用者設定裡對應根目錄（`\\nas\video` ↔ `Z:\`） |
| 專案資料夾搬到別台 | 專案內只用相對路徑；索引、代理檔都在專案資料夾內 |
| GPU 不同或沒有 GPU | `hw/` 偵測 → 選 ASR 裝置與精度、編碼器（nvenc/qsv/amf/x264） |
| 模型檔大、公司網路可能擋下載 | 首次啟動下載，或安裝「離線模型包」 |
| 個人偏好 vs 節目共用偏好 | 個人存 `%APPDATA%\ShortsStudio\`；節目層可匯出／匯入，P4 放共用資料夾同步 |
| 程式、設定、資料分離 | 程式：`%LOCALAPPDATA%\Programs\ShortsStudio`；設定與個人資料：`%APPDATA%\ShortsStudio`；專案：使用者自選 |

詳見 [06-packaging.md](06-packaging.md)。

## 6. 與既有「關鍵時刻剪輯工具」的關係

既有 Rust 工具（遮罩、promo 加掛、章節時間標）**不併入**本專案；本專案在出片階段以「後製步驟外掛」方式呼叫它的 CLI（P4-05），避免兩邊耦合。
