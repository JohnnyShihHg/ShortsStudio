# P3 企業 API 直連、自動更新與主動副導（約 2.5 週）

目標：由於獨立桌面視窗與官方 CLI 訂閱 OAuth 已依 [ADR-0009](../docs/adr/0009-standalone-cli-oauth-slim-workflow.md) 提前於 P1 完成（且依 `docs/08` 不建傳統聊天室氣泡牆），本階段聚焦於：**公司統一計費 API／Vertex AI Google OAuth 直連 `ToolRegistry`（免安裝外部 CLI）、桌面自動更新與程式碼簽章、主動品管紅筆提醒、以及多執行期回歸測試**。

### P3-01 企業 AI 供應商直連轉接器（Vertex AI Google OAuth ／ API Key）
- 狀態：todo
- 依賴：P1 完成
- 估時：4 天
- 參考：ADR-0005、ADR-0009
- 產出：`engine/shorts_studio/runtime/providers/`：直接對接核心 `ToolRegistry.to_llm_declarations()`（免繞外部 CLI 子行程），實作 Google Cloud Vertex AI（桌面端標準 Google OAuth 2.0 PKCE 公司帳號登入）與 Gemini／OpenAI／Anthropic API Key 模式；憑證存於 Windows 認證管理員（Credential Manager）
- 驗收：
  - [ ] 設定頁可無縫切換「官方 CLI 訂閱模式」與「公司帳號／API 直連模式」，剪輯工具程式碼零修改
  - [ ] 任何金鑰或 Refresh Token 絕不明文寫入 `settings.json` 或紀錄檔

### P3-02 主動副導紅筆提醒（低干擾品管觸發）
- 狀態：todo
- 依賴：P3-01（或 P1 官方 CLI 執行期）
- 估時：2.5 天
- 參考：docs/08 §1
- 產出：手動修改導致總長嚴重偏離目標、主體被裁出畫面或出現明顯缺鏡時，於該段落旁低調浮現一行朱紅副導筆記建議（有頻率冷卻限制、可一鍵關閉自動提醒）
- 驗收：
  - [ ] 預設僅在品管違規或總長超出容許範圍時觸發，不彈出干擾對話框；使用者可隨時關閉

### P3-03 安裝檔 v1、內部自動更新與程式碼簽章
- 狀態：todo
- 依賴：P1-13
- 估時：3 天
- 參考：docs/06 §3
- 產出：Tauri NSIS 自動更新機制（支援從公司內部共用資料夾或內部靜態伺服器檢查新版並平滑升級）、程式碼簽章〔待決定：公司憑證〕
- 驗收：
  - [ ] 從 P1 v0 安裝版自動升級後，使用者設定、偏好紀錄、已登入狀態與既有專案全部保留且可直接開啟

### P3-04 多執行期與 MCP 外掛回歸測試
- 狀態：todo
- 依賴：P3-01、P3-03
- 估時：2 天
- 產出：將「桌面官方 CLI 模式」「API 直連模式」「標準 MCP Server 外掛協定測試」共同納入自動化回歸測試與 `scripts/check.ps1`
- 驗收：
  - [ ] 三種呼叫路徑對同一組腳本化剪輯情境產出一致且全綠

## 新增任務

（開發中發現的工作加在這裡）
