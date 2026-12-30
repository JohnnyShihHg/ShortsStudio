# 開發日誌

新紀錄加在最上方。格式：`## YYYY-MM-DD｜任務 ID｜摘要`，內容寫做了什麼、問題、後續注意。

## 2026-12-30｜P0-06｜合成測試素材產生腳本與驗證測試

- 做了什麼：新增純 ASCII 的 `scripts/make-fixtures.ps1`，透過 `vendor/ffmpeg` 離線產生確定性測試素材至 `engine/tests/fixtures/generated/`（不進 git）：`master_16x9.mp4`（1920×1080／30fps／18 秒、6 個 3 秒場景切換、各場主體框、下方假燒入字幕區、右上假台標、立體聲音軌）、`voiceover_short.wav` 與 `.mp3`（12 秒、16kHz 單聲道、4 段已知時間語音區段）、`voiceover_60s.wav`（60 秒離線備案）、`narration_sample.txt`、`expected.json`。新增 `engine/tests/test_fixtures.py` 驗證規格與 git 未追蹤，`scripts\check.ps1` 全綠（37 passed）。
- 遇到的問題：無。
- 後續注意：若在乾淨 checkout 直接跑 `pytest`，`test_fixtures.py` 會自動呼叫 `make-fixtures.ps1` 產生素材；`make-fixtures.ps1 -Force` 可強制重產。

## 2026-12-30｜P0-05｜產出物 Schema v1 定稿

- 做了什麼：新增 9 份 JSON Schema Draft 2020-12 檔案於 `schemas/`（`project`、`script`、`narration`、`voiceover`、`timeline`、`preferences`、`workflow`、`stage-manifest`、`series` `.v1.json`）、9 份原創虛構範例於 `schemas/examples/`、Pydantic v2 模型與驗證器 `engine/shorts_studio/core/schemas.py`（含相對路徑與起訖區間檢查、YAML 載入驗證），並同步更新 `docs/03-data-model.md`。新增 `engine/tests/test_schemas.py`（30 項測試涵蓋 meta-schema、round-trip、YAML 與全部 9 份 schema 的錯誤案例），`scripts\check.ps1` 全綠（33 passed）。
- 遇到的問題：round-trip 測試最初使用 `exclude_none=True` 時把 `series.v1` 必填可為 null 的 `end_card.file` 移除導致驗證失敗，改用 `exclude_unset=True` 後正確保留顯式 null 欄位。
- 後續注意：後續修改任何 `schemas/*.v1.json` 時，依 AGENTS.md 必須同步升版並提供 `core/migrations/` 與舊檔樣本測試；範例檔不得放入同事真實劇本或口白內容。

## 2026-12-30｜P0-01｜開發環境與專案骨架

- 做了什麼：建立 `.gitattributes`、更新 `.gitignore`（忽略 `vendor/uv`、`vendor/pnpm`、測試素材與 spike 輸出）、建立 `engine/`（`shorts_studio` 套件、`--version`／`doctor` CLI、子模組骨架、AST 邊界測試、ruff／pyright／pytest 設定）、建立 `ui/`（pnpm＋Vite＋React＋TS＋`vite-plugin-singlefile`、`HostBridge` 介面）、建立純 ASCII 的 `scripts/setup-dev.ps1` 與 `scripts/check.ps1`，並更新 `AGENTS.md` 常用指令。`vendor/uv`、`vendor/pnpm`、`vendor/ffmpeg` 皆安裝就緒，`scripts\check.ps1` 全綠且精簡 PATH 仍可執行 `shorts-studio-engine --version`。
- 遇到的問題：(1) pnpm 最新版 Windows 釋出檔名已改為 `pnpm-win32-x64.zip`（原本 `pnpm-win-x64.exe` 回 404）；(2) pnpm v12 預設阻擋 build script，需在 `ui/pnpm-workspace.yaml` 設定 `allowBuilds: { esbuild: true }`；(3) PowerShell 管線 `ffprobe -version | Select-Object -First 1` 提早關閉 stdout 導致 exit code `-1`，改為先接住輸出再印第一行。
- 後續注意：PowerShell 5.1 執行 `.ps1` 需加 `-ExecutionPolicy Bypass`；沙盒內 pnpm 會顯示讀取 `.npmrc` 的警告但不影響建置；`uv` 已複製到 `%USERPROFILE%\.local\bin\uv.exe` 並加入使用者 PATH。

## 2026-12-30｜—｜Q14/Q16/Q17、介面方向、試做案例

- Q14：AutoSub 原始碼在 `D:\AutoSub`（`core/aligner.py`、`asr_engine.py`、`txt_parser.py`；requirements 含 edge-tts），目標硬體 i5-4570／HD4600／8 GB → 寫入 docs/06 為最低規格。
- Q16／Q17：待問同事 → 新增 `docs/questions-for-editor.md`（15 題白話問題）。
- 介面方向：明亮、電影海報感、不要 AI 味 → 新增 `docs/08-ux-design.md`、示意 `design/mockups/arrange-v0.html`（含內部畫面，gitignore）。
- 第一個試做案例：《天秤之下》→ 新增 P0-10 紙上試做（寫程式前先給同事看），P1-21 第一支即此片。

## 2026-12-30｜—｜轉向 AI 說故事＋共用資料夾調查

- 素材是【東森AI說故事】AI 劇情動畫，不是真人談話節目（ADR-0007）。
- 調查 `\\10.3.19.234\...\羅令媛`：Short 實際是「新口白→TTS→剪映依口白挑鏡→AutoSub 對齊→剪映上字」；剪映草稿是未加密 JSON（CapCut 9.9.0）→ ADR-0008：口白驅動、輸出剪映草稿、沿用 AutoSub 的 sherpa-onnx 引擎、歷史資料集。
- 重寫 docs/00–07、tasks P0–P2、P4；移除主軸 TXT 範本與人臉追蹤。
- 新問題：Q14 AutoSub 原始碼位置、Q16 TTS 服務、Q17 剪映版本與草稿目錄。

## 2026-12-30｜—｜使用者回覆 Q1–Q4

- Q1：9:16 直式 → 人臉追蹤裁切由 P2-09 提前為 P1-07b；P1-07、P1-13 加入裁切框與外部素材比例處理。
- Q2：TXT、目前無範本 → 新增 `templates/outline/` 範本草案（待同事確認），P1-08 解除封鎖。
- Q3：目前只從母帶挑，但要有外部素材入口（之後可能用 Google Flow 補片段）→ 新增 ADR-0006、P1-18（素材入口＋缺鏡需求單）、P4-08（直接串 Veo／Flow）、P4-09。
- Q4：真實樣本後續提供 → P0-04 延後，不再是 P0→P1 關卡。
- 新增 Q7：AI 生成畫面的標示規範。P1 估時 5 → 6 週。

## 2026-12-30｜—｜專案建立

- 建立專案骨架與規劃文件（README、AGENTS、docs/00–07、ADR 0001–0005、tasks P0–P4）。
- 開發機環境觀察：git 2.56、Node 26；`python`、`uv`、`cargo`、`ffmpeg` 未在 PATH（P0-01 處理）；GPU：NVIDIA Quadro P2000（Pascal，5 GB；faster-whisper 建議 int8，NVENC 可用）。
- 下一步：P0-01 開始。
