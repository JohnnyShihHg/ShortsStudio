# 開發日誌

新紀錄加在最上方。格式：`## YYYY-MM-DD｜任務 ID｜摘要`，內容寫做了什麼、問題、後續注意。

## 2026-12-31｜Roadmap｜調整階段順序（P4 先於 P3、P3-01 暫緩）與更新 P4-04 本地粗剪配音＋網頁提示詞雙軌策略

- 做了什麼：
  - 依貴司確定採用官方 CLI 訂閱模式、不導入企業／付費 API 之決策，調整 [docs/07-roadmap.md](docs/07-roadmap.md)、[tasks/README.md](tasks/README.md)、[tasks/P4-team-extension.md](tasks/P4-team-extension.md) 與 [tasks/P3-standalone-app.md](tasks/P3-standalone-app.md)。
  - 將 **P4 執行順位提前至 P3 之前**，**P3 移至最後階段**；`P3-01` 標記 `blocked`（暫緩），並解除 `P3-02` 與 `P3-04` 對 `P3-01` 的依賴（`P3-04` 精簡為桌面官方 CLI ＋ MCP Server 雙路徑回歸測試）。
  - 改寫 **`P4-04`** 為「**本地即時粗剪配音 ＋ 網頁版正式配音提示詞包（免 API 雙軌工作流）**」：本地同步生成基礎語音供立即粗剪預覽（採 Windows SAPI／OneCore 或 `sherpa-onnx`，維持禁止打包 `edge_tts`），同時輸出 MiniMax／Gemini AI Studio 網頁版一鍵複製提示詞包，正式音檔拖回後自動對齊並 100% 保留鎖定段落。
  - 更新 **`P4-05`** 優先強化網頁版補鏡提示詞包與批次歸位（付費 API 直連留待未來選配），並標明 `P4-02` 依賴 P2 偏好系統。
- 遇到的問題：無。
- 後續注意：目前執行順序為 `P0 → P1（含 P1-16/P1-17）→ P2 → P4 → P3（P3-01 暫緩）`。

## 2026-12-31｜P1-15｜內建執行環境套件自動安裝流程與本機綠色免安裝包建置驗證

