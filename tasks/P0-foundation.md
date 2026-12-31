# P0 基礎、關鍵風險拆彈、歷史資料解析與 Schema 收斂

目標：開發與打包環境就緒、最大未知（剪映免費版 6.0+ 草稿相容、官方 CLI 執行期連本機 MCP、雙緩衝影音預覽、語音對齊與裁切）全數驗證完畢，並依剪輯師訪談結論（[ADR-0010](../docs/adr/0010-editor-interview-dual-mode-free-capcut-portable.md)）一次性收斂 Schema v1。

> 共用資料夾 `\\10.3.19.234\給12樓攝影中心\攝影暫存區\羅令媛` **嚴格唯讀**。需要的小檔案或實片驗證素材一律單向複製到本機 `dataset/cache/`（已在 `.gitignore` 內，絕不進 git）。

---

## 已完成任務

### P0-01 開發環境與專案骨架
- 狀態：done
- 依賴：—
- 驗收：
  - [x] `scripts\setup-dev.ps1` 後 `scripts\check.ps1` 全綠
  - [x] `uv run shorts-studio-engine --version` 可執行
  - [x] 不依賴系統 PATH 的 python／ffmpeg

### P0-03 技術驗證：引擎打包
- 狀態：done
- 依賴：P0-01
- 驗收：
  - [x] 隔離環境精簡 `PATH` 執行 `PyInstaller --onedir` + `sherpa-onnx` 1 分鐘中文語音辨識成功（80.54 MB、RTF 0.1488、強制 UTF-8 stdout/stderr）

### P0-05 產出物 Schema v1 初版定稿
- 狀態：done
- 依賴：P0-01
- 驗收：
  - [x] 初版 9 份 JSON Schema 與 Pydantic 模型測試全綠（將於 `P0-11` 依 ADR-0009／ADR-0010 一次性原地修訂，豁免 migration）

### P0-06 測試素材
- 狀態：done
- 依賴：P0-01
- 驗收：
  - [x] `scripts/make-fixtures.ps1` 離線產生合成 16:9 影片與音檔且不進 git

### P0-04 歷史資料集清單
- 狀態：done
- 依賴：P0-01
- 驗收：
  - [x] 唯讀掃描 10 集案例寫入 `dataset/manifest.json` 與 `docs/spikes/P0-04-dataset.md`

### P0-07a 技術驗證：剪映草稿解析、骨架範本與測試草稿產生
- 狀態：done
- 依賴：P0-04
- 驗收：
  - [x] 解析 4 份真實草稿、抽出 `templates/capcut/cc-9.9/` 去識別化骨架並建立 `spikes/capcut/` 讀取與產生器

### P0-10a 紙上試做包產出：《天秤之下》
- 狀態：done
- 依賴：P0-04、P0-07a
- 驗收：
  - [x] 於 `design/pilot/tianping/` 產出 2 版口白、TTS 複製稿、縮圖、海報 HTML 與初版草稿

### P0-10b 剪輯同事訪談回饋與規格校正
- 狀態：done
- 依賴：P0-10a
- 產出：`docs/questions-for-editor.md`、`docs/trials/P0-10-feedback.md`、`docs/adr/0010-editor-interview-dual-mode-free-capcut-portable.md`
- 驗收：
  - [x] 完成 Q1–Q17 訪談歸檔並確立雙模式剪輯腳本、免費版剪映 6.0+ 零 VIP 遮罩、半放大補底、一鍵補鏡截圖包與免安裝綠色版規格

---

## P0 剩餘技術收斂任務（進入 P1 前完成，採 TDD 驗證）

### P0-07c 剪映草稿產生器免費版（6.0～10.0）零 VIP 相容修正
- 狀態：done
- 依賴：P0-07a、P0-10b
- 估時：0.5 天
- 參考：ADR-0010、docs/03 §9、docs/spikes/P0-07-capcut.md
- 目標：依同事訪談回饋修正草稿產生器與驗證器，確保在**剪映免費版（舊版 6.0 與最新版 10.0）**皆不觸發付費 VIP 特效鎖且版面大小適中。
- 產出：更新 `spikes/capcut/{generator,parser,verify_spike}.py` 與 `docs/spikes/P0-07-capcut.md`
- 驗收：
  - [x] 燒入字幕模糊遮罩改為：疊加軌複製影片片段 ＋ 基礎免費模糊特效（**強制 `enable_mask: false`**，不觸發付費版特效遮罩鎖）＋ 片段級 `common_mask` 影片蒙版
  - [x] `fit_blur` 廢除 `scale = 1.0` 與 `canvas_blur`，改為**底軌滿版放大（`scale ≥ 3.16`）免費模糊 ＋ 上層主畫面半放大置中（預設 `scale ≈ 2.0`）**雙軌實作
  - [x] `parser.py --verify` 新增免費版合規斷言（拒絕 `video_effects.enable_mask == True`、驗證根目錄 6.0 結構與 `Timelines/` 9.x/10.0 結構完全同步）並重新產出測試草稿全綠

