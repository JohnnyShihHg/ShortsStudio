# AGENTS.md — 開發規則（給 Neon 與所有開發 AI）

## 開工流程（每次都照做）

1. 讀 `README.md` 的「目前階段」與「待使用者決定」。
2. 打開對應階段的 `tasks/P*-*.md`，挑**第一個狀態為 `todo` 且依賴都已 `done`** 的任務。
3. 把狀態改成 `doing`，開始前先讀任務列出的「參考文件」。
4. 完成後：所有驗收項打勾 → 狀態改 `done` → 在 `DEVLOG.md` 最上方加一筆（日期、任務 ID、做了什麼、遇到的問題、後續注意）。
5. 碰到標示 **〔待決定〕** 或任務規格不足以判斷的事：**停下來問使用者**，不要自己假設；可以先做不受影響的部分。
6. 需要改變架構或規格時：先在 `docs/adr/` 新增 ADR（狀態「提案」），經使用者同意再實作，並同步更新相關 docs。

## 架構鐵則

- **核心不依賴外殼**：`engine/` 不得 import 任何 UI、MCP App、Tauri 相關程式。MCP 只是 `engine/shorts_studio/mcp/` 這一層轉接。
- **所有修改都經過 Command Bus**（`core/commands`）：AI 工具、UI、CLI 都一樣，不得直接寫 `project.json`。
- **每次修改都寫入事件紀錄**（`events.jsonl`），偏好學習靠它，從 P1 第一天就要記。
- **流程不寫死**：階段（stage）以 `manifest.yaml` 註冊，流程由 `workflows/*.yaml` 組合。新增流程需求優先用「新增階段／調整設定」解決。
- **資料結構有版本**：改 `schemas/` 任何產出物格式時，必須同時提供 migration 與測試（舊專案要能打開）。
- **秒數由程式算**：長度分配、吸附字邊界、湊總長都是確定性程式，不交給 LLM。
- **專案資料夾可攜**：專案內一律存相對路徑；母帶用「媒體根目錄對應」（見 docs/03）。禁止寫死 `C:\`、使用者名稱等路徑。
- **硬體不假設**：GPU／編碼器一律偵測後選擇，並有 CPU／x264 退路。

## 程式慣例

- 語言：程式識別字、commit 訊息用英文；文件、UI 字串、註解可用繁體中文。
- Python ≥ 3.11，用 `uv` 管理；格式與檢查 `ruff`；型別 `pyright`（basic）；測試 `pytest`。
- 前端：TypeScript + React + Vite，套件管理 `pnpm`；MCP App 用 `@modelcontextprotocol/ext-apps`，打包成單一 HTML。
- 每個任務都要有測試；碰到媒體的測試用 `ffmpeg` 產生的合成素材（`tests/fixtures/`），不要提交真實母帶。
- Windows 優先：開發機是 Windows + PowerShell 5.1（不要用 `&&`；路徑含空白要加引號）。

## 常用指令（建立後更新此段）

```powershell
# 尚未建立，P0-01 完成後補上：安裝相依、跑測試、建置 UI、啟動 MCP 伺服器、打包安裝檔
```

## 不要做的事

- 不要提交 `vendor/`、模型檔、影片檔、金鑰。
- 不要為了趕進度跳過 migration、測試或 Command Bus。
- 不要修改 `docs/notes/` 裡的歷史筆記（新增即可）。