- 做了什麼：
  - 新增 `engine/shorts_studio/core/bootstrap.py` 與 TDD 測試 `engine/tests/test_bootstrap.py`（11/11 通過），統一檢查並安裝 4 項必要執行套件（`ffmpeg`、`silero_vad`、`paraformer_zh`、`cjk_fonts`），支援原子寫入、進度回報、冪等略過、tar 路徑穿越阻擋，以及本機 `D:\AutoSub\resources\` 快取唯讀複製失敗時自動改走下載。
  - 更新 `engine/shorts_studio/cli.py`（新增 `setup [--check] [--packages ...] [--json]`）與 `engine/shorts_studio/httpserver/server.py`（新增 Token 保護的 `GET /api/setup/status`、`POST /api/setup/install`、SSE `setup_progress`，並於 `/api/health` 回傳 `setup_ready`、`/api/state` 回傳 `setup_status`）。
  - 新增 `ui/src/components/SetupPanel.tsx` 並更新 `ui/src/bridge/{types,http}.ts`、`ui/src/components/TopBar.tsx`、`ui/src/App.tsx`、`ui/src/styles/poster.css`：啟動連線後若缺套件自動彈出面板並觸發安裝（亦可點「稍後處理」關閉不阻擋離線操作），頂部列顯示「環境套件」狀態與進度。
  - 更新 `desktop/ShortsStudioLauncher.cs` 並新增 `Start-ShortsStudio.cmd`：原始碼目錄直接啟動時自動補齊 `vendor/uv`、`engine/.venv`、`vendor/ffmpeg` 與 `ui/dist/index.html`（完整保留綠色版模式與 `--smoke-no-browser` 相容）。
  - 重新打包本地免安裝綠色版 `dist/ShortsStudio_Portable/`（`712.7 MB`），通過 `test_portable_bundle.py`（3/3，含 `%TEMP%` 精簡 `PATH` 隔離測試）、凍結版 `setup --check --json`（`ready: true`）與 `doctor --json`（`is_portable: true`、待機 RSS `61.27 MB`）、`ruff check` / `ruff format --check` / `pyright`（0 errors）/ `ui typecheck` 全綠。
- 遇到的問題：
  - `ui/vite.config.ts` 設了 `assetsInlineLimit: 100000000`，當字型放在 `ui/fonts/` 時會被 Vite base64 內嵌導致 `ui/dist/index.html` 膨脹到 55 MB；已調整 `BootstrapManager._fonts_target_dir()` 在原始碼開發目錄改放 `vendor/fonts/`（並補進 `.gitignore`），`ui/dist/index.html` 恢復為 `311.86 kB`，綠色版則仍放 `ui/fonts/` 由 HTTP `/fonts/` 供應。
  - `test_challenger_edge_cases.py` 掃描整個 `ui/src/` 字串 `backdrop-filter`，已移除 `poster.css` 註解中的該關鍵字。
- 後續注意：等使用者實測 `dist/ShortsStudio_Portable/ShortsStudio.exe` 後再決定後續任務（AI CLI 登入授權介面／`codex` 與 `gemini` MCP 掛載、P2 偏好學習或 P3 API 直連）。

## 2026-12-31｜P1-01～P1-14｜P1 核心引擎、桌面綠色可攜版與《三國暗影錄》實片端到端驗收完成

- 做了什麼：採 TDD 與三軌並行分工完成 P1 全數 14 項核心里程碑（`P1-01`～`P1-14`），交付支援雙流程之核心引擎、獨立桌面視窗外殼、免安裝綠色可攜包 `dist/ShortsStudio_Portable/`，並以唯讀複製之《1114-三國暗影錄AI》真實素材跑通雙模式端到端出片驗收（報告 `docs/trials/P1-portable-verification.md`）：
  - **Track A（`core/`、`httpserver/`、`mcp/`、`runtime/`、`hw/`、`workflows/`、`series/`）**：完成 `core/project.py` 可攜 `data/` 優先與指紋重定位（嚴格阻擋 `..` 穿越與 `-LOGO` 排除）、`CommandBus`＋`events.jsonl`（支援 `base_version` 衝突、`locked` 保護、`batch` 一次 `undo`、字幕微調不升版與 `based_on` 過期協調）、`ToolRegistry` 固定全數註冊 **48 個工具**（Pydantic 驗證＋白話錯誤）、綁定 `127.0.0.1`＋Token 之 HTTP/SSE/`206 Partial Content` Range 串流伺服器、`mcp/server.py` stdio/HTTP 雙接頭同步、官方 CLI 託管 `runtime/cli_runner.py`（未安裝／未登入時優雅降級 `manual_deterministic`）以及 `hw/`＋`doctor --json`。
  - **Track B（`media/`、`stages/`、`search/`、`prefs/`、`taxonomies/`、`plugin/skills/`）**：完成劇本 `.docx` 解析與長片台詞雙路徑索引（既有 SRT 短路 ＋ `sherpa-onnx` 分塊語音對齊退路）；支援**模式 A（`condense_original` 原片精華濃縮，含 ≤14 字短句切分，免 TTS 直通粗剪）**與**模式 B（`rewrite_narration` 重寫旁白，整合 `vendor/autosub`＋`sherpa-onnx` 單檔／多檔 MP3 強制對齊並即時卸載 ONNX 釋放記憶體）**；實作 540p 代理檔／切鏡／顯著性主體裁切、確定性 `< 1s` 段落自動排片 `build_timeline()`、**一鍵補鏡工作包**（`exports/missing_shots/` 真實 PNG 參考截圖 ＋ GPT/Gemini 生圖與 Google Flow `Veo 3.1-Lite` 提示詞）、**剪映免費版 6.0+ 零 VIP 雙軌草稿匯出器**（`enable_mask: false`＋片段級 `common_mask`＋`scale ≈ 2.0` 半放大模糊底＋雙代結構同步）及 `render_video`（ASS 底部新字幕 ＋ 右上 EBC 台標 ＋ `-16 LUFS` 響度正規化輸出 `1080×1920 30fps` mp4／SRT）。
  - **Track C（`ui/`、`desktop/`）**：以 `.NET Framework 4 csc.exe` 建置獨立免安裝啟動器 `ShortsStudio.exe`（Win32 Job Object 回收＋Edge `--app` 視窗，維持 `engine/` 零 UI 套件 import）；完成電影海報風格 UI（暖白紙 `#F4EEE3`／朱紅 `#C8281E`、零 `backdrop-filter`、外掛 `Noto Sans TC`／`Noto Serif TC` 字型），含雙模式剪輯腳本（紅筆提案與拆 EP2 提示）、配音對齊、雙 `<video>`＋Web Audio 主時鐘＋低解析 `<canvas>` 模糊模擬粗剪預覽台（含補鏡面板與節奏切換）與交付頁。
  - **綠色可攜版打包與真實案例端到端驗收（`P1-13` / `P1-14`）**：`scripts/build-portable.ps1` 產出免安裝綠色包 `dist/ShortsStudio_Portable/`（PyInstaller `--onedir` 排除 `torch`/`pytest` 等開發套件），經 `%TEMP%` 精簡 `PATH` 隔離測試全過、待機 RSS **~62 MB**（`<= 150 MB`）。`scripts/verify-real-case.ps1` 以綠色版執行檔對唯讀複製之 `1114-三國暗影錄AI` 跑通模式 A 與模式 B 雙路線：峰值 RSS **~449 MB**（`<= 700 MB`）、兩版剪映草稿 100% 通過免費版 6.0+ 零 VIP 與無縫檢查、`1080×1920 30fps` mp4 通過 `ffprobe` 與前後中抽幀檢驗、補鏡工作包成功產出參考 PNG 與 Flow 提示詞。
