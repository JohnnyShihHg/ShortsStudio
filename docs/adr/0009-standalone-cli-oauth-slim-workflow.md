# ADR-0009 獨立桌面外殼優先、託管官方 CLI 訂閱 OAuth、ToolRegistry 雙接頭與流程引擎瘦身

- 狀態：已接受（2026-12-30）
- 修訂：ADR-0001（外殼演進順序）、ADR-0003（流程引擎範圍）、ADR-0005（AI 登入與執行期）

## 背景

完成 P0 初期骨架（P0-01、P0-03、P0-05、P0-06）後進行全面架構與可行性審查，發現四項關鍵問題：

1. **Antigravity 側欄對非技術使用者限制過大**：`aux_pane` 在 1080p 螢幕寬度僅約 500–750px，無法容納 `docs/08` 設計的海報式三欄版面；而左側全頁模式（`global`）依宿主規範不支援 `sendMessage` 與 `updateModelContext`。此外，開發者 IDE 介面與「無 AI 味、無聊天氣泡牆」的體驗目標衝突。
2. **個人／團隊訂閱 OAuth 的合規實作路徑已明確**：直接由第三方程式冒用個人訂閱 OAuth Token 呼叫雲端 API 違反多數供應商規範；但比照 `shioaji-pro-app` 模式，由獨立桌面 App 在背景**託管官方 CLI 執行期**（`Claude Code` `claude`、`Codex CLI` `codex`、`Gemini CLI` `gemini`），引導使用者完成官方瀏覽器 OAuth 登入，並讓官方 CLI 透過**本機 MCP Server** 呼叫核心剪輯工具，即可合規使用訂閱流量且免手動填寫 API Key。
3. **原設定檔式流程引擎存在執行期死鎖與過度抽象**：
   - 「MCP 工具隨階段動態增減」會阻礙跨步驟查詢（例如在剪接時查劇本 `get_script`），並每次切換步驟就破壞 LLM Prompt Cache；
   - `narrate` 強依賴完整 `media_index` 會使背景索引變成開工阻塞；
   - `voice (gate: none) → storyboard (owner: ai)` 在被動 MCP 伺服器架構下無法主動喚醒 AI，造成步驟斷鏈；
   - `review / approve / reopen` 簽核狀態機與剪輯軟體自由切換頂部 4 分頁（`口白 → 配音 → 剪接 → 交付`）的操作直覺衝突。
4. **P0-05 早於剪映草稿實測（P0-07）定稿**：`timeline.v1` 與 `narration.v1` 尚缺候選清單（`candidates`）、副導紅筆提案（`proposal`）、段落內單鏡版面與裁切結構（`shots[]`）及配樂長度欄位。

## 決策

1. **ToolRegistry 核心雙接頭架構**：
   - 所有業務與剪輯工具統一註冊於 `engine/shorts_studio/core/tool_registry.py`（以 Pydantic v2 驗證參數、統一攔截 `locked` 保護與白話錯誤轉換，不直接依賴 MCP 或任何 AI SDK）。
   - **接頭 A（本機 HTTP API ＋ 影音 Range 伺服器）**：供桌面 UI 直接呼叫（手動改字、拖拉、裁切、換候選、匯入配音、輸出剪映草稿），零延遲且無 AI 時亦可獨立完成全流程。
   - **接頭 B（本機 MCP 伺服器 `mcp/server.py` ＋ `plugin/skills/`）**：將同一組 `ToolRegistry` 固定註冊暴露為 MCP 工具（**不隨階段動態隱藏工具**，改由寫入工具內部檢查前置資料是否就緒）。既供背景託管的官方 CLI 呼叫，亦相容 Antigravity 外掛供工程開發除錯。
2. **獨立桌面 App 提前為 P1 主外殼 ＋ 託管官方 CLI OAuth**：
   - P1 直接以獨立桌面視窗（Tauri v2 / WebView2；開發期亦可直接於瀏覽器開啟同一前端連本機引擎）交付給剪輯同事，完整呈現 `docs/08` 明亮電影海報版面。
   - 依 `docs/08` **不做傳統聊天室氣泡牆**，僅保留「對這一顆說點什麼…」輸入線與快捷動詞按鈕；AI 建議一律以**副導紅筆提案（`proposal`）**或時間軸更新呈現。
   - AI 執行期由引擎／桌面端在背景託管官方 `claude` / `codex` / `gemini` CLI 子行程（JSON 串流模式），透過官方命令完成 OAuth 登入；採**按需喚醒、閒置釋放**以保護 8 GB 舊電腦記憶體。企業統一計費 API Key / Vertex AI 直連 `ToolRegistry` 移至 P3 選配擴充。
3. **流程引擎瘦身與非阻塞索引**：
   - **保留**：`series/*.yaml` 系列模板、快捷動詞預設提示詞設定、產出物 `based_on` 因果版本與過期提示。
   - **移除**：通用 `stage-manifest.v1` DAG 組裝器、通用 `stages/approval/` 階段、`review/approve` 簽核狀態機、動態 MCP 工具顯隱。UI 4 步驟可自由切換；區分**「僅改字幕顯示文字（不觸發配音過期）」**與**「改台詞需重配音」**。
   - **確定性初排與延遲看圖**：只要有劇本或既有 SRT 即可 0 秒開始 `narrate`；配音對齊完成後由 Python 確定性程式自動執行 `build_timeline()` 產出初版時間軸進入剪接頁；長片台詞優先採用**既有 AutoSub SRT**（無 SRT 才對底部字幕條做畫面差異觸發 OCR）；看圖標註改為**候選鏡頭延遲標註**而非開工標註全片。
4. **P1 首次正式交付前豁免 Schema v1 Migration**：
   - 已完成的 P0-01、P0-03、P0-05、P0-06 全部保留；在 P0-07 剪映草稿驗證完成後，透過 `P0-11` 一次性原地修訂 `schemas/*.v1.json`，自 P1 首版安裝檔交付同事建案起再啟動 `v1 → v2` migration 鐵則。

## 影響

- **P0 順序調整**：解除 `P0-07`（剪映草稿）與 `P0-10`（《天秤之下》紙上試做）對 `P0-04` 的硬依賴，與改寫後的 `P0-02`（官方 CLI OAuth 呼叫本機 MCP ＋ 雙緩衝多段影音同步預覽）列為最優先驗證；新增 `P0-11` 收斂 Schema v1。
- **P1 重排為垂直薄切片**：直接交付獨立桌面外殼＋本機引擎＋剪映草稿端到端流程；複雜 ffmpeg 特效渲染器（mp4 備案）降為剪映草稿跑通後的次要保底任務。
- **P3 大幅減重**：不再重造聊天室 UI，聚焦於企業 API / Vertex AI 直連轉接器、自動更新與程式碼簽章、主動品管紅筆提醒。
