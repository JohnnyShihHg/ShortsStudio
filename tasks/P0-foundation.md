# P0 基礎、技術驗證、歷史資料解析（約 1.5 週）

目標：開發環境就緒、最大風險先驗證、從同事的歷史作品歸納出剪輯慣例與資料集。技術驗證程式放 `spikes/`、報告放 `docs/spikes/`，**不要直接長成正式程式**。

> 共用資料夾 `\\10.3.19.234\給12樓攝影中心\攝影暫存區\羅令媛` **唯讀**。需要的小檔案複製到 `dataset/cache/`（不進 git），影片只引用路徑。存取網路路徑若被沙盒擋，請使用者核准後再執行。

### P0-01 開發環境與專案骨架
- 狀態：done
- 依賴：—
- 估時：1 天
- 參考：AGENTS.md、docs/01-architecture.md §4
- 產出：`engine/`（uv、`shorts_studio` 套件、ruff／pyright／pytest）、`ui/`（pnpm＋Vite＋React＋TS）、`scripts/setup-dev.ps1`（安裝 uv、下載 ffmpeg 到 `vendor/`、`uv sync`、`pnpm install`）、`scripts/check.ps1`、`.gitattributes`；更新 AGENTS.md「常用指令」（git 已初始化）
- 驗收：
  - [x] `scripts\setup-dev.ps1` 後 `scripts\check.ps1` 全綠
  - [x] `uv run shorts-studio-engine --version` 可執行
  - [x] 不依賴系統 PATH 的 python／ffmpeg（開發機 `python` 是壞的 WindowsApps 殘留）

### P0-02 技術驗證：MCP App 側欄播放本機影片
- 狀態：todo
- 依賴：P0-01
- 估時：1.5 天
- 參考：Antigravity skill `mcp-app-development`；docs/04 §5
- 產出：`spikes/mcp-app-video/`、`docs/spikes/P0-02-mcp-app-video.md`
- 驗收：
  - [ ] App 出現在 Antigravity 側欄（`aux_pane`）
  - [ ] `<video>` 播放本機 http（`127.0.0.1:<port>`，經 `resourceDomains`）代理檔並可跳轉；被擋則驗證 blob 分段串流
  - [ ] 按鈕 → `sendMessage` 送出指令；點選 → `updateModelContext` 出現提示標籤
  - [ ] `callServerTool` 呼叫 app-only 工具成功寫檔；AI 再呼叫同工具時畫面更新
  - [ ] 結論：可行／替代方案／不可行（不可行則提出 UI 改案，例如直接做 P3 外殼）

### P0-03 技術驗證：引擎打包
- 狀態：done
- 依賴：P0-01
- 估時：1 天
- 參考：ADR-0002（已改用 sherpa-onnx，不需 CUDA）
- 產出：`spikes/packaging/`、`docs/spikes/P0-03-packaging.md`、ADR-0002 改為已接受
- 驗收：
  - [x] 打包後在沒有 Python 的環境（註：本機無 Windows Sandbox，改於 `%TEMP%` 隔離目錄＋精簡 `PATH=C:\Windows\System32;C:\Windows` 並移除 Python/venv/uv 變數實測）執行 sherpa-onnx 對 1 分鐘音檔辨識成功
  - [x] 記錄打包大小與啟動時間；決定可攜 Python 或 PyInstaller onedir（決議：**PyInstaller `--onedir`**，參考 AutoSub）

### P0-04 歷史資料集清單
- 狀態：todo
- 依賴：P0-01
- 估時：1 天
- 參考：docs/notes/2026-12-30-share-survey.md
- 目標：把共用資料夾裡已完成的 Short 整理成可程式讀取的資料集。
- 產出：`dataset/manifest.json`（每個案例：長片路徑、劇本 docx、Short 口白 txt、口白 MP3、AutoSub SRT、剪映草稿資料夾、成品 mp4、補鏡頭素材）、`scripts/build-dataset.ps1`（唯讀掃描）、`docs/spikes/P0-04-dataset.md`
- 驗收：
  - [ ] 至少涵蓋：外送鬼訂單、天空無僥倖、傷痕開成花、月桂樹神話、特平案、最黑暗的房間（缺的欄位標 null）
  - [ ] 掃描不修改、不搬動共用資料夾任何檔案
  - [ ] 標出亡靈書審判目前狀態（長片＋SRT 已有，Short 是否開始）

### P0-05 產出物 Schema v1 定稿
- 狀態：done
- 依賴：P0-01
- 估時：1 天
- 參考：docs/03 全文
- 產出：`schemas/{project,script,narration,voiceover,timeline,preferences,workflow,stage-manifest,series}.v1.json`、範例、驗證測試、pydantic 模型
- 驗收：
  - [x] 範例通過驗證、錯誤範例失敗；docs/03 與 schema 一致

