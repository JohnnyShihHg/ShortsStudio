# P0 基礎、關鍵風險拆彈、歷史資料解析與 Schema 收斂（約 1.5 週）

目標：開發與打包環境就緒、**最大未知（剪映草稿讀寫、官方 CLI 訂閱 OAuth 連本機 MCP、多段雙緩衝影音預覽）最先拆彈**、趁同事手工剪完前完成《天秤之下》紙上試做，最後依實測結果一次性收斂 Schema v1。技術驗證程式放 `spikes/`、報告放 `docs/spikes/`，**不要直接長成正式程式**。

> 共用資料夾 `\\10.3.19.234\給12樓攝影中心\攝影暫存區\羅令媛` **嚴格唯讀**。需要的小檔案（如草稿 JSON、口白 txt、SRT）複製到 `dataset/cache/`（不進 git），長片影片只引用路徑。存取網路路徑若被沙盒擋，請使用者核准後再執行。

---

## 已完成基礎任務（保留全部成果）

### P0-01 開發環境與專案骨架
- 狀態：done
- 依賴：—
- 估時：1 天
- 參考：AGENTS.md、docs/01-architecture.md §4
- 產出：`engine/`（uv、`shorts_studio` 套件、ruff／pyright／pytest）、`ui/`（pnpm＋Vite＋React＋TS）、`scripts/setup-dev.ps1`、`scripts/check.ps1`、`.gitattributes`；更新 AGENTS.md「常用指令」
- 驗收：
  - [x] `scripts\setup-dev.ps1` 後 `scripts\check.ps1` 全綠
  - [x] `uv run shorts-studio-engine --version` 可執行
  - [x] 不依賴系統 PATH 的 python／ffmpeg（開發機 `python` 是壞的 WindowsApps 殘留）

### P0-03 技術驗證：引擎打包
- 狀態：done
- 依賴：P0-01
- 估時：1 天
- 參考：ADR-0002（sherpa-onnx CPU ONNX，不需 CUDA）
- 產出：`spikes/packaging/`、`docs/spikes/P0-03-packaging.md`、ADR-0002 改為已接受
- 驗收：
  - [x] 打包後在隔離無 Python 環境（`%TEMP%` 隔離目錄＋精簡 `PATH=C:\Windows\System32;C:\Windows`）執行 sherpa-onnx 對 1 分鐘中文音檔辨識成功
  - [x] 記錄打包大小與啟動時間；決議採用 **PyInstaller `--onedir`**（80.54 MB、冷啟動 2.449s、RTF 0.1488；入口必須明確設定 UTF-8 stdout/stderr）

### P0-05 產出物 Schema v1 初版定稿
- 狀態：done
- 依賴：P0-01
- 估時：1 天
- 參考：docs/03 全文
- 產出：`schemas/{project,script,narration,voiceover,timeline,preferences,workflow,stage-manifest,series}.v1.json`、範例、驗證測試、pydantic 模型
- 驗收：
  - [x] 範例通過驗證、錯誤範例失敗；初版 schema 測試全綠（註：將於 `P0-11` 依 `ADR-0009` 與 `P0-07` 實測結論一次性原地修訂補齊，豁免 migration）

### P0-06 測試素材
- 狀態：done
- 依賴：P0-01
- 估時：0.5 天
- 產出：`scripts/make-fixtures.ps1`：合成 16:9 影片（場景切換、下方假燒入字幕、右上假台標）、合成口白音檔、對應的預期結果
- 驗收：
  - [x] 自動測試不需要真實素材也能跑；檔案不進 git

---

## 第一優先：最大未知拆彈（不依賴 P0-04，立即可執行）

### P0-07 技術驗證：剪映草稿解析與產生（最高風險）
- 狀態：todo
- 依賴：P0-01
- 估時：2.5 天
- 參考：ADR-0008、ADR-0009、docs/notes/2026-12-30-share-survey.md、docs/notes/2026-12-30-editing-pattern.md、docs/03 §7 & §9
- 目標：直接唯讀解析共用資料夾中已定位的歷史剪映草稿（無須等待 P0-04 全量清單），確認剪映草稿伴隨檔、微秒影格對齊、段落內跨鏡裁切與模糊遮罩結構，並產出一份最小草稿於同事電腦實機開啟驗證。
- 產出：`spikes/capcut/`（讀取器＋最小產生器）、`templates/capcut/<版本>/`（從真實草稿抽出的骨架，含 `draft_content.json` 與 `draft_meta_info.json`，去除個人路徑與劇本文字）、`docs/spikes/P0-07-capcut.md`
- 驗收：
  - [ ] 解析 ≥ 3 份已知歷史草稿（如外送鬼訂單、三國暗影錄、天空無僥倖）：完整記錄每段來源時間（微秒 `µs` 影格對齊規則）、縮放與位移座標公式、`fit_blur`（`canvases`）做法、**段落內多顆鏡頭不同位移是切分成相鄰 `segment` 或用關鍵影格**、**燒入字幕模糊帶（調整圖層／遮罩／特效 `effect_id`）實際結構**、字幕樣式、音訊軌、台標軌，以及母帶路徑格式（UNC `\\10.3.19.234\...` 或磁碟代號）
  - [ ] 確認 `draft_meta_info.json` 與 `crypto_key_store.dat` 對剪映首頁辨識草稿的影響；評估開源專案（如 `pyJianYingDraft`）欄位對應可否參考
  - [ ] 產生一份新草稿（含 3 段無縫相接片段［其中 1 段為 `fit_blur`］＋燒入字幕模糊遮罩＋1 段口白＋1 段裁切長度的配樂＋3 句字幕＋獨立台標軌），輸出供使用者在**同事電腦的剪映實測開啟正常**，並記錄同事剪映版本（Q17）

