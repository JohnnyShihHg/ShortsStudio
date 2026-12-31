# P1 核心引擎＋免安裝綠色桌面版 MVP（雙模式、TDD 與實片出片驗收）

目標：依 [ADR-0009](../docs/adr/0009-standalone-cli-oauth-slim-workflow.md) 與 [ADR-0010](../docs/adr/0010-editor-interview-dual-mode-free-capcut-portable.md)，全程採用 **TDD（先寫失敗測試 → 實作通過 → 重構檢查）** 與**垂直切片**推進，交付解壓即用的**免安裝綠色桌面版 `dist/ShortsStudio_Portable/`**，完整支援**「模式 A：原片精華濃縮（45–180s，免 TTS 直通粗剪）」**與**「模式 B：重寫／混編旁白（MiniMax TTS＋SUNO）」**、**一鍵補鏡截圖＋Flow `Veo 3.1-Lite` 提示詞包**、**剪映免費版（6.0～10.0）零 VIP 草稿輸出**與 **9:16 成品 mp4／SRT 出片**，並以唯讀複製自共用資料夾的真實案例完成自主出片驗證。

---

## 切片 0：核心底座、雙接頭伺服器與桌面外殼（TDD）

### P1-01 專案存取、可攜資料目錄、媒體根目錄與歸檔重定位
- 狀態：todo
- 依賴：P0-11
- 估時：2 天
- 參考：docs/03 §1–2、docs/06 §1
- 產出：先寫 `tests/test_project.py` → 實作 `core/project.py`、`core/artifacts.py`、`core/settings.py`
- 驗收：
  - [ ] TDD 測試涵蓋：綠色可攜模式（自動優先使用執行檔旁 `data/`）、專案整包搬移重開、嚴格阻擋 `..` 路徑穿越
  - [ ] 媒體根目錄對應（含本機複製目錄與 UNC 路徑）；指紋採 `size + head64k_sha1 + tail64k_sha1`，檔案搬移後可自動重定位；同集有／無 `-LOGO` 母帶自動優先選無台標版；`.lock` 單一寫入保護

### P1-02 Command Bus 與事件紀錄
- 狀態：todo
- 依賴：P1-01
- 估時：2.5 天
- 參考：docs/03 §10、ADR-0004
- 產出：先寫 `tests/test_commands.py` → 實作 `core/commands/`、`core/events.py`
- 驗收：
  - [ ] TDD 測試涵蓋：時間軸 op（含 `trim`/`slip` 自動同步內部 `shots[]`、紅筆 `propose`/`accept`/`reject`、`pick_candidate`）、口白整段快照 `save_narration` 與不升版字幕微調 `update_caption_text`
  - [ ] `base_version` 衝突檢測、`locked` 保護、`batch` 一次 `undo` 復原到底等於初始狀態
  - [ ] 每次修改寫入 `events.jsonl`（含英文穩定分類標籤快照與定稿口白修改範例對）

### P1-03 ToolRegistry、系列模板與 `based_on` 過期協調
- 狀態：todo
- 依賴：P1-02
- 估時：2 天
- 參考：ADR-0009、docs/02、docs/03 §8、docs/04
- 產出：先寫 `tests/test_tool_registry.py` → 實作 `core/tool_registry.py`、`core/staleness.py`、`workflows/ai-story-short-v1.yaml`、`series/ebc-ai-story.yaml`
- 驗收：
  - [ ] `ToolRegistry` 統一執行 Pydantic 驗證、`visibility` 控管、`locked` 攔截與白話錯誤轉換；全部工具固定註冊不隱藏
  - [ ] `based_on` 過期偵測正確區分「僅改 `caption_text` 字幕字（不過期）」與「改腳本／口白內容（下游標待同步，重排保留 `locked` 段落）」

### P1-04 本機雙接頭伺服器（HTTP/SSE/Range ＋ MCP）、背景佇列與官方 CLI 託管
- 狀態：todo
- 依賴：P1-03、P0-02、P0-03
- 估時：3 天
- 參考：docs/01 §1–3、docs/04、docs/06 §2
- 產出：先寫 `tests/test_http_and_mcp.py` → 實作 `httpserver/`（`/api/*`、SSE、`/media/*` HTTP `206` Range 串流，僅綁 `127.0.0.1`＋token）、`mcp/server.py`（薄轉接 `ToolRegistry`）、`runtime/cli_runner.py`（託管官方 `claude`／`codex`／`gemini` CLI 按需喚醒與閒置釋放；未登入時優雅降級不影響純手動與確定性功能）、`core/jobs.py`、`hw/`、`doctor`（強制 UTF-8 stdout/stderr）
- 驗收：
  - [ ] HTTP `/api/tools/*` 與 MCP 呼叫同一工具結果完全一致，SSE 即時推播狀態更新，`/media/*` 正確回應 `206 Partial Content` Range 請求
  - [ ] `doctor --json` 完整回報引擎、ffmpeg、編碼器、ONNX 模型、媒體根目錄、剪映草稿目錄與 CLI 執行期狀態

