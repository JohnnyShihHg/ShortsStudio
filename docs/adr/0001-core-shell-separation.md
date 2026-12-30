# ADR-0001 核心與外殼分離：先外掛、後獨立 App

- 狀態：已接受（2026-12-30）；**外殼優先順序已被 [ADR-0009](0009-standalone-cli-oauth-slim-workflow.md) 修訂**（P1 直接以獨立桌面視窗為主外殼並託管官方 CLI OAuth，核心經 `ToolRegistry` 同時提供本機 HTTP API 與本機 MCP 伺服器，Antigravity 外掛相容性繼續保留）

## 背景

需要一個能用自然語言指揮的剪輯工具。可以自己做聊天室（獨立 App），或以 MCP 外掛嵌進 Antigravity。前者掌控度高但開發量大、要處理模型費用與登入；後者快、免模型費，但對話流程與 UI 受宿主限制。

## 決策

- 核心引擎（工具、流程、資料、偏好、媒體）獨立成 `engine/`，以 MCP 對外。
- P1–P2 以 Antigravity 外掛（MCP 工具＋MCP App）驗證流程與偏好學習。
- P3 做 Tauri 獨立 App，自帶聊天室；它的 AI 迴圈也當作 MCP 客戶端連核心。
- UI 元件只透過 `HostBridge` 與宿主溝通，兩種外殼共用。
- P3 之後外掛模式繼續保留。

## 影響

- 好處：P1 很快能實際使用；P3 不需重寫核心與 UI。
- 代價：要多維護一層 HostBridge 與兩種宿主的回歸測試。
