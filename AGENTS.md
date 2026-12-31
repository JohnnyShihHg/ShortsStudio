# AGENTS.md — 開發規則（給 Neon 與所有 Teamwork 開發 AI）

## 領域背景（先讀）

- 對象是【東森AI說故事】：AI 生成的劇情長片（16:9，燒入字幕）→ **45 秒～180 秒（常見 45–60 秒，超長拆 EP2）的 9:16 Short**。
- **雙主流程並重（2026-12-31 剪輯師訪談確立，見 ADR-0010）**：
  1. **模式 A（`condense_original` 原片精華濃縮）**：讀劇本 `.docx`＋長片台詞時間碼 → 提取濃縮精華片段 → **直接沿用原片口白音軌與原片配樂（免配外部 TTS）** → 立即對照長片粗剪預覽 → 出剪映草稿與 9:16 mp4。
  2. **模式 B（`rewrite_narration` 重寫／混編旁白）**：提取故事精華重新編寫或混編旁白 → 一鍵複製 **MiniMax TTS** 自然斷句稿 → 匯入單檔／多檔 MP3 對齊 ＋ 選配 **SUNO** 配樂 → 粗剪預覽 → 出剪映草稿與 9:16 mp4。
- **解決第一大痛點「補鏡頭」**：缺鏡段落自動用 `ffmpeg` 從原片擷取前後幀／同角色風格參考 PNG 截圖，並配好 **GPT／Gemini 生圖提示詞 ＋ Google Flow `Veo 3.1-Lite [Lower Priority]` 圖生影提示詞**。
- **剪映免費版（橫跨舊版 6.0 與最新版 10.0）硬約束**：
  - **嚴禁觸發任何付費 Pro／VIP 功能**：燒入字幕遮罩一律採用**「複製主軌片段至疊加軌 ＋ 套用免費基礎模糊特效（`enable_mask = false`）＋ 對該疊加影片片段本身套 `common_mask` 影片蒙版」**（免費版禁止對特效直接加遮罩）。
  - **廢除 `scale = 1.0` 原比例小圖置中**：寬景／雙人鏡頭採用**半放大置中（`scale ≈ 1.85–2.2`）＋底軌滿版放大免費模糊底**（不依賴 `canvas_blur`）。
  - 同時寫入根目錄 `draft_content.json`（相容 6.0）與 `Timelines/<id>/draft_content.json`（相容 9.x/10.0）。
- **主要交付型態**：**免安裝綠色可攜版 `dist/ShortsStudio_Portable/`**（比照 `AutoSub_Portable` 解壓即用、免管理員權限、內含桌面視窗啟動器、PyInstaller `--onedir` 引擎、`vendor/ffmpeg`、ONNX 模型、字型、範本與本機 `data/`）。
- **目標硬體**：公司舊電腦（Intel 第四代 `i5-4570`／內顯／8 GB RAM）：ONNX 模型用畢立即釋放記憶體、`ffmpeg` 降優先權並限執行緒、前端禁用 `<video>` 上層即時 `backdrop-filter`。
- 必讀：`docs/questions-for-editor.md`、`docs/notes/2026-12-30-share-survey.md`、`docs/notes/2026-12-30-editing-pattern.md`、ADR-0007、ADR-0008、ADR-0009、**ADR-0010**。

## TDD 開發與開工流程（每次都照做）

1. **嚴格遵循 TDD（Test-Driven Development：Red → Green → Refactor）**：
   - 開發任何功能或修復 Bug 前，**必須先在 `engine/tests/`（或 `ui/` 測試）撰寫涵蓋該規格的失敗測試（Red）**，執行確認測試因尚未實作而失敗；
   - 接著撰寫最小且清晰的實作讓測試全部通過（Green）；
   - 最後重構清理並執行 `scripts\check.ps1` 確認 lint、typecheck、pytest、UI build 全綠。