### P1-05 獨立桌面視窗外殼、HttpHostBridge 與海報設計系統
- 狀態：todo
- 依賴：P1-04
- 估時：3 天
- 參考：docs/01 §2、docs/06 §1、docs/08 全文
- 產出：`desktop/`（獨立於 `engine/` 外的桌面視窗啟動器，自動拉起 `shorts-studio-engine serve` sidecar、開啟原生 WebView2／Tauri 桌面視窗並於關閉時乾淨回收子行程）、`ui/src/bridge/http.ts`、首頁海報牆＋副導狀態角標、頂部四步自由分頁列（`剪輯腳本 / 配音 / 粗剪預覽 / 交付`）、海報設計系統（暖白紙 `#F4EEE3`、朱紅 `#C8281E`、內嵌思源宋體／思源黑體、紅筆提案元件、防連點等待態）
- 驗收：
  - [ ] `engine/` 維持零 UI 套件 import（`test_cli.py` 通過）；前端僅依賴 `HostBridge`
  - [ ] 視窗開啟與關閉生命週期穩定無孤兒行程，外觀符合 `docs/08`（無卡片網格、無聊天氣泡牆）

---

## 切片 1：① 雙模式剪輯腳本 → ② 配音對齊（TDD）

### P1-06 劇本 docx 解析與長片台詞索引（既有 SRT 短路 ＋ 語音／OCR 退路）
- 狀態：todo
- 依賴：P1-01、P0-09
- 估時：2 天
- 參考：docs/03 §3–4
- 產出：先寫 `tests/test_script_and_lines.py` → 實作 `media/script_docx.py`（標準庫／輕量解析 docx → `script.v1`，支援跨子目錄自動搜劇本）、`media/lines.py`（優先秒讀既有 AutoSub `.srt`/`.ass`；無 SRT 時支援以 `sherpa-onnx`／底部差異 OCR 對齊劇本台詞時間碼，用畢即卸載 ONNX 釋放記憶體）
- 驗收：
  - [ ] 解析歷史劇本 docx 幕／場景／畫面／台詞／OS 分類正確率 ≥ 90%
  - [ ] 建立「劇本句子 ↔ 長片時間區間」對應，建案後即可立即進入 ① 剪輯腳本畫面

### P1-07 ① 雙模式剪輯腳本工具、Skill 與畫面（45–180s，超長拆 EP2）
- 狀態：todo
- 依賴：P1-05、P1-06
- 估時：3 天
- 參考：ADR-0010、docs/03 §5、docs/08 §3
- 產出：先寫 `tests/test_narrate.py` → 實作 `stages/narrate/`（支援**模式 A `condense_original` 濃縮提取原劇本台詞與 `source_span`［含無雲端 AI 時的確定性劇本精華抽取保底］** 與 **模式 B `rewrite_narration` 重寫／混編旁白**；45–180s 時長估算與 >180s 自動拆 `EP1/EP2` 提示；匯出逐行字幕稿與 **MiniMax TTS 自然標點配音稿**）、Skill `story-narration` 與 `shorts-studio-operator`、`ui/src/views/narration/`
- 驗收：
  - [ ] 模式 A 選完濃縮腳本按「直接粗剪預覽 →」可免匯入 TTS 直接產生含原片聲音之時間軸進入步驟 ③
  - [ ] 模式 B 支援紅筆提案「採用／不要」、中文輸入法防抖存檔、一鍵複製 MiniMax TTS 自然斷句稿；超過 180 秒正確顯示拆 EP2 提示

### P1-08 ② 配音對齊階段（MiniMax 單檔／多檔拼接 ＋ SUNO 配樂）與畫面
- 狀態：todo
- 依賴：P1-07、P0-09
- 估時：2 天
- 參考：docs/03 §6、docs/06 §2
- 產出：先寫 `tests/test_voice_align.py` → 實作 `stages/voice/`、`media/align.py`（整合 `vendor/autosub` 與 `sherpa-onnx` 強制對齊，支援單檔或多檔分句 MP3 自動拼接與選配 SUNO 配樂匯入，**對齊完立即卸載 ONNX 釋放記憶體並自動觸發 `build_timeline`**）、`ui/src/views/voice/`
- 驗收：
  - [ ] 單檔與多檔分句音檔對齊起訖誤差中位數 ≤ 100 ms；峰值 RSS ≤ 700 MB、卸載後 ≤ 150 MB

---

## 切片 2：背景索引 ＋ ③ 粗剪預覽與一鍵補鏡包 → ④ 免費版剪映草稿與 9:16 mp4 出片（TDD）