### P0-02 技術驗證：官方 CLI 執行期連本機 MCP ＋ 雙緩衝多段影音同步預覽
- 狀態：todo
- 依賴：P0-01、P0-06
- 估時：1.5 天
- 參考：ADR-0009、docs/01 §1–3、docs/08 §1
- 目標：驗證 (1) 獨立桌面模式下背景託管官方 AI CLI（`claude`／`codex`／`gemini`）透過本機 MCP 呼叫工具的無頭執行鏈路與桌面視窗建置環境；(2) 前端雙 `<video>` 緩衝無黑屏切段＋Web Audio 口白同步＋零 `backdrop-filter` 的低解析 `<canvas>` 模糊預覽。
- 產出：`spikes/desktop-cli-preview/`、`docs/spikes/P0-02-desktop-cli-preview.md`
- 驗收：
  - [ ] 本機啟動最小 Python HTTP + Range（`206 Partial Content`）+ MCP Server（基於最小 `ToolRegistry` 原型）
  - [ ] 驗證至少一種官方 CLI（`codex`／`claude`／`gemini`，記錄安裝／引導方式、OAuth 登入狀態檢查指令、無頭 JSON 串流參數、掛載本機 MCP 呼叫測試工具成功並量測執行期記憶體佔用）
  - [ ] 檢查開發機桌面視窗工具鏈現況（Tauri v2 所需 `rustup`／MSVC Build Tools 安裝需求與 WebView2 可用性），明訂 P1-05 建置步驟
  - [ ] 前端原型頁以 `P0-06` 合成素材驗證：**雙 `<video>` 緩衝交替預載＋Web Audio 主時鐘**連續切換 ≥ 4 段不同區間無黑屏閃爍（切換延遲 < 50ms），且以**低解析 `<canvas>`** 繪製底部字幕模糊帶與 `fit_blur` 背景（不使用 CSS `backdrop-filter`）

### P0-10 紙上試做：《天秤之下》（給同事看）
- 狀態：todo
- 依賴：P0-01
- 估時：1.5 天
- 參考：docs/08-ux-design.md、docs/questions-for-editor.md
- 目標：**寫正式功能前**（並趁同事尚未手工剪完《天秤之下》Short 前），先用長片劇本與既有 AutoSub SRT 做出「工具未來會產生的口白與段落選鏡提案」給同事看，確認方向。
- 產出：`design/pilot/tianping/`（不進 git）：依長片劇本與 SRT 擬的口白 2 版（附自然標點 TTS 配音複製稿）、每段建議長片時間區間與關鍵縮圖、一份符合 `docs/08` 海報風格的靜態 HTML 預覽頁（若 `P0-07` 已完成產生器，可一併附上一份測試剪映草稿）
- 驗收：
  - [ ] 產出完整試做包供使用者帶去與同事訪談（配合 `docs/questions-for-editor.md`）
  - [ ] 同事回饋記於 `docs/trials/P0-10-feedback.md`（若等待同事回覆中，不阻塞 `P0-04`～`P0-11` 技術任務推進）

---

## 第二優先：歷史資料集與演算法驗證

### P0-04 歷史資料集清單
- 狀態：todo
- 依賴：P0-01
- 估時：1 天
- 參考：docs/notes/2026-12-30-share-survey.md
- 目標：把共用資料夾裡已完成的 Short 整理成可程式讀取的唯讀資料集清單。
- 產出：`dataset/manifest.json`（每個案例：長片路徑［區分有／無 `-LOGO` 版］、劇本 docx、Short 口白 txt、口白 MP3［單檔或多檔］、AutoSub SRT、剪映草稿資料夾、成品 mp4、補鏡頭素材）、`scripts/build-dataset.ps1`（唯讀掃描）、`docs/spikes/P0-04-dataset.md`
- 驗收：
  - [ ] 至少涵蓋：外送鬼訂單、天空無僥倖、三國暗影錄、傷痕開成花、月桂樹神話、特平案（缺的欄位標 null）
  - [ ] 掃描絕不修改、不搬動共用資料夾任何檔案
  - [ ] 標出《亡靈書審判（天秤之下）》目前檔案狀態（長片、既有 AutoSub SRT、Short 是否已有草稿）

