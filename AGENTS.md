# AGENTS.md — 開發規則（給 Neon 與所有開發 AI）

## 領域背景（先讀）

- 對象是【東森AI說故事】：AI 生成的劇情長片（16:9，燒入字幕）→ 約 40 秒 9:16 Short。
- Short 是**新寫的口白＋TTS 配音**驅動，畫面從長片挑；交付物是**剪映草稿**。
- 主要使用者不懂技術：UI 以按鈕為主、文字白話。
- **介面風格依 `docs/08-ux-design.md`**：明亮、電影海報感、不要 AI 味、不要卡片網格與說明文字；新畫面先做示意（`design/mockups/`）給使用者確認再實作。
- 目標硬體是公司舊電腦（i5-4570／內顯／8 GB）：一律以此驗收效能。
- 必讀：`docs/notes/2026-12-30-share-survey.md`、ADR-0007、ADR-0008。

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
# 初始化開發環境（下載 vendor/uv、vendor/pnpm、vendor/ffmpeg，並安裝 engine 與 ui 相依）
powershell -ExecutionPolicy Bypass -File scripts\setup-dev.ps1

# 執行完整檢查（engine CLI --version、ruff check/format、pyright、pytest、UI typecheck/build、vendor ffmpeg）
powershell -ExecutionPolicy Bypass -File scripts\check.ps1

# 引擎指令（使用專案 vendor/uv，不依賴系統 PATH 的 python）
vendor\uv\uv.exe --directory engine run --no-sync shorts-studio-engine --version
vendor\uv\uv.exe --directory engine run --no-sync shorts-studio-engine doctor --json

# UI 開發與建置（使用專案 vendor/pnpm，打包成單一 HTML）
vendor\pnpm\pnpm.exe --dir ui run dev
vendor\pnpm\pnpm.exe --dir ui run build

# 產生合成測試素材（不進 git）
powershell -ExecutionPolicy Bypass -File scripts\make-fixtures.ps1
```

## 不要做的事

- **絕不寫入、搬動、刪除共用資料夾 `\\10.3.19.234\...\羅令媛` 的任何檔案**；只讀。需要的小檔複製到 `dataset/cache/`（不進 git）。網路路徑存取若被沙盒擋，請使用者核准。
- 不要修改同事既有的剪映草稿；只產生新草稿。
- 不要把同事的劇本、口白、草稿內容提交進 git（範本需去除個人資訊與內容）。
- 不要提交 `vendor/`、模型檔、影片檔、金鑰。
- 不要為了趕進度跳過 migration、測試或 Command Bus。
- 不要修改 `docs/notes/` 裡的歷史筆記（新增即可）。
