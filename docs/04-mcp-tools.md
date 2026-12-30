# 04 核心工具註冊表（ToolRegistry）、MCP 與本機 API

> 依 [ADR-0009](adr/0009-standalone-cli-oauth-slim-workflow.md) 更新：所有工具統一註冊在 Python 核心 `ToolRegistry`，**固定全數公開（不隨階段動態隱藏，確保 LLM Prompt Cache 命中並支援跨步驟查劇本）**。同一份註冊表同時變出「本機 HTTP API（供桌面 UI 即時手動操作）」與「本機 MCP 伺服器（供背景託管之官方 `claude`／`codex`／`gemini` CLI 與 Antigravity 呼叫）」。

## 1. 通則

- 修改類工具皆帶 `base_version`；版本落後回傳 `version_conflict` 與最新差異。
- 修改 `locked: true` 內容（且呼叫者為 `model`）→ 回傳 `locked` 拒絕修改。
- 前置產出物尚未就緒時（例如尚未匯入配音就呼叫時間軸調整）→ 回傳白話提示（`precondition_not_met`），而非隱藏工具。
- AI 的大段修改（擬口白、換開頭、巡檢換鏡）優先寫入產出物的 **`proposal`（副導紅筆提案）** 欄位，透過本機 SSE 即時推播至桌面 UI，由同事點「採用／不要」決定（或明確下令直接套用時才直接改正式內容）。
- 修改類工具固定回傳精簡非技術語言摘要與結構化狀態：

```json
{
  "version": 43,
  "total_ms": 37200,
  "diff": ["v05: 已寫入副導紅筆換鏡建議 (sh_088 → sh_131)"],
  "violations": [{ "rule": "crop_cuts_subject", "clip": "v07", "detail": "主體框約 30% 在畫面外" }],
  "user_edits_since_last_call": ["使用者手動微調了 v02 裁切位置", "使用者修正了 n07 字幕錯字"]
}
```

## 2. 專案與共通工具

| 工具 | 說明 |
|---|---|
| `list_projects()` / `open_project(path)` / `create_project(master, script_docx?, title?)` | 專案建立與開啟（支援共用資料夾長片、自動於 `01 腳本` 搜尋同集劇本、預設存本機 `Videos\ShortsStudio`） |
| `get_project()` / `sync(since_version?)` | 專案狀態摘要、目前步驟分頁、選取片段、播放頭位置與近期手動修改紀錄 |
| `job_status(job_id?)` | 背景索引／對齊／出片進度查詢與取消 |
| `focus_studio(step?, focus_id?, play_range?)` | 引導桌面 UI（或外掛畫面）跳至指定步驟與片段並預覽 |
| `search_shots(query, filters?, k=8)` | 依劇本對照、描述、分類法標籤搜尋鏡頭；程式確定性加權排序（語意＋偏好＋品質） |
| `inspect_frames(shot_id \| range, n=4)` | 回傳本機代理檔擷取之縮圖供 AI 看畫面 |
| `get_preferences(scope?)` / `remember_preference(rule, scope)` / `review_learned()` | 讀取與管理結構化偏好與口白修改範例 |
| `import_assets(paths[], origin?, provenance?, request_id?)` / `create_asset_request(...)` / `list_asset_requests()` | 外部補拍素材（Flow 影片／Gemini 靜態圖）匯入與缺鏡需求單 |

## 3. 各功能域工具（固定全註冊）

### 索引與候選延遲標註（ingest & annotate）
- `ingest_status()`：查詢代理檔、切鏡、台詞（既有 SRT 或底部差異 OCR）進度。
- **劇本引導式候選延遲標註（Candidate-Only VLM）**：不強求開工先把全片 200 顆鏡頭看過一遍；透過 `get_untagged_shots(shot_ids? | batch=12)` 針對入圍候選鏡頭回傳縮圖拼貼 → AI 看圖 → `write_shot_annotations(items[])` 寫回描述、英文分類標籤與主體框。

### ① 口白（narrate）
- `get_script(range?)`、`get_story_lines(range?)`
- `propose_narration(beats[], reason?, base_version)`（寫入紅筆提案或初稿）
- `save_narration(beats[], base_version)`、`resolve_narration_proposal(target_id, accept)`
- `estimate_narration_duration()`（依字數與歷史配音語速確定性估算）
- `export_narration_text(mode="subtitle_lines" | "tts_paragraphs")`（一行一句字幕稿 ／ 同 beat 串接自然標點之 TTS 配音稿）