### P1-09 單次讀取母帶 540p 代理檔、切鏡、縮圖與主體自動裁切
- 狀態：todo
- 依賴：P1-04、P1-06、P0-08、P0-09
- 估時：2.5 天
- 參考：docs/01 §3、docs/06 §2、P0-08 報告
- 產出：先寫 `tests/test_ingest_and_reframe.py` → 實作 `media/{proxy,scenes,sheets,ocr,reframe,annotate}.py`、`stages/ingest/`、`taxonomies/ai-story.yaml`
- 驗收：
  - [ ] 母帶單次順序讀取產出本機 `proxy/`（540p、GOP 0.5s、`BELOW_NORMAL_PRIORITY_CLASS`、`-threads 2`）、鏡頭切點、燒入字幕遮罩框 `{y, h}` 與每鏡預設裁切（單人 `fill` 夾限防黑邊、寬景／雙人 `fit_blur` 半放大 `scale ≈ 2.0`）
  - [ ] 無雲端 VLM 時亦能靠劇本對照＋本機輕量顯著性分析獨立完成全流程排片；有 AI 時支援對入圍候選鏡頭延遲看圖精標

### P1-10 確定性段落自動排片（`build_timeline`）、剪接調整工具與「一鍵補鏡工作包」
- 狀態：todo
- 依賴：P1-07、P1-08、P1-09
- 估時：3 天
- 參考：ADR-0010、docs/03 §7 & §11、docs/04 §3
- 產出：先寫 `tests/test_timeline_and_missing_shots.py` → 實作 `stages/arrange/`（同時支援**模式 A 原片音軌＋原片配樂**與**模式 B TTS 音軌＋SUNO 配樂**的確定性段落 `build_timeline()`、`set_pacing`、全部時間軸與單鏡 `shots[]` 調整工具）、`media/importers/` 與**一鍵補鏡工作包產生器**（缺鏡處自動用 `ffmpeg` 擷取原片前後參考 PNG 截圖至 `exports/missing_shots/<request_id>/` 並產生 GPT/Gemini 生圖＋Google Flow `Veo 3.1-Lite` 提示詞）、Skill `shot-picking`
- 驗收：
  - [ ] 模式 A 與模式 B 皆能在 < 1 秒排出無縫段落時間軸（含內部 `shots[]`、5 組 `candidates[]`、字幕遮罩與自動裁切至片尾的音軌）
  - [ ] 缺鏡段落可一鍵產出真實 PNG 參考截圖與生圖／Flow `Veo 3.1-Lite` 提示詞；匯入外部 9:16 影片或靜態圖（自動慢推、`sub_blur: "off"`）可自動歸位

### P1-11 ③ 粗剪預覽海報工作台畫面（雙緩衝流暢預覽 ＋ 補鏡面板）
- 狀態：todo
- 依賴：P1-05、P1-10、P0-02
- 估時：3.5 天
- 參考：docs/08 §1–3
- 產出：`ui/src/views/arrange/`：左腳本對照（點句跳轉、行內「僅改字幕錯字」vs「改稿重配」）、中 9:16 海報粗剪預覽（**雙 `<video>` 緩衝＋Web Audio 主時鐘**、**低解析 `<canvas>` 模擬免費版雙軌字幕模糊遮罩與半放大模糊底**、台標與新字幕疊加、**「節奏：快 ／ 標準 ／ 緩」**切換）、右備選段落與**一鍵補鏡工作包檢視／複製／拖入歸位**、底部膠卷時間軸與副導輸入線
- 驗收：
  - [ ] 多段落連續粗剪預覽音畫同步、跨段無黑屏、零 `backdrop-filter`
  - [ ] 手動換備選、調水平偏移、切滿版／半放大補底、改字幕錯字、複製補鏡提示詞皆立即可用並寫入 `events.jsonl`

### P1-12 剪映免費版（6.0～10.0）草稿輸出、9:16 mp4／SRT 出片渲染與 ④ 交付畫面
- 狀態：todo
- 依賴：P1-10、P1-11、P0-07c
- 估時：4 天
- 參考：ADR-0008、ADR-0010、docs/03 §9、P0-07c 報告
- 產出：先寫 `tests/test_deliver_capcut_and_render.py` → 實作 `stages/deliver/capcut/`（將 `shots[]` 展開為無縫 `segment`、**免費版雙軌影片蒙版字幕模糊 `enable_mask: false`**、**雙軌免費半放大模糊底 `scale ≈ 2.0`**、雙代結構相容 6.0 與 10.0、獨立最上層台標軌）、`media/render.py`（以 `vendor/ffmpeg` 直接渲染視覺一致之 **9:16 成品 mp4**＋`export_srt`＋`media/qc.py`）、`ui/src/views/deliver/`
- 驗收：
  - [ ] 產出之剪映草稿 100% 通過免費版零 VIP 鎖、零縫隙、雙版本結構與素材路徑完整性測試；重複輸出自動編號（`-v1`、`-v2`）絕不覆蓋既有草稿
  - [ ] 產出之 **9:16 成品 mp4** 與 **SRT** 經 `ffprobe` 驗證解析度 `1080×1920`、30fps、音軌響度正常、畫面無黑幀且底部原字幕已模糊遮蔽並疊好新字幕與台標