- 遇到的問題：實片驗收與 Gate 2 修復中陸續修正了模式 A 短句切分長度（`<= 14` 字）、16:9 透明台標右上角裁切與字幕遮罩定位、以及無雲端 AI 時補鏡工作包與 UI 預覽細節，皆已重打包進最新 `dist/ShortsStudio_Portable/`。
- 後續注意：進行後續 P2 進階功能（批次建案、AI 審片與精標深化）前，仍維持「絕不修改共用資料夾、不提交真實劇本／影片進 git、一切狀態修改必經 Command Bus＋`events.jsonl`」原則。

## 2026-12-31｜P0-07c/P0-02/P0-09/P0-08/P0-11｜Stage 1 技術收斂與 Schema v1 定稿完成

- 做了什麼：採 TDD 完成 P0 全部 5 項剩餘技術收斂與 Schema v1 定稿任務，同步執行 `scripts\check.ps1` 全綠（67 passed, 1 skipped；唯一 skip 為 `dataset/cache/` 未快取真實大型 MP3 時優雅略過外部音訊比對）：
  - **`P0-07c`（CapCut 免費版 6.0～10.0 零 VIP 相容）**：更新 `templates/capcut/cc-9.9/snippets.json` 與 `spikes/capcut/{generator,parser,verify_spike}.py`（報告 `docs/spikes/P0-07-capcut.md`、測試 `engine/tests/test_capcut_spike.py`）。強制 `video_effects.enable_mask = false`、燒入字幕遮罩改用疊加軌複製＋基礎免費模糊＋片段級 `common_mask`；廢除 `scale = 1.0` 與 `canvas_blur`，改採「底軌滿版放大（`scale >= 3.16049`）免費模糊＋上層前景半放大（預設 `scale = 2.0`，可調 `1.6–2.4`）」雙軌結構；根目錄與 `Timelines/<id>/draft_content.json` 位元組完全同步，且 `parser.py --verify` 新增零 VIP／無 `canvas_blur`／無 `1.0` 縮放強制斷言。
  - **`P0-02`（官方 CLI＋本機 HTTP 206＋MCP Proxy＋桌面啟動器＋雙緩衝預覽）**：建立 `spikes/desktop-cli-preview/`（報告 `docs/spikes/P0-02-desktop-cli-preview.md`、測試 `engine/tests/test_p002_spike.py`）。實作支援 Token 驗證與 `206 Partial Content` 串流的本機 HTTP＋MCP `stdio` Proxy（單一寫入來源、同步 `locked` 保護，並避開 `HTTP_PROXY` 劫持 `127.0.0.1`）；探測 `claude`/`codex`/`gemini` 未安裝時優雅降級 `manual_deterministic`；驗證 `.NET Framework 4 csc.exe` + Win32 Job Object + `msedge.exe --app` 原生免安裝啟動器零殘留；`preview.html` 驗證雙 `<video>` 交替預載＋Web Audio 主時鐘＋低解析 `<canvas>` 模糊模擬（零 `backdrop-filter`）。
  - **`P0-09`（AutoSub 移植對齊＋雙路徑長片台詞抽取＋ONNX 記憶體控管）**：唯讀移植 `D:\AutoSub\core\{aligner,asr_engine,txt_parser}.py` 至 `engine/shorts_studio/vendor/autosub/`（加 `adapter.py` 對接 `vendor/ffmpeg` 與 `vendor/models` 並限制 `<= 4` 執行緒與 `BELOW_NORMAL` 優先權），建立 `spikes/align-ocr/`（報告 `docs/spikes/P0-09-align-ocr.md`、測試 `engine/tests/test_align_ocr_spike.py`）。60 秒中文強制對齊起訖誤差中位數 **80.0 ms / 100.0 ms**（`<= 100 ms`），多檔 MP3 拼接對齊正常；既有 `.srt` 10 幀底部遮罩定位耗時 **1.531 s**（`< 2 s`），無 SRT 退路以底部字幕條差異偵測＋4 執行緒 `sherpa-onnx` 對齊；Paraformer 推論峰值 RSS **402.57 MB**（`<= 700 MB`），`clear_recognizer_cache()` + `gc.collect()` 卸載後回落至 **123.17 MB**（`<= 150 MB`）。
  - **`P0-08`（離線主體顯著性偵測＋夾限公式＋半放大補底切換）**：建立 `spikes/reframe/`（報告 `docs/spikes/P0-08-reframe.md`、測試 `engine/tests/test_reframe_spike.py`）。實作純 `vendor/ffmpeg` + `numpy` 離線顯著性與水平分群偵測器（遮罩排除底部字幕與右上台標）、定案 `(cx, cy, zoom)` 無黑邊夾限公式與 `fit_blur`（`fit_zoom = 2.0`）切換規則。`master_16x9.mp4` 6 場實測平均 `cx` 誤差 **0.00052**、平均 IoU **0.9570**、版面切換準確率 **100%（6/6）**、夾限違規 **0**；稽查快取真實草稿 21 段 `fill` 片段亦 **0/21** 違規。
  - **`P0-11`（Schema v1 一次性修訂與 `media-index.v1`）**：依 ADR-0009/0010 原地修訂 `schemas/*.v1.json`、`schemas/examples/*.v1.json`、`engine/shorts_studio/core/schemas.py` 與 `engine/tests/test_schemas.py`。新增雙模式 `narration.v1`、`crop.mode = "shots"` 與雙軌音訊 `timeline.v1`、多檔拼接 `voiceover.v1`、補鏡工作包參考圖與提示詞 `project.v1`、強化所有 `relativePath` 嚴格阻擋 `..` 目錄穿越、統一英文分類法、移除淘汰的 `stage-manifest.v1.json` 並新增 `schemas/media-index.v1.json`。
