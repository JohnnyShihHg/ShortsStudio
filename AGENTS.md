# AGENTS.md — 開發規則（給 Neon 與所有開發 AI）

## 領域背景（先讀）

- 對象是【東森AI說故事】：AI 生成的劇情長片（16:9，燒入字幕）→ 約 40 秒 9:16 Short。
- Short 是**新寫的口白＋TTS 配音**驅動，畫面從長片挑**連續段落**（涵蓋 2–5 句口白）；交付物是**剪映草稿**。
- 主要使用者不懂技術：直接交付**獨立桌面視窗**（不做傳統聊天室氣泡牆，以按鈕／快捷動詞＋副導紅筆提案為主，無 AI 也能純手動走完）。
- **介面風格依 `docs/08-ux-design.md`**：明亮、電影海報感、不要 AI 味、不要卡片網格與說明文字；新畫面先做示意（`design/mockups/`）給使用者確認再實作。
- 目標硬體是公司舊電腦（i5-4570／內顯／8 GB）：一律以此驗收效能（ONNX 模型用畢立即釋放記憶體、`ffmpeg` 降優先權並限執行緒、前端禁用 `<video>` 上層即時 `backdrop-filter`）。
- 必讀：`docs/notes/2026-12-30-share-survey.md`、`docs/notes/2026-12-30-editing-pattern.md`、ADR-0007、ADR-0008、**ADR-0009**。

## 開工流程（每次都照做）

1. 讀 `README.md` 的「目前階段」與「使用者決定紀錄」。
2. 打開對應階段的 `tasks/P*-*.md`，挑**第一個狀態為 `todo` 且依賴都已 `done`** 的任務。
3. 把狀態改成 `doing`，開始前先讀任務列出的「參考文件」。
4. 完成後：所有驗收項打勾 → 狀態改 `done` → 在 `DEVLOG.md` 最上方加一筆（日期、任務 ID、做了什麼、遇到的問題、後續注意）。
5. 碰到標示 **〔待決定〕** 或任務規格不足以判斷的事：**停下來問使用者**，不要自己假設；可以先做不受影響的部分。
6. 需要改變架構或規格時：先在 `docs/adr/` 新增 ADR（狀態「提案」），經使用者同意再實作，並同步更新相關 docs。

## 架構鐵則

- **核心不依賴外殼**：`engine/` 不得 import 任何 UI、Tauri、pywebview、ext-apps 相關程式。
- **ToolRegistry 雙接頭（ADR-0009）**：所有工具統一註冊於 `core/tool_registry.py`（Pydantic v2 驗證＋`locked` 保護＋白話錯誤）。本機 HTTP API（供桌面 React UI 直連）與 `mcp/server.py`（供背景託管官方 CLI 與 Antigravity 外掛呼叫）共用同一組註冊表；**MCP 工具固定全數註冊，不隨階段動態隱藏**。
- **所有修改都經過 Command Bus**（`core/commands`）：AI 工具、UI、CLI 都一樣，不得直接寫 `project.json` 或產出物檔。
- **每次修改都寫入事件紀錄**（`events.jsonl`），偏好學習靠它，從 P1 第一天就要記（口白手動打字採整段快照儲存，於定稿時抽取乾淨的修改前後範例對）。
- **輕量流程與設定分離（ADR-0009）**：系列外觀與節奏放 `series/*.yaml`，快捷動詞提示詞放設定檔；UI 4 分頁（`口白 → 配音 → 剪接 → 交付`）可自由切換，靠產出物 `based_on` 版本追蹤過期狀態（區分「僅改字幕文字」與「改稿重配音」），不建重型通用 DAG 簽核狀態機。
- **資料結構有版本（附 P1 首版交付前豁免條款）**：改 `schemas/` 任何產出物格式時，必須同時提供 migration 與舊檔測試。**但書**：在 P1 首版安裝檔（P1-16）正式交付同事建立真實專案之前，允許經 `P0-11` 原地修訂 `*.v1.json` 免寫 `v1_to_v2` migration。
- **秒數由程式算**：長度分配、段落切點吸附句子起點、配音對齊後的初版自動排片（`build_timeline`）都是確定性程式，不交給 LLM。
- **專案資料夾可攜**：專案內一律存相對路徑（且必須阻擋 `..` 路徑穿越）；母帶用「媒體根目錄對應」（見 docs/03）。禁止寫死 `C:\`、使用者名稱等路徑。
- **硬體與網路磁碟不假設**：GPU／編碼器一律偵測後選擇並有 CPU／x264 退路；長片台詞優先採用**既有 AutoSub SRT**（無 SRT 才對底部字幕條做差異觸發 OCR）；網路磁碟母帶單次順序讀取產出本機代理檔，後續皆讀本機代理檔。

## 程式慣例

- 語言：程式識別字、commit 訊息用英文；文件、UI 字串、註解可用繁體中文。
- Python ≥ 3.11，用 `uv` 管理；格式與檢查 `ruff`；型別 `pyright`（basic）；測試 `pytest`。
- 前端：TypeScript + React + Vite，套件管理 `pnpm`；前端只透過 `HostBridge`（`HttpHostBridge` 為主）與本機引擎通訊。
- 每個任務都要有測試；碰到媒體的測試用 `ffmpeg` 產生的合成素材（`tests/fixtures/`），不要提交真實母帶。
- Windows 優先：開發機是 Windows + PowerShell 5.1（不要用 `&&`；路徑含空白要加引號；PyInstaller 入口必須明確 `sys.stdout.reconfigure(encoding="utf-8")`）。

## 常用指令

```powershell
# 初始化開發環境（下載 vendor/uv、vendor/pnpm、vendor/ffmpeg，並安裝 engine 與 ui 相依）
powershell -ExecutionPolicy Bypass -File scripts\setup-dev.ps1

# 執行完整檢查（engine CLI --version、ruff check/format、pyright、pytest、UI typecheck/build、vendor ffmpeg）
powershell -ExecutionPolicy Bypass -File scripts\check.ps1

# 引擎指令（使用專案 vendor/uv，不依賴系統 PATH 的 python）
vendor\uv\uv.exe --directory engine run --no-sync shorts-studio-engine --version
vendor\uv\uv.exe --directory engine run --no-sync shorts-studio-engine doctor --json

# UI 開發與建置（使用專案 vendor/pnpm）
vendor\pnpm\pnpm.exe --dir ui run dev
vendor\pnpm\pnpm.exe --dir ui run build

# 產生合成測試素材（不進 git）
powershell -ExecutionPolicy Bypass -File scripts\make-fixtures.ps1
```

## 不要做的事

- **絕不寫入、搬動、刪除共用資料夾 `\\10.3.19.234\...\羅令媛` 的任何檔案**；只讀。需要的小檔複製到 `dataset/cache/`（不進 git）。網路路徑存取若被沙盒擋，請使用者核准。
- **絕不擷取或冒用第三方 CLI 的 OAuth Token 自行偽造請求直打雲端 API**；訂閱 OAuth 一律透過呼叫官方原裝 CLI 執行期完成。
- 不要修改同事既有的剪映草稿；只產生新草稿。
- 不要把同事的劇本、口白、草稿內容提交進 git（範本需去除個人資訊與內容）。
- 不要提交 `vendor/`、模型檔、影片檔、金鑰。
- 不要修改 `docs/notes/` 裡的歷史筆記（新增即可）。