2. 讀 `README.md` 與對應階段的 `tasks/P*-*.md`，將任務標為 `doing`（若在 `/teamwork` 多代理協作模式下，依協調者切分的不重疊檔案模組並行推進，整合後統一驗收打勾）。
3. 完成後：所有驗收項打勾 → 狀態改 `done` → 在 `DEVLOG.md` 最上方加一筆。
4. **自主實片出片驗收**：打包出 `dist/ShortsStudio_Portable/` 後，必須唯讀複製共用資料夾內任一真實案例素材至本機 gitignored 暫存區（如 `dataset/cache/real_e2e_verify/`），以綠色版執行檔實際跑通並驗證產出**免費版相容剪映草稿、SRT 與可播放的 9:16 成品 mp4（經 `ffprobe` 與抽幀核驗）**。

## 架構鐵則

- **核心不依賴外殼**：`engine/` 不得 import 任何 UI、Tauri、pywebview、ext-apps 相關程式（桌面視窗啟動器一律放在 `desktop/`）。
- **ToolRegistry 雙接頭（ADR-0009）**：所有工具統一註冊於 `core/tool_registry.py`（Pydantic v2 驗證＋`locked` 保護＋白話錯誤）。本機 HTTP API（供桌面 React UI 直連）與 `mcp/server.py`（供背景託管官方 CLI 與 Antigravity 外掛呼叫）共用同一組註冊表；**MCP 工具固定全數註冊，不隨階段動態隱藏**。
- **所有修改都經過 Command Bus**（`core/commands`）：AI 工具、UI、CLI 都一樣，不得直接寫 `project.json` 或產出物檔。
- **每次修改都寫入事件紀錄**（`events.jsonl`），從 P1 第一天就要記。
- **資料結構有版本（附 P1 首版交付前豁免條款）**：在 P1 綠色版正式交付同事建立真實專案之前，允許經 `P0-11` 原地修訂 `*.v1.json` 免寫 `v1_to_v2` migration。
- **秒數由程式算**：長度分配、切點吸附句子起點、初版自動排片（`build_timeline`）都是確定性程式，不交給 LLM。
- **專案與綠色包皆可攜**：專案內一律存相對路徑（且必須阻擋 `..` 路徑穿越）；綠色版支援本機相對 `data/` 目錄存放設定，整包搬移到別台電腦免安裝即可執行。

## 常用指令

```powershell
# 初始化開發環境
powershell -ExecutionPolicy Bypass -File scripts\setup-dev.ps1

# 執行完整品質檢查（CLI、ruff、pyright、pytest、UI typecheck/build、ffmpeg）
powershell -ExecutionPolicy Bypass -File scripts\check.ps1

# 引擎指令
vendor\uv\uv.exe --directory engine run --no-sync shorts-studio-engine --version
vendor\uv\uv.exe --directory engine run --no-sync shorts-studio-engine doctor --json

# 建置免安裝綠色版至 dist\ShortsStudio_Portable\（P1-13 實作）
powershell -ExecutionPolicy Bypass -File scripts\build-portable.ps1
```

## 不要做的事

- **絕不寫入、搬動、刪除共用資料夾 `\\10.3.19.234\...\羅令媛` 的任何檔案**；只讀。實片驗證請先單向複製到本機 `dataset/cache/`（不進 git）再操作。
- **絕不擷取或冒用第三方 CLI 的 OAuth Token 自行偽造請求直打雲端 API**；訂閱 OAuth 一律透過呼叫官方原裝 CLI 執行期完成。
- **絕不在剪映草稿中使用付費 VIP 特效或特效層級遮罩**（確保免費版 6.0 與最新版皆可零付費直接匯出）。
- 不要修改同事既有的剪映草稿；不要把同事的劇本、口白、真實路徑或影片截圖提交進 git。
- 不要提交 `vendor/`、`dist/`、模型檔、影片檔、金鑰。
- 不要修改 `docs/notes/` 裡的歷史筆記（新增即可）。
