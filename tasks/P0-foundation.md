# P0 基礎與技術驗證（約 1 週）

目標：開發環境就緒、三個最大風險先驗證、資料格式定稿。技術驗證的程式碼放 `spikes/`，報告放 `docs/spikes/`，**不要直接長成正式程式**。

### P0-01 開發環境與專案骨架
- 狀態：todo
- 依賴：—
- 估時：1 天
- 參考：AGENTS.md、docs/01-architecture.md §4
- 目標：任何開發者 clone 後一個指令就能裝好、跑測試。
- 產出：
  - `engine/`（uv 專案、`shorts_studio` 套件、ruff／pyright／pytest 設定、空的子模組）
  - `ui/`（pnpm＋Vite＋React＋TS 骨架）
  - `scripts/setup-dev.ps1`（安裝 uv、下載開發用 ffmpeg 到 `vendor/`、`uv sync`、`pnpm install`）
  - `scripts/check.ps1`（ruff、pyright、pytest、ui 型別檢查與測試）
  - `.gitattributes`（統一換行）；更新 AGENTS.md「常用指令」（git 已於 2026-12-30 初始化）
- 驗收：
  - [ ] 在開發機執行 `scripts\setup-dev.ps1` 後 `scripts\check.ps1` 全綠
  - [ ] `uv run shorts-studio-engine --version` 可執行
  - [ ] 不依賴系統 PATH 上的 python／ffmpeg
- 備註：開發機 `python` 指向 WindowsApps 殘留（無法執行），請用 uv 管理的 Python。

### P0-02 技術驗證：MCP App 側欄播放本機影片
- 狀態：todo
- 依賴：P0-01
- 估時：1.5 天
- 參考：Antigravity skill `mcp-app-development`；docs/04 §5
- 目標：確認 P1 的 UI 方案可行。
- 產出：`spikes/mcp-app-video/`（最小 MCP 伺服器＋單一 HTML App）、`docs/spikes/P0-02-mcp-app-video.md`
- 驗收：
  - [ ] App 能出現在 Antigravity 側欄（`aux_pane` 入口）
  - [ ] `<video>` 能播放本機 http（`127.0.0.1:<port>`，經 `resourceDomains`）的代理檔並可跳轉（Range）；若被擋，驗證替代方案（blob 分段串流）並記錄效能
  - [ ] 點按鈕 → `updateModelContext` 在下一則訊息出現提示標籤
  - [ ] `callServerTool` 呼叫 app-only 工具成功寫檔
  - [ ] AI 再呼叫同一工具時，側欄畫面更新
  - [ ] 報告結論：可行／替代方案／不可行（不可行需提出 UI 改案）

### P0-03 技術驗證：引擎打包與 GPU 語音辨識
- 狀態：todo
- 依賴：P0-01
- 估時：2 天
- 參考：docs/adr/0002、docs/06
- 目標：決定打包方式，確認在乾淨電腦上可跑。
- 產出：`spikes/packaging/`、`docs/spikes/P0-03-packaging.md`、更新 ADR-0002 為已接受
- 驗收：
  - [ ] 方案 A 或 B 打包出的資料夾，在**沒有安裝 Python 的電腦（或乾淨的 Windows Sandbox）**上能執行 faster-whisper 轉錄 1 分鐘音檔
  - [ ] 開發機 Quadro P2000 用 GPU int8 成功；強制 CPU 模式也成功；記錄兩者速度
  - [ ] 記錄打包大小（含／不含 CUDA 函式庫）與首次啟動時間
  - [ ] 決定 CUDA 函式庫隨附或首次下載

### P0-04 技術驗證：中文逐字稿品質與腳本對齊
- 狀態：blocked
- 依賴：P0-03
- 估時：1.5 天
- 參考：docs/03 §4
- 目標：確認逐字稿與每字時間點夠準，能吸附切點與對齊腳本。
- 產出：`spikes/asr-align/`、`docs/spikes/P0-04-asr-align.md`
- 驗收：
  - [ ] 用 1 集真實母帶，比較 large-v3／medium、有無以腳本當提示詞的字錯率（抽 5 分鐘人工校對）
  - [ ] 腳本句子 → 逐字稿時間範圍的對齊成功率 ≥ 90%
  - [ ] 每字時間點誤差抽查（目標 ≤ 150 ms）
  - [ ] 評估分辨說話者效果（主持人 vs 來賓）
- 備註：blocked：Q4 真實樣本後續提供。不阻擋 P1（P1 先用合成素材開發），樣本到位後補做，結果可能回頭調整 P1-05 參數。

### P0-05 產出物 Schema v1 定稿
- 狀態：todo
- 依賴：P0-01
- 估時：1 天
- 參考：docs/03 全文
- 目標：把 docs/03 草案變成正式 JSON Schema 與範例。
- 產出：`schemas/{project,outline,storyboard,timeline,preferences,workflow,stage-manifest}.v1.json`、`tests/fixtures/examples/*.json`、驗證測試
- 驗收：
  - [ ] 所有範例通過 schema 驗證；故意錯誤的範例會失敗
  - [ ] Python 端可由 schema 產生或對應型別（pydantic 模型）
  - [ ] docs/03 與 schema 一致

### P0-06 測試素材
- 狀態：todo
- 依賴：P0-01
- 估時：0.5 天
- 目標：不用真實母帶也能跑自動測試。
- 產出：`scripts/make-fixtures.ps1`，用 ffmpeg 產生合成影片（不同畫面區段、場景切換、靜音段、測試音）；`tests/fixtures/` 說明
- 驗收：
  - [ ] 產出 1 段 2 分鐘、含 6 個場景切換與 3 段靜音的合成影片與對應的預期結果 JSON
  - [ ] 檔案不進 git，由腳本重建

## 新增任務

（開發中發現的工作加在這裡）