### P0-06 測試素材
- 狀態：done
- 依賴：P0-01
- 估時：0.5 天
- 產出：`scripts/make-fixtures.ps1`：合成 16:9 影片（場景切換、下方假燒入字幕、右上假台標）、合成口白音檔（可用 TTS 或預錄）、對應的預期結果
- 驗收：
  - [x] 自動測試不需要真實素材也能跑；檔案不進 git

### P0-07 技術驗證：剪映草稿解析與產生
- 狀態：todo
- 依賴：P0-04
- 估時：2.5 天
- 參考：ADR-0008、docs/03 §9
- 目標：確認我們能產生同事剪映可開啟的草稿，並從歷史草稿歸納剪輯慣例。
- 產出：`spikes/capcut/`（讀取器＋最小產生器）、`templates/capcut/<版本>/`（從真實草稿抽出的骨架，去除個人資訊）、`docs/spikes/P0-07-capcut.md`
- 驗收：
  - [ ] 解析 ≥ 3 份歷史草稿：列出每段的來源時間、縮放、位移、版面（填滿／16:9 置中＋背景）、遮罩或模糊做法、字幕樣式、音訊軌、台標
  - [ ] 歸納報告：常用縮放與位移、`fit` 版面使用時機、平均鏡頭長度、燒入字幕怎麼遮
  - [ ] 產生一份新草稿（3 段長片片段＋1 段口白＋3 句字幕＋台標），**在同事電腦的剪映打開正常**（需使用者協助測試）
  - [ ] 記錄剪映版本與是否有加密（Q17）；評估開源專案（如 pyJianYingDraft 類）可否參考
- 備註：`crypto_key_store.dat` 存在於部分草稿資料夾，需確認是否影響。

### P0-08 技術驗證：主體位置與自動裁切
- 狀態：todo
- 依賴：P0-04
- 估時：1.5 天
- 目標：在動畫風與寫實風畫面上，自動找出主體並決定 9:16 裁切。
- 產出：`spikes/reframe/`、`docs/spikes/P0-08-reframe.md`
- 驗收：
  - [ ] 從 2 支長片（外送＝動畫風、亡靈書＝寫實風）各抽 30 顆鏡頭，比較：看圖模型標框、顯著性偵測、動畫臉偵測
  - [ ] 以 P0-07 解析出的同事實際位移為對照，計算自動裁切與人工裁切的差距
  - [ ] 建議預設方法與「何時改用 16:9 置中＋背景」的規則

### P0-09 技術驗證：配音對齊與燒入字幕 OCR
- 狀態：todo
- 依賴：P0-03、P0-04
- 估時：1.5 天
- 參考：ADR-0008；AutoSub（`AutoSub_Portable`）
- 產出：`spikes/align-ocr/`、`docs/spikes/P0-09-align-ocr.md`
- 驗收：
  - [ ] 用外送鬼訂單的口白 txt＋MP3 做強制對齊，與同事的 AutoSub SRT 比較，句子起訖誤差中位數 ≤ 100 ms
  - [ ] 長片燒入字幕 OCR（RapidOCR 類 ONNX）：抽 5 分鐘，文字正確率與時間精度；自動偵測字幕區域
- 備註：AutoSub 原始碼在 `D:\AutoSub`（`core/aligner.py` 的 `align_script`、`core/asr_engine.py` 的 `run_asr`、`core/txt_parser.py`）。**不要修改 AutoSub**；建議做法二選一寫進報告：(a) 請使用者在 AutoSub 抽出 `autosub-core` 套件後以 git 依賴安裝；(b) 複製指定模組到 `engine/shorts_studio/vendor/autosub/` 並註明來源版本。

### P0-10 紙上試做：《天秤之下》（給同事看）
- 狀態：todo
- 依賴：P0-04
- 估時：1.5 天
- 參考：docs/08-ux-design.md、docs/questions-for-editor.md
- 目標：**寫程式之前**，先用人工＋AI 做出「工具未來會產生的東西」給同事看，確認方向對不對。
- 產出：`design/pilot/tianping/`（不進 git）：依長片劇本與 SRT 擬的口白 2 版、每句建議鏡頭（長片時間碼＋縮圖）、一份海報風格的靜態 HTML 簡報；可能的話加一份手工產生的剪映草稿（來自 P0-07）
- 驗收：
  - [ ] 同事看過並回饋：口白可用程度、選鏡對不對、最想要的功能（記在 `docs/trials/P0-10-feedback.md`）
  - [ ] 依回饋調整 P1 任務優先順序

## 新增任務

（開發中發現的工作加在這裡）