---

## 切片 3：免安裝綠色版打包與真實案例複製出片自主驗收

### P1-13 免安裝綠色版一鍵打包（`dist/ShortsStudio_Portable/`）
- 狀態：todo
- 依賴：P1-05、P1-11、P1-12、P0-03
- 估時：2 天
- 參考：ADR-0010、docs/06 全文
- 產出：`scripts/build-portable.ps1`、打包測試 `tests/test_portable_bundle.py`，輸出完整免安裝綠色目錄 `dist/ShortsStudio_Portable/`（含 `ShortsStudio.exe` 桌面視窗啟動器、`ShortsStudio-CLI.cmd`、`engine/` PyInstaller `--onedir`［顯式排除 torch/pytest 等開發套件］、`ui/` 內嵌字型靜態檔、`vendor/ffmpeg/`、`models/`、`series/`、`workflows/`、`taxonomies/`、`templates/capcut/`、`plugin/skills/`、預設 `data/`）
- 驗收：
  - [ ] 將 `dist/ShortsStudio_Portable/` 複製至 repo 外隔離目錄（如 `%TEMP%\ShortsStudio_Isolated_Test\`）並將 `PATH` 縮減為 `C:\Windows\System32;C:\Windows`（清除所有 `PYTHON*`/`UV_*`/`NODE*` 環境變數）後：
    1. `engine\shorts-studio-engine.exe doctor --json` 全綠；
    2. 啟動桌面服務端點回應前端 UI 與 `/api/*` 健康檢查正常，關閉後無殘留孤兒行程；
    3. 執行期不含任何違規大型開發套件，引擎待機記憶體 ≤ 150 MB

### P1-14 真實案例（`1114-三國暗影錄AI`）本機複製端到端出片自主驗收
- 狀態：todo
- 依賴：P1-13
- 估時：2 天
- 參考：ADR-0010、AGENTS.md
- 目標：嚴格唯讀從 **`\\10.3.19.234\給12樓攝影中心\攝影暫存區\羅令媛\【東森AI說故事】\01 腳本\第5期\1114-三國暗影錄AI`**（以及其對應之長片母帶與【壓框素材】台標檔）單向複製測試素材至本機 gitignored 驗證目錄（`dataset/cache/real_e2e_verify/sanguo/`），**直接使用打包完成的免安裝綠色版 `dist/ShortsStudio_Portable/`** 執行端到端出片，並與該資料夾內同事真實歷史成品／草稿對照完成自動化＋抽幀視覺檢驗。
- 產出：自動化實片驗收腳本 `scripts/verify-real-case.ps1`（或 `.py`）、實片驗證報告 `docs/trials/P1-portable-verification.md`（不提交同事原始劇本文字與真實影片進 git）
- 驗收：
  - [ ] 共用資料夾 `\\10.3.19.234\...` 零寫入、零修改（所有測試讀寫均在本機 `dataset/cache/real_e2e_verify/` 內完成）
  - [ ] 使用 `dist/ShortsStudio_Portable/` 對 `1114-三國暗影錄AI` 本機複製素材跑通**模式 A（原片精華濃縮直通出片）**與**模式 B（口白＋配音 MP3 對齊出片）**，成功產出：
    1. **免費版 6.0+ 相容剪映草稿資料夾**（通過零 VIP 特效遮罩鎖、微秒 0 縫隙、素材 100% 可解析檢查）；
    2. **時間精準對齊之 `.srt` 字幕檔**；
    3. **實際可播放之 9:16 成品 `.mp4`**（通過 `ffprobe` 音視訊流檢查，並自動抽取前／中／後關鍵影格確認：9:16 構圖正常、底部原燒入字幕已被模糊遮蔽、新字幕與右上台標清晰呈現、音訊非靜音）；
    4. **一鍵補鏡工作包**（確認 `exports/missing_shots/` 內產出原片參考 PNG 截圖與 GPT/Gemini 生圖＋Flow `Veo 3.1-Lite` 提示詞）
  - [ ] 全流程引擎峰值記憶體 ≤ 700 MB，`scripts\check.ps1` 全綠，`git status` 乾淨無殘留敏感素材

## 新增任務

（開發中發現的工作加在這裡）