### P0-02 技術驗證：官方 CLI 執行期連本機 MCP ＋ 雙緩衝多段影音同步預覽
- 狀態：done
- 依賴：P0-01、P0-06
- 估時：1 天
- 參考：ADR-0009、ADR-0010、docs/01 §1–3、docs/06 §1
- 產出：`spikes/desktop-cli-preview/`、`docs/spikes/P0-02-desktop-cli-preview.md`
- 驗收：
  - [x] 本機啟動最小 Python HTTP + Range（`206 Partial Content`）+ MCP Server（基於最小 `ToolRegistry`）
  - [x] 偵測本機官方 CLI（`codex`／`claude`／`gemini`）與無頭呼叫介面（若未安裝／未登入亦須確保純手動與確定性流程 100% 不被阻塞，並提供清晰 Mock／轉接測試）
  - [x] 確認免安裝綠色版桌面視窗啟動器方案（獨立於 `engine/` 外的原生 WebView2／Edge `--app` 啟動器或 Tauri v2），確保本機可無阻塞打包出 `ShortsStudio.exe`
  - [x] 前端原型驗證**雙 `<video>` 緩衝交替預載＋Web Audio 主時鐘**連續切段無黑屏，且以**低解析 `<canvas>`** 模擬模糊遮罩與半放大模糊底（零 `backdrop-filter`）

### P0-09 技術驗證：配音對齊與底部差異觸發燒入字幕 OCR
- 狀態：done
- 依賴：P0-03、P0-04
- 估時：1 天
- 參考：ADR-0008、ADR-0009、docs/06 §2
- 產出：`spikes/align-ocr/`、`engine/shorts_studio/vendor/autosub/`（唯讀複製自 `D:\AutoSub\core\{aligner,asr_engine,txt_parser}.py` 並註明來源版本，**絕不修改 `D:\AutoSub`**）、`docs/spikes/P0-09-align-ocr.md`
- 驗收：
  - [x] 外送鬼訂單口白 txt＋MP3 強制對齊與同事 AutoSub SRT 比較，起訖誤差中位數 ≤ 100 ms；驗證多檔分句 MP3 拼接對齊
  - [x] 驗證長片台詞雙路徑：(a) 既有 `.srt` 0 秒載入＋抽 10 幀底部像素定位遮罩框 `{y, h}`（< 2 秒）；(b) 無 SRT 退路：僅裁底部字幕條以像素變化觸發 OCR／或 `sherpa-onnx` 語音辨識對齊劇本（限制 4 執行緒）
  - [x] 驗證 ONNX Session 用畢卸載後行程記憶體回落（峰值 RSS ≤ 700 MB，卸載後 ≤ 150 MB）

### P0-08 技術驗證：主體位置與自動裁切
- 狀態：done
- 依賴：P0-04、P0-07c
- 估時：1 天
- 參考：docs/03 §7、ADR-0010
- 產出：`spikes/reframe/`、`docs/spikes/P0-08-reframe.md`
- 驗收：
  - [x] 從歷史長片抽樣評估本機輕量主體／顯著性定位（無雲端 VLM 時亦能自動給出穩健裁切中心）與看圖模型標框
  - [x] 對照歷史草稿實際位移，定案 `(cx, cy, zoom)` 夾限公式與寬景／雙人鏡切換「半放大補底（`scale ≈ 2.0`）」的規則

### P0-11 產出物 Schema v1 一次性修訂（依 ADR-0009／ADR-0010 豁免 migration）
- 狀態：done
- 依賴：P0-05、P0-07c
- 估時：1 天
- 參考：ADR-0009、ADR-0010、docs/03-data-model.md 全文
- 產出：先寫測試（TDD）再更新 `schemas/*.v1.json`、`schemas/examples/*.v1.json`、`engine/shorts_studio/core/schemas.py`、`engine/tests/test_schemas.py`
- 驗收：
  - [x] `narration.v1`：支援雙模式 `mode: "condense_original" | "rewrite_narration"`、彈性時長 `target_ms`（預設 `55000`）／`max_ms`（預設 `180000`）、超長拆集建議 `split_suggestion`、`episode_part`、單句原片區間 `source_span`、紅筆 `proposal`、字幕顯示覆寫 `caption_text`
  - [x] `timeline.v1`：支援段落內部鏡頭 `crop.mode = "shots"`（含 `shot_id`、`in_ms..out_ms` 連續覆蓋驗證、單鏡 `layout` 覆寫與半放大 `fit_zoom`）、依 `mode` 強制驗證子欄位、補齊 `candidates[]`、`proposal`、`speed`、`V2` 必填 `at_ms`、`A2`/`A3` 音訊裁切與淡入淡出（支援模式 A 直接引用原片音軌）
  - [x] `voiceover.v1`：支援多檔分句拼接 `segments_imported`（模式 A 允許無外部 voiceover 直接由 `narration.source_span` 建構時間軸）
  - [x] `project.v1`：補鏡工作包 `asset_requests` 新增 `reference_frames`（擷取之參考 PNG 相對路徑陣列）與 `suggested_prompt.{image_prompt, veo_lite_prompt}`；強化所有 `relativePath` **嚴格阻擋 `..` 目錄穿越**
  - [x] `series.v1` & `workflow.v1`：補充免費版雙軌模糊與半放大預設、選配 `burned_logo`、收斂 `buttons` 至 `workflow.v1`、**移除已淘汰的 `stage-manifest.v1.json`**；新增 `schemas/media-index.v1.json`；分類法列舉統一為英文穩定 ID
  - [x] `scripts\check.ps1` 全綠

---

## 非阻塞真人回饋項

### P0-07b 同事電腦剪映免費版實機開啟回饋
- 狀態：blocked
- 依賴：P0-07c
- 備註：blocked：待交付免安裝綠色版或測試草稿至同事免費版 6.0／10.0 電腦開啟確認（不阻塞 P1 開發與本機實片自主驗收）。
- 驗收：
  - [ ] 同事電腦免費版剪映開啟與免費匯出無 VIP 阻擋

## 新增任務

（開發中發現的工作加在這裡）