### P0-09 技術驗證：配音對齊與底部差異觸發燒入字幕 OCR
- 狀態：todo
- 依賴：P0-03、P0-04
- 估時：1.5 天
- 參考：ADR-0008、ADR-0009、docs/06 §4
- 產出：`spikes/align-ocr/`、`engine/shorts_studio/vendor/autosub/`（唯讀複製自 `D:\AutoSub\core\{aligner,asr_engine,txt_parser}.py` 並標註來源版本／commit，**絕不修改 `D:\AutoSub`**）、`docs/spikes/P0-09-align-ocr.md`
- 驗收：
  - [ ] 用外送鬼訂單的口白 txt＋MP3 做強制對齊，與同事的 AutoSub SRT 比較，句子起訖誤差中位數 ≤ 100 ms；同時驗證多段分句 MP3 拼接對齊流程
  - [ ] 驗證長片台詞雙路徑：(a) 偵測到同集既有 `.srt` 時 0 秒直接載入，僅抽 10 幀底部像素定位燒入字幕遮罩框 `{y, h}`（耗時 < 2 秒）；(b) 無 SRT 退路：僅裁底部字幕條（`y: 0.72..0.96`）並以畫面像素變化觸發 RapidOCR ONNX（抽測 5 分鐘長片，限制 4 執行緒，記錄耗時與正確率）
  - [ ] 驗證 ONNX Session 用畢卸載後行程記憶體回落（峰值 RSS ≤ 700 MB，卸載後 ≤ 150 MB）

### P0-08 技術驗證：主體位置與自動裁切
- 狀態：todo
- 依賴：P0-04、P0-07
- 估時：1.5 天
- 參考：docs/03 §7
- 目標：在動畫風與寫實風畫面上，自動找出主體並決定 9:16 裁切與 `fill`／`fit_blur` 版面。
- 產出：`spikes/reframe/`、`docs/spikes/P0-08-reframe.md`
- 驗收：
  - [ ] 從 2 支長片（外送＝`anime`、亡靈書＝`photoreal`）各抽 30 顆入圍鏡頭，比較看圖模型標框與本機輕量顯著性偵測退路
  - [ ] 以 `P0-07` 解析出的同事實際剪映位移與 `fit_blur` 使用案例為對照，計算自動裁切與人工裁切差距
  - [ ] 定案 `(cx, cy, zoom)` 夾限公式與「何時自動將段落內單鏡設為 `fit_blur`」的規則

---

## P0 收尾關卡：Schema v1 一次性對齊

### P0-11 產出物 Schema v1 修訂（依 ADR-0009 豁免 migration）
- 狀態：todo
- 依賴：P0-05、P0-07
- 估時：1 天
- 參考：ADR-0009、docs/03-data-model.md 全文、P0-07 報告
- 目標：在進入 P1 核心實作前，依架構審查結論與 `P0-07` 剪映實測發現，一次性原地補齊 `schemas/*.v1.json` 與 `engine/shorts_studio/core/schemas.py`（免寫 `v1_to_v2` migration）。
- 產出：更新之 `schemas/*.v1.json`、`schemas/examples/*.v1.json`、`engine/shorts_studio/core/schemas.py`、`engine/tests/test_schemas.py`
- 驗收：
  - [ ] `timeline.v1`：新增段落內部鏡頭 `crop.mode = "shots"`（含 `shot_id`、`in_ms`、`out_ms` 完整覆蓋 `[src.in_ms, src.out_ms]` 連續性驗證、單鏡選填 `layout` 覆寫）；依 `mode` 強制驗證對應必填欄位；補齊 `videoClip.candidates[]`、`videoClip.proposal`、選填 `speed`；強制 `V2` 片段必填 `at_ms`；補齊 `A2` 配樂 `in_ms`/`out_ms` 與 `fade_in_ms`/`fade_out_ms`
  - [ ] `narration.v1`：補齊單句／段落 `proposal`（副導紅筆建議）與選填 `caption_text`（不重配音僅改字幕顯示文字）
  - [ ] `voiceover.v1`：補齊多檔分句匯入拼接紀錄 `segments_imported`
  - [ ] `series.v1` & `workflow.v1`：依 `P0-07` 補充必要之剪映遮罩／特效設定與選配 `burned_logo`，將步驟快捷動詞 `buttons` 收斂至 `workflow.v1`，**移除已淘汰的 `stage-manifest.v1.json`**
  - [ ] 新增 `schemas/media-index.v1.json` 與範例；強化所有 `relativePath` 驗證**嚴格阻擋 `..` 目錄穿越**；分類法列舉統一為英文穩定 ID
  - [ ] `scripts\check.ps1` 全綠

## 新增任務

（開發中發現的工作加在這裡）
