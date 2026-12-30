# P1 核心引擎＋獨立桌面 MVP（兼相容 MCP 外掛，約 6 週）

目標：依 [ADR-0009](../docs/adr/0009-standalone-cli-oauth-slim-workflow.md)，以**垂直薄切片（Vertical Slices）**推進，直接交付**獨立桌面視窗（Tauri v2 / WebView2）＋ 背景託管官方 CLI 訂閱 OAuth ＋ 剪映草稿輸出**端到端可用版本；同事不需開開發者 IDE、在自己 8 GB 舊電腦上即可順暢完成 Short（且沒登入 AI 也能純手動走完）；同時引擎暴露固定清單本機 MCP Server 供工程於 Antigravity 除錯。

推進順序：**切片 0（底座＋雙接頭外殼打通） → 切片 1（① 口白 → ② 配音端到端） → 切片 2（背景索引＋③ 段落排片剪接 → ④ 剪映草稿交付） → 切片 3（外部補鏡＋備案出片＋安裝檔與同事試用）**。

---

## 切片 0：核心底座與桌面雙接頭外殼打通

### P1-01 專案存取、媒體根目錄與歸檔自動重定位
- 狀態：todo
- 依賴：P0-11
- 估時：2 天
- 參考：docs/03 §1–2、docs/01 §5
- 產出：`core/project.py`、`core/artifacts.py`、`core/settings.py`
- 驗收：
  - [ ] 新建專案預設存於本機 `%USERPROFILE%\Videos\ShortsStudio\<日期-片名>\`；整包搬移資料夾後重新開啟正常；嚴格阻擋 `..` 路徑穿越
  - [ ] 媒體根目錄對應（含 UNC `\\10.3.19.234\...`）；檔案指紋採 `size + head64k_sha1 + tail64k_sha1`（不綁死 `mtime`），母帶從 `YT影片-排播` 移至 `YT影片-已上架` 時可自動於根目錄重定位
  - [ ] 同集若同時存在 `-LOGO` 與無台標母帶，回傳優先選用無台標母帶提示；長片與劇本只讀不複製；`.lock` 保證第二個實例唯讀

### P1-02 Command Bus 與事件紀錄
- 狀態：todo
- 依賴：P1-01
- 估時：3 天
- 參考：docs/03 §10、ADR-0004、ADR-0009
- 產出：`core/commands/`、`core/events.py`
- 驗收：
  - [ ] 支援時間軸細粒度 op（含段落 `trim`/`slip` 自動同步內部 `shots[]`、紅筆 `propose`/`accept`/`reject`、`pick_candidate`）；口白支援整段快照 `save_narration` 與不升版字幕微調 `update_caption_text`
  - [ ] `base_version` 落後回傳 `version_conflict`；呼叫者為 `model` 時修改 `locked` 內容被拒
  - [ ] 每次修改附加寫入 `events.jsonl`（候選選擇附選中與未選之英文穩定標籤快照；口白於定稿時自動比對 AI 初稿抽取乾淨修改前後範例對）
  - [ ] `batch` 與 `undo` 屬性測試：隨機 op 復原到底等於初始狀態

### P1-03 ToolRegistry、系列模板與 `based_on` 過期協調
- 狀態：todo
- 依賴：P1-02
- 估時：2 天
- 參考：ADR-0009、docs/02、docs/03 §8、docs/04 §1
- 產出：`core/tool_registry.py`、`core/staleness.py`、`workflows/ai-story-short-v1.yaml`、`series/ebc-ai-story.yaml`
- 驗收：
  - [ ] `ToolRegistry` 統一執行 Pydantic 參數驗證、`visibility` 權限控管、`locked` 攔截與非技術白話錯誤轉換
  - [ ] 全部工具固定註冊不隱藏；前置產出物未就緒時回傳白話 `precondition_not_met`
  - [ ] 產出物 `based_on` 過期偵測正確區分：「僅改 `caption_text` 字幕錯字 → 不過期」與「改口白 `text` 升版 → 標記配音與時間軸待同步，重排時保留 `locked` 段落」

### P1-04 本機雙接頭伺服器（HTTP/SSE/Range ＋ MCP）、背景佇列與官方 CLI 託管
- 狀態：todo
- 依賴：P1-03、P0-02、P0-03
- 估時：3 天
- 參考：docs/01 §1–3、docs/04、docs/06 §4–5
- 產出：`httpserver/`（`/api/*`、SSE 狀態推播、`/media/*` HTTP `206` Range 串流，僅綁 `127.0.0.1`＋隨機 token）、`mcp/server.py`（薄轉接 `ToolRegistry`）、`runtime/cli_runner.py`（託管官方 `claude`／`codex`／`gemini` CLI OAuth 狀態檢查、按需喚醒夾帶即時選取上下文、閒置釋放）、`core/jobs.py`、`hw/`、`doctor`（且入口強制 UTF-8 stdout/stderr）
- 驗收：
  - [ ] UI 經 HTTP `/api/tools/*` 與外部／CLI 經 MCP 呼叫同一顆工具行為一致，且 SSE 即時收到狀態更新
  - [ ] `runtime/cli_runner.py` 喚醒官方 CLI 時自動注入目前步驟與選取上下文（免多耗一輪 `sync`），完成後釋放子行程
  - [ ] `doctor` 完整檢查 ffmpeg、編碼器、ONNX 模型、共用資料夾唯讀可達性、剪映版本與草稿目錄、官方 AI CLI 登入狀態

### P1-05 獨立桌面外殼骨架、HttpHostBridge 與海報設計系統
- 狀態：todo
- 依賴：P1-04
- 估時：3 天
- 參考：docs/01 §2、docs/08 全文、P0-02 報告
- 產出：`desktop/`（Tauri v2 視窗管理引擎 sidecar 與關閉清理；開發期亦支援 `pnpm dev` 瀏覽器直連）、`ui/src/bridge/http.ts`、首頁海報牆＋右上副導 CLI OAuth 連線角標、頂部演職員表四步驟自由切換列（`口白 / 配音 / 剪接 / 交付`）、海報設計系統（暖白紙 `#F4EEE3`、朱紅 `#C8281E`、內嵌 `Noto Serif TC`／`Noto Sans TC`、副導紅筆筆記元件、「副導處理中…」防連點等待態）
- 驗收：
  - [ ] UI 程式碼僅依賴 `HostBridge`（lint 規則驗證）；視窗在 `1280×820` 與縮窄 `<1024px` 下皆排版正常（經使用者視覺確認符合 `docs/08` 無卡片網格、無聊天氣泡牆）
  - [ ] 關閉桌面視窗時引擎 sidecar 正常結束無孤兒行程；每次操作立即存回伺服器，重開不遺失

---

## 切片 1：① 口白 → ② 配音端到端

### P1-06 劇本 docx 解析與長片台詞快速索引（既有 SRT 短路）
- 狀態：todo
- 依賴：P1-01、P0-09
- 估時：2 天
- 參考：docs/03 §3–4
- 產出：`media/script_docx.py`（docx → `script.v1`，含於 `01 腳本` 跨子目錄自動依片名搜尋候選劇本）、`media/lines.py`（優先秒讀既有 AutoSub `.srt`/`.ass` 並對齊劇本 `item_id`）
- 驗收：
  - [ ] 解析 ≥ 3 份歷史劇本 docx（外送、天空無僥倖、亡靈書），幕／場景／畫面／台詞／OS 分類正確率 ≥ 90%
  - [ ] 選取《亡靈書審判》長片時自動配對 `01 腳本` 中的劇本與排播區既有 SRT，建案後 **≤ 3 秒即可進入 ① 口白畫面開工**（不阻塞等待代理檔轉檔）

### P1-07 口白階段工具、Skill 與 ① 口白畫面
- 狀態：todo
- 依賴：P1-05、P1-06
- 估時：3.5 天
- 參考：docs/03 §5、docs/04 §3、docs/08 §3
- 產出：`stages/narrate/`、Skill `story-narration`（含歷史口白範例）與 `shorts-studio-operator`、`ui/src/views/narration/`（左劇本收合檢視、右劇本式口白編輯［中文輸入法 `compositionend` 防抖存檔］、副導紅筆提案劃線＋「採用／不要」、快捷動詞「擬初稿／換個開頭／再短一點／三種切入角」、一鍵**「複製配音稿（自然標點段落）」**與匯出逐行 txt）
- 驗收：
  - [ ] 對外送鬼訂單或亡靈書劇本擬出口白紅筆提案：一行 4–9 字、估計長度在目標內、停在懸念不揭露結局
  - [ ] 手動改字流暢無輸入法跳字；點「採用／不要」正確處理紅筆提案；一鍵複製之 TTS 配音稿標點自然

### P1-08 配音對齊階段（支援單檔與多檔拼接）與 ② 配音畫面
- 狀態：todo
- 依賴：P1-07、P0-09
- 估時：2.5 天
- 參考：docs/03 §6、docs/06 §4、docs/08 §3
- 產出：`stages/voice/`、`media/align.py`（呼叫 `vendor/autosub` 與 `sherpa-onnx` 強制對齊，支援單檔 MP3/WAV 或多個分句 MP3 自動拼接，**跑完立即卸載 ONNX Session 釋放記憶體**）、`ui/src/views/voice/`（大拖放區、點句試聽、念錯／漏句朱紅波浪底線、行內微調字幕錯字）
- 驗收：
  - [ ] 單檔匯入（外送鬼訂單）與多檔分句匯入（天空無僥倖或合成素材）皆對齊成功，起訖誤差中位數 ≤ 100 ms
  - [ ] 對齊期間引擎峰值 RSS ≤ 700 MB，對齊結束卸載模型後回落 ≤ 150 MB

---

## 切片 2：背景媒體索引 ＋ ③ 段落排片剪接 → ④ 剪映草稿交付

### P1-09 單次讀取母帶代理檔、切鏡、縮圖與底部差異 OCR 退路
- 狀態：todo
- 依賴：P1-04、P1-06、P0-09
- 估時：2.5 天
- 參考：docs/01 §3 & §5、docs/06 §4
- 產出：`media/{proxy,scenes,sheets,ocr}.py`、`stages/ingest/`
- 驗收：
  - [ ] 網路磁碟母帶**單次順序讀取**同時產出本機 `proxy/`（540p、GOP 0.5s、`BELOW_NORMAL_PRIORITY_CLASS`、`-threads 2`）與鏡頭切點；後續縮圖拼貼與燒入字幕框 `{y, h}` 偵測一律讀本機代理檔
  - [ ] 有既有 SRT 時 10 分鐘長片在 4 執行緒限制下 **≤ 3 分鐘**完成代理檔＋切鏡＋劇本鏡頭對照；無 SRT 時底部差異觸發 RapidOCR 退路總計 **≤ 5 分鐘**且跑完立即卸載 OCR 模型
  - [ ] 可中斷續跑，不阻塞前景口白與配音操作

### P1-10 劇本引導式候選延遲看圖標註與自動裁切建議
- 狀態：todo
- 依賴：P1-09、P0-08
- 估時：2.5 天
- 參考：docs/04 §3、docs/05 §2、P0-08 報告
- 產出：`taxonomies/ai-story.yaml`（英文穩定 ID＋繁中顯示名）、`media/annotate/`（優先由劇本 `[畫面：…]`＋台詞對照建立全片基礎索引，僅對入圍候選鏡頭批次呼叫 `get_untagged_shots`／`write_shot_annotations` 看圖精標，無 AI 時以本機顯著性／中心框保底）、`media/reframe.py`
- 驗收：
  - [ ] 不需跑完全片 200 顆 VLM 看圖即可搜尋並排出初版時間軸；對入圍候選批次看圖標註後自動更新主體框與 `fill`／`fit_blur` 建議
  - [ ] 雙人分開或寬景鏡頭依 `P0-08` 規則自動建議 `fit_blur`

### P1-11 確定性段落自動排片（`build_timeline`）與剪接調整工具
- 狀態：todo
- 依賴：P1-08、P1-10
- 估時：3 天
- 參考：docs/02 §1–2、docs/03 §7、docs/04 §3
- 產出：`stages/arrange/`（含配音對齊完成後 <1 秒自動執行的確定性 `build_timeline()`、`set_pacing`、全部時間軸與單鏡 `shots[]` 調整工具、副導紅筆換鏡提案工具）、Skill `shot-picking` 與 `shot-annotation`
- 驗收：
  - [ ] `build_timeline()` 依口白句界選出長片連續段落（涵蓋 2–5 句、保留原切點節奏），自動填入每段內部 `shots[]` 的裁切與版面、5 組 `candidates[]`、燒入字幕遮罩、以及裁切至片尾（含 `hold_ms`＋淡出）的配樂軌
  - [ ] `set_pacing(fast|standard|relaxed)` 可整條重算未鎖定段落並保留 `locked: true` 段落；找不到合適畫面時自動建立缺鏡需求單

### P1-12 ③ 剪接海報工作台畫面（雙緩衝預覽與單鏡裁切）
- 狀態：todo
- 依賴：P1-05、P1-11、P0-02
- 估時：4.5 天
- 參考：docs/08 §1–3、`design/mockups/arrange-v0.html`
- 產出：`ui/src/views/arrange/`：左口白對照（點句跳轉、行內**「僅改字幕文字」vs「改稿重配音」**）、中 9:16 海報預覽（**雙 `<video>` 緩衝＋Web Audio 口白配樂混音主時鐘**、**低解析 `<canvas>` 模擬字幕模糊帶與 `fit_blur` 背景**、台標與新字幕疊加、下方**「節奏：快 ／ 標準 ／ 緩」**切換）、右備選段落（即點即換、段落內單鏡 `fill`/`fit_blur` 與水平裁切拖曳、紅筆換鏡「採用／不要」）、底部深墨膠卷時間軸與「對這一顆說點什麼…」輸入線
- 驗收：
  - [ ] 在 Chrome DevTools `4x CPU slowdown` 模擬舊電腦下連續播放跨段落切換無黑屏、無明顯掉幀（零 `backdrop-filter`）
  - [ ] 純手動點備選、拖裁切、切版面、改字幕錯字、鎖定段落皆毫秒級反應並記錄 `events.jsonl`

### P1-13 剪映草稿輸出與 ④ 交付畫面
- 狀態：todo
- 依賴：P1-11、P1-12、P0-07a、P0-07b
- 估時：4 天
- 參考：ADR-0008、docs/03 §9、P0-07 報告
- 產出：`stages/deliver/capcut/`（骨架範本產生器：`draft_content.json` + `draft_meta_info.json`、微秒影格整數對齊、**將段落 `shots[]` 自動展開為剪映主軌無縫相接 `segment`**、字幕模糊遮罩、`fit_blur` 背景、口白與裁切配樂軌、系列樣式字幕軌、**獨立最上層台標軌**）、`ui/src/views/deliver/`（海報成品預覽、「放進剪映」主按鈕、輸出路徑提示）
- 驗收：
  - [ ] 輸出的草稿在同事電腦的剪映直接出現在首頁並開啟正常，畫面裁切、`fit_blur`、遮罩、字幕、台標與桌面預覽一致
  - [ ] 重複輸出自動編號（`-v1`、`-v2`）絕不覆蓋舊版或同事既有草稿；關掉獨立台標軌即可直出無台標版

---

## 切片 3：外部補鏡、備案出片、桌面安裝包與同事實機試用

### P1-14 外部素材入口與缺鏡需求單
- 狀態：todo
- 依賴：P1-09、P1-11
- 估時：2 天
- 參考：ADR-0006、docs/03 §11
- 產出：`media/importers/`（選檔拖入、`inbox/` 資料夾監看）、缺鏡需求單（依前後鏡頭 `anime`／`photoreal` 畫風建議 Flow 英文影片提示詞＋Gemini 中文圖片提示詞）
- 驗收：
  - [ ] 匯入 9:16 補拍影片（含 `720×1280`）與 9:16 靜態圖（自動套用慢推 `keyframes` 與 `sub_blur: "off"`）可對應回需求單並置入 `V1`/`V2`
  - [ ] `ai_generated` 素材在膠卷時間軸上有清楚標記

### P1-15 SRT 匯出、輕量 mp4 備案輸出與基礎品管
- 狀態：todo
- 依賴：P1-11
- 估時：2 天
- 參考：docs/06 §4
- 產出：`export_srt`、`media/render.py`（ffmpeg 備案輸出 9:16 mp4，自動選編碼器與 `libx264` 退路）、`media/qc.py`（檢查總長偏離、缺鏡未補、音檔遺失、主體嚴重裁切）
- 驗收：
  - [ ] SRT 時間與字幕文字（含 `caption_text` 覆寫）與剪映草稿完全一致
  - [ ] 當剪映未安裝或版本不相容時，可順利輸出備案 9:16 mp4＋SRT

### P1-16 桌面版安裝檔 v0
- 狀態：todo
- 依賴：P1-05、P1-12、P1-13、P1-15
- 估時：3 天
- 參考：docs/06 全文、ADR-0002、ADR-0009
- 產出：`installer/`（使用者層級免管理員權限安裝包：打包桌面主程式、`PyInstaller --onedir` 引擎、`vendor/ffmpeg`、ONNX 模型、內嵌字型、Skills、剪映範本、官方 AI CLI 一鍵引導與選配 Antigravity 外掛註冊）
- 驗收：
  - [ ] 在乾淨無開發環境的 Windows 電腦（或 Windows Sandbox／同事舊電腦）安裝後啟動桌面 App，`doctor` 全綠
  - [ ] 解除安裝保留使用者設定與專案；覆蓋升級不影響既有專案

### P1-17 端到端測試與同事實機試用
- 狀態：todo
- 依賴：P1-13、P1-14、P1-16
- 估時：3 天
- 參考：docs/00 成功指標、docs/06 §4、docs/08 §5
- 產出：`engine/tests/test_e2e.py`（合成素材全流程自動測試）、`docs/trials/P1-trial.md`
- 驗收：
  - [ ] 自動 E2E：建案 → 劇本/台詞索引 → 口白（含紅筆採用） → 配音對齊 → 確定性排片 → 調整 op → 產出剪映草稿結構驗證＋SRT＋備案 mp4
  - [ ] 低規資源門檻驗收：全流程引擎峰值記憶體 ≤ 700 MB、待機 ≤ 150 MB
  - [ ] 同事在**自己的公司電腦**上用桌面 App 獨立完成 3 支真實 Short（首支為《天秤之下》或新排播集數）；記錄人工耗時（目標 ≤ 30 分）、AI 口白保留率、選鏡前 5 命中率、剪映草稿 100% 直接開啟、以及同事回饋

## 新增任務

（開發中發現的工作加在這裡）