- 遇到的問題：Windows 下若設 `HTTP_PROXY` 會劫持 `127.0.0.1` 導致本機 MCP proxy 失敗（已明確設定 `ProxyHandler({})` 繞過）；`.NET 4` `Encoding.UTF8` 預設含 BOM（P1 啟動器需用 `UTF8Encoding(false)`）；`uv` `.venv\Scripts\python.exe` shim 形成雙層行程（已透過 Win32 Job Object 解決）。
- 後續注意：P0 除真實同事電腦實機開檔回饋 `P0-07b`（`blocked`，不阻塞開發）外已全數完成，下一階段正式進入 P1 垂直切片與免安裝綠色版 `dist/ShortsStudio_Portable/` 開發（`P1-01` 起）。

## 2026-12-31｜P0-10b & ADR-0010｜剪輯師訪談完成：確立雙模式腳本、剪映免費版 6.0+ 零 VIP 相容、補鏡截圖包、TDD 與免安裝綠色版實片驗收

- 做了什麼：歸檔剪輯同事訪談回覆至 `docs/questions-for-editor.md` 與 `docs/trials/P0-10-feedback.md`，將 `P0-10b` 標為 `done`，新增 `docs/adr/0010-editor-interview-dual-mode-free-capcut-portable.md`（已接受），並同步更新 `AGENTS.md`、`README.md`、`docs/00,02,03,06,08` 與 `tasks/P0`–`P3`。確立：(1) P1 原生雙主流程——模式 A「原片精華濃縮（45–180s，超長拆 EP2，免 TTS 直接沿用原片口白＋原片配樂直通粗剪預覽）」與模式 B「重寫／混編旁白（MiniMax TTS＋SUNO 配樂）」；(2) 剪映免費版（橫跨舊版 6.0 與最新版 10.0）硬約束——嚴禁付費特效遮罩（`video_effects.enable_mask` 必須為 `false`，改用雙軌複製＋片段級 `common_mask` 影片蒙版），並廢除 `scale=1.0` 小圖置中改為「半放大 `scale≈2.0`＋底軌放大免費模糊底」（新增 `P0-07c`）；(3) 升級「一鍵補鏡工作包」自動從原片擷取前後參考 PNG 截圖＋GPT/Gemini 生圖與 Google Flow `Veo 3.1-Lite` 提示詞；(4) 全程強制 TDD 開發，主交付為免安裝綠色可攜版 `dist/ShortsStudio_Portable/`（`P1-13`），並指定唯讀複製 `01 腳本\第5期\1114-三國暗影錄AI` 真實素材至本機暫存完成自主端到端出片驗收（`P1-14`）。
- 遇到的問題：`P0-07a` 初版產生器之 `video_effects.enable_mask=true` 與 `canvas_blur` 在剪映免費版 6.0 可能觸發 VIP 限制或不相容，且 `scale=1.0` 經同事確認畫面太小不用，已排入 `P0-07c` 與 `P1-12` 修正。
- 後續注意：接下來啟動 `/teamwork` 多代理 TDD 開發，由 `P0-07c`、`P0-02`、`P0-09`、`P0-08`、`P0-11` 一路推進完成 `P1-01`～`P1-14`，最終以 `dist/ShortsStudio_Portable/` 對本機複製之 `1114-三國暗影錄AI` 完成雙模式剪映草稿＋9:16 mp4＋SRT＋補鏡截圖包自主驗收。

