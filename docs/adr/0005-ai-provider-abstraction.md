# ADR-0005 AI 供應商抽象（P3）

- 狀態：已被 [ADR-0009](0009-standalone-cli-oauth-slim-workflow.md) 部分取代（P1–P2 採背景託管官方 `claude`／`codex`／`gemini` CLI 執行期完成訂閱 OAuth 並連本機 MCP；企業計費 API Key／Vertex AI 直連 `ToolRegistry` 列為 P3 選配擴充）

## 背景

獨立 App 需要自己呼叫模型。多數供應商不允許第三方 App 沿用使用者的個人訂閱登入；公司可能偏好統一付費（例如 Vertex AI）。

## 提案

- `agent/providers/` 定義統一介面（對話、工具呼叫、串流、看圖），實作 Gemini（API Key／Vertex AI）、OpenAI、Anthropic。
- 金鑰存在 Windows 認證管理員，不寫入設定檔明文。
- 只有供應商官方支援的 OAuth 流程才提供 OAuth 登入。
- 模型分工可設定：打標籤用便宜模型、排分鏡用強模型。