### ② 配音與對齊（voice）
- `import_voiceover(paths[], gap_ms=180)`（支援單一整段音檔，或多個分句 TTS MP3 自動依序拼接）
- `align_voiceover()`（`sherpa-onnx` 強制對齊，完成後**自動觸發確定性 `build_timeline()`** 產出初版時間軸）
- `get_alignment()`、`update_caption_text(line_id, caption_text)`（不重配音僅修字幕文字）

### ③ 自動初排與剪接調整（arrange）
- `build_timeline(strategy="auto" | "sequential" | "selective", pacing?)`：**純 Python 確定性程式**，依口白句界、劇本段落對照與 `pacing` 挑選長片連續段落（涵蓋 2–5 句口白），套用內部每顆鏡頭 `shots[]` 預設版面（單人 `fill`、雙人／寬景 `fit_blur`）、裁切建議、燒入字幕遮罩與配樂底（含結尾 `hold_ms` 裁切與淡出）。
- `get_timeline()`、`set_pacing(fast | standard | relaxed)`（保留 `locked` 段落重算）
- `propose_clip_replacement(clip_id, src, reason, base_version)`（副導紅筆換鏡建議）
- `replace_src`、`pick_candidate`、`split_clip(clip_id, at_line_id)`、`trim_clip`、`slip_clip`
- `set_layout(clip_id, layout, shot_id?)`、`set_crop(clip_id, crop, shot_id?)`、`set_fx`、`set_music`、`set_lock`、`undo(txn?)`

### ④ 交付與品管（deliver）
- `export_capcut_draft()`（產生新剪映草稿資料夾，自動展開 `shots[]` 為無縫相接 `segment`、寫入微秒對齊時間、模糊遮罩、字幕與獨立台標軌）
- `export_srt()`、`render_video(kind="preview" | "final")`（mp4 備案）、`get_qc_report()`

## 4. 桌面 UI 與背景官方 CLI 的互動流程

| 使用者動作 | 執行路徑 | 畫面回饋 |
|---|---|---|
| 手動改口白、改字幕錯字、點選候選鏡、拖拉裁切、切換節奏、匯入配音、放進剪映 | `HttpHostBridge.callTool()` → 本機 HTTP `/api/tools/<name>` → `ToolRegistry` | **毫秒級立即反應並存檔**，完全不需經過 AI |
| 點擊快捷動詞（「擬初稿」「換個開頭」「讓它再找找」）或在底部輸入線送出要求 | `HttpHostBridge.sendPrompt()` → 引擎 `runtime/` 喚醒背景官方 `claude`／`codex`／`gemini` CLI（自動夾帶目前步驟、選取片段與近期手動修改，免先呼叫 `sync`）→ CLI 經本機 MCP 呼叫 `propose_*` | 送出瞬間目標區塊顯示**「副導正在看劇本／挑畫面…」**（鎖定防重複連點），SSE 收到工具結果後即時浮現**朱紅副導紅筆筆記** |

## 5. Skills（`plugin/skills/`，官方 CLI 與 Antigravity 共用）

| Skill | 內容 |
|---|---|
| `shorts-studio-operator` | 操作規則：用編號溝通、絕不碰 `locked` 段落、秒數交給確定性工具、修改優先發紅筆提案（`propose_*`）、**所有說明與理由一律用非技術白話文** |
| `story-narration` | Short 口白心法：第一人稱或懸疑旁白、冷開場拋問題、一行 4–9 字、約 22–28 句、鋪陳 → 升高 → 停在懸念、**絕不揭露結局與關鍵反轉**（附歷史口白範例） |
| `shot-picking` | 段落選鏡心法：**以長片連續段落為單位**（保留長片原切點節奏）、畫面對齊該段口白語意、避免重複、雙人或寬景設 `fit_blur`、長片無對應畫面則開缺鏡需求單 |
| `shot-annotation` | 候選鏡頭看圖標註：一句話描述、英文穩定分類標籤、主體比例框 `[x, y, w, h]` |
| `edit-qc`（P2） | 品管檢查清單 |