## 2026-12-30｜P0-10a｜《天秤之下》紙上試做包與初版剪映草稿預覽完成

- 做了什麼：以 Python 標準庫（`zipfile` + `xml.etree.ElementTree`）解析快取之《天秤之下：死者之書(旁白逐字).docx》搭配既有 AutoSub SRT，並以 `vendor/ffmpeg` 唯讀抽樣擷取 16 張關鍵影格縮圖（`design/pilot/tianping/thumbs/`）。於 gitignored 的 `design/pilot/tianping/` 產出 2 版不破梗 Short 口白（版本 A 第一人稱 26 句／約 39.6s、版本 B 禁忌規則 25 句／約 38.6s，逐句驗證 4–9 字且無結局暴雷）、自然標點 TTS 複製稿、`proposal.json`、符合 `docs/08` 明亮電影海報風格的單檔靜態 HTML 簡報 `index.html`（1.07 MB，內嵌 12 張 base64 縮圖、零外部 CDN、零 `backdrop-filter`），並以 `P0-07a` 產生器附帶產出通過 `parser.py --verify --require-features` 的初版剪映草稿預覽 `Tianping-Short-v1/`（引用正斜線 UNC 無台標長片與台標 PNG，靜音導引音軌以 placeholder 內嵌）。順手修復 `spikes/capcut/generator.py` 離線 stat UNC 路徑會拋 `PermissionError` 的問題，並將 `docs/spikes/P0-07-capcut.md` §5 帳號名去識別化。
- 遇到的問題：離線沙盒執行 `generate_draft(embed_media=False)` 對 UNC 路徑做 `Path.is_file()` 統計檔案大小時觸發 WinError 65，已改為跳過 `//` UNC 路徑並保護 `OSError`。
- 後續注意：第一批次（`P0-04`、`P0-07a`、`P0-10a`）已全數完成並獨立 commit；待明天使用者帶兩份測試草稿與 `index.html` 至同事電腦實測並回填 `P0-07b`／`P0-10b`（及 Q1–Q17）。下一批次技術任務為 `P0-02`。

## 2026-12-30｜P0-07a｜剪映草稿解析、去識別化骨架範本與測試草稿產生完成

- 做了什麼：完整解析 4 份快取真實草稿（外送鬼訂單 9.9→10.0、三國暗影錄 9.7→9.8、天空無僥倖 9.2→9.3、月桂樹神話 9.3→9.4），確認全部 `draft_content.json` 皆為未加密明文 JSON、根目錄與 `Timelines/<timeline_id>/draft_content.json` 位元組完全一致、燒入字幕模糊帶實作採疊加軌副本＋`video_effects` 模糊（`7399464929830423813`）＋`common_mask` 鏡面（`7374021024985125377`），跨鏡裁切以相鄰無縫 `segment` 為主。抽出徹底去識別化的 `templates/capcut/cc-9.9/`，建立 `spikes/capcut/{parser,generator,verify_spike}.py` 與 `docs/spikes/P0-07-capcut.md`，並產出 `spikes/capcut/out/ShortsStudio-Test-v1/`（3 段無縫片段含 1 段 `fit_blur`、字幕模糊遮罩、A1 口白、30s→12s 裁切配樂＋1.5s 淡出、3 句字幕、獨立台標軌，素材 `--embed-media` 以 placeholder 引用）通過 `parser.py --verify --require-features`。
- 遇到的問題：無阻塞問題；歷史草稿 `canvases` 多為 `canvas_color`，月桂樹神話實作 `fit_blur` 採雙軌模糊底，產生器先輸出原生 `canvas_blur` 並於 `P0-07b` 實機驗證。
- 後續注意：明天由使用者將 `spikes/capcut/out/ShortsStudio-Test-v1/` 複製至同事電腦 CapCut 草稿目錄實測開啟並回報精確版本（Q17）；`canvas_blur` 與特效／遮罩快取 ID 是否能跨機直接渲染為 `P0-07b` 核心確認點。

## 2026-12-30｜P0-04｜唯讀歷史資料集清單與《天秤之下》盤點完成

- 做了什麼：新增 `scripts/build-dataset.ps1` 與 `scripts/build_dataset.py`（嚴格唯讀 API、不複製 `.mp4/.mov/.mp3/.wav`、小檔上限 5 MB 單向快取至 `dataset/cache/`），產出 `dataset/manifest.json`（涵蓋 10 集：外送鬼訂單、天空無僥倖、三國暗影錄、傷痕開成花、月桂樹神話、特平案、亡靈書審判／天秤之下，另附玫瑰塔之春、民俗禁忌譚、飛天內褲 RAP）與 `docs/spikes/P0-04-dataset.md`。已快取 5 份剪映草稿 JSON／伴隨檔、`Shorts-設定.txt` 與外送鬼訂單／天秤之下小型文件共 93 檔至 `dataset/cache/`（不進 git）。
- 遇到的問題：(1) 沙盒無網路存取，依規則僅單一 SMB 掃描指令使用 `BypassSandbox: true`；(2) 初版 `referenced_media_hints` 帶入原始 UNC 伺服器與個人資料夾名稱，已改寫 `sanitize_media_hint` 去識別化為 `share_ai_story/`、`<unc_other>/`、`<local>/` 並排除 `Thumbs.db`；(3) 《天秤之下》的既有 SRT 為針對 Short 摘錄對齊的長片時間碼（非全片逐字字幕），`亡靈書審判AI-逐字稿.MP3` 為長片音檔，目前尚未有 Short TTS、剪映草稿或成品 mp4。
- 後續注意：進行 `P0-07a` 與 `P0-10a` 時直接讀取 `dataset/cache/`；注意 `外送鬼訂單` 草稿原引用的排播無台標長片已移出排播目錄，`三國暗影錄` 長片位於另一共用目錄。

## 2026-12-30｜ADR-0009｜架構審查收斂：獨立桌面優先、託管官方 CLI OAuth、ToolRegistry 雙接頭與流程瘦身

- 做了什麼：完成全儲存庫架構與可行性審查，經使用者拍板新增 `docs/adr/0009-standalone-cli-oauth-slim-workflow.md`（已接受），並同步更新 `README.md`、`AGENTS.md`、`ADR-0001/0002/0003/0005/0006`、`docs/01`–`08` 與 `tasks/P0`–`P4`。保留夥伴已完成的 `P0-01`、`P0-03`、`P0-05`、`P0-06` 全部程式碼與測試成果；重排 P0 讓 `P0-07`（剪映草稿實測）與 `P0-02`（官方 CLI 連本機 MCP＋雙緩衝影音預覽）無須等待 `P0-04` 最優先執行，並新增 `P0-11` 於進 P1 前一次性原地補齊 Schema v1（豁免 migration）；P1 改按垂直切片推進直接交付獨立桌面視窗外殼，P3 瘦身為企業 API／Vertex AI 直連與自動更新。
- 遇到的問題：(1) Antigravity `aux_pane` 側欄寬度（~600px）裝不下 1280px 海報三欄版面，而 `global` 全頁不支援 `sendMessage`；(2) 原流程引擎「動態隱藏 MCP 工具」與獨立 `storyboard (owner: ai)` 階段會造成跨步查劇本失明、Prompt Cache 失效與步驟斷鏈；(3) 跨文件存在分類法中英文列舉不一致、長片台詞來源優先序相反及任務編號漂移，已全數對齊；(4) 開發機目前未裝 `cargo`/`rustc`/`cl` 與 `claude`/`codex`/`gemini` CLI（`node` 已安裝），已納入 `P0-02` 環境驗證項目。
- 後續注意：開工下一步依 `tasks/P0-foundation.md` 順序優先執行 `P0-07`（需使用者核准唯讀存取 `\\10.3.19.234\...`）與 `P0-02`；低規目標硬體（i5-4570／8 GB）務必遵守 ONNX 模型隨用隨卸、既有 SRT 優先短路、前端禁用 `<video>` 上層即時 `backdrop-filter`。

## 2026-12-30｜P0-03｜引擎打包驗證完成並接受 ADR-0002

- 做了什麼：唯讀複製 `D:\AutoSub\resources\models\` 至 `vendor/models/`（232.78 MB，未修改 `D:\AutoSub`），建立 `spikes/packaging/`（`pyproject.toml`、`make_zh_audio.py`、`asr_spike.py`、`build_portable_python.py`、`build_pyinstaller.py`、`verify_isolated.py`、`results.json`），以 `edge-tts` 合成 60.00 秒中文測試旁白（不進 git），於 `%TEMP%` 隔離目錄＋精簡 `PATH` 實測兩種打包方案。決議採用 **PyInstaller `--onedir`**（80.54 MB、冷啟動 2.449 s、熱啟動中位數 0.429 s、60s 辨識 11.930 s、RTF 0.1488；優於可攜式 Python 的 104.85 MB／4.998 s／0.602 s／14.831 s／RTF 0.1740），寫入 `docs/spikes/P0-03-packaging.md` 並將 `ADR-0002` 改為已接受。`scripts\check.ps1` 維持全綠（37 passed）。
- 遇到的問題：(1) 本機未安裝 Windows Sandbox，改採 repo 外 `%TEMP%` 隔離目錄＋清除 Python/venv/uv 環境變數與精簡 `PATH` 驗證，報告中已註明後續於 P1-14 補做乾淨電腦／Sandbox 驗證；(2) PyInstaller `--onedir` 在繁中 Windows（`cp950`）忽略 `PYTHONUTF8=1`，印出 Paraformer 回傳的簡體字時觸發 `UnicodeEncodeError`，於 `asr_spike.py` 補上 `sys.stdout.reconfigure(encoding="utf-8")` 後解決；(3) `sherpa-onnx 2.0.4` 已拆出 `sherpa-onnx-core`。
- 後續注意：正式引擎 CLI／MCP 入口必須明確設定 UTF-8 stdout/stderr；模型（~233 MB）與 `ffmpeg` 需與引擎主程式分離存放；禁止使用 `--onefile`。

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
