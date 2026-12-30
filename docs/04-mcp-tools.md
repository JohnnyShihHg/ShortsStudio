# 04 MCP 工具與 UI 介面

## 1. 通則

- 會修改資料的工具都帶 `base_version`；版本落後 → `version_conflict` ＋ 差異。
- 修改鎖定內容 → `locked`；不在目前階段開放 → `stage_not_active`。
- 修改類工具回傳固定格式：

```json
{ "version": 43, "total_ms": 37200, "diff": ["v05: picture replaced (sh_088 → sh_131)"],
  "violations": [{ "rule": "crop_cuts_subject", "clip": "v07", "detail": "主體框 30% 在畫面外" }],
  "user_edits_since_your_last_call": ["v02 crop moved by user", "n07 text edited by user"] }
```

- 回傳兩份：`content`（給 AI 的精簡文字，**用非技術語言**）與 `structuredContent`（給 UI）。超過 1 MiB 的資料由 UI 專用工具分批抓。

## 2. 共通工具（任何階段可用）

| 工具 | 說明 |
|---|---|
| `list_projects()` / `open_project(path)` / `create_project(master, script_docx?, workflow?)` | 專案（支援直接選共用資料夾中的長片與劇本） |
| `get_project()` | 摘要、各階段狀態、目前階段 |
| **`sync(since_version?)`** | 每輪第一步：狀態摘要、使用者修改紀錄、目前選取與播放位置 |
| `job_status(job_id?)` | 背景工作進度 |
| `open_studio(view?, focus?, play_range?)` | 開啟／更新側欄 UI，帶使用者看某處 |
| `advance_stage()` / `reopen_stage(stage_id)` | 提交、重開階段 |
| `search_shots(query, filters?, k=8)` | 依描述／劇本段落／標籤搜尋鏡頭；程式排序（語意＋偏好＋品質） |
| `inspect_frames(shot_id \| range, n=4)` | 回傳圖片讓 AI 看畫面 |
| `get_preferences(scope?)` / `remember_preference(rule, scope)` / `review_learned()` | 偏好 |
| `import_assets(paths[], origin?, provenance?, request_id?)`、`create_asset_request(beat_id, need, duration_ms)`、`list_asset_requests()` | 外部素材 |

## 3. 各階段工具

### ingest（system，背景）
`ingest_status()`。
**看圖標註（外掛模式由宿主 AI 執行，不需另外 API Key）**：`get_untagged_shots(batch=12)` 回傳縮圖拼貼 → AI 看圖 → `write_shot_annotations(items[])`（描述、標籤、主體框）。有 API Key 或獨立模式時改由引擎呼叫看圖模型（可設定）。

### narrate（human_with_ai）
`get_script(range?)`（劇本結構）、`get_story_lines(range?)`（長片原台詞＋鏡頭縮圖 ID）、`propose_narration(beats[], base_version)`、`update_narration(ops, base_version)`、`estimate_narration_duration()`（依字數與語速估算，可用歷史配音校正語速）、`export_narration_txt()`（一行一句，給 TTS／AutoSub）

### voice（human → system）
`import_voiceover(path)`、`align_voiceover()`（強制對齊，回報念錯／漏句）、`get_alignment()`

### storyboard（ai）
`build_timeline()`：程式依口白與對齊結果，為每個 beat 挑選長片的**連續段落**（不是一句一個鏡頭；一段約 3–12 秒、涵蓋 2–5 句，保留長片本身的剪接節奏），段落交界吸附句子起點；支援「依序取一整段劇情」與「跳著取」兩種策略；套用每顆內部鏡頭的裁切、版面、字幕遮罩、配樂底。AI 再用 arrange 工具依 `picture_hint` 與看圖結果微調。 節奏依 `pacing`（預設 standard：可見鏡頭平均約 2.2 秒、上限 3.5 秒，比同事現行稍快）；`set_pacing(fast|standard|relaxed)` 可整條重排（保留鎖定段落）。

### arrange（human_with_ai）
`get_timeline()`、`replace_src(clip_id, src)`、`move_clip`、`trim_clip`、`slip_clip`、`split_clip(clip_id, at_line)`、`set_layout(clip_id, fill|fit_blur|fit_black)`、`set_crop(clip_id, crop)`、`set_fx(clip_id, fx)`、`set_music(src|none)`、`show_candidates(clip_id, refs[])`、`unlink`／`link`（原片聲音模式）、`undo(txn?)`

### deliver（system）
`export_capcut_draft()`（寫入剪映草稿目錄，回報路徑）、`export_srt()`、`render(kind="preview"|"final")`（mp4 備案）、`get_qc_report()`、`run_post_step(name)`

## 4. UI 專用工具（AI 看不到，`visibility: ["app"]`）

`app_get_view_data(view)`、`app_apply_ops(ops, base_version)`、`app_set_selection(ids)`、`app_pick_candidate(clip_id, ref)`、`app_media_url(asset_id, kind)`、`app_advance_stage()`、`app_press_button(stage, button_id)`、`app_import_file(kind)`。

## 5. 按鈕優先與上下文交接

| UI 動作 | HostBridge | AI 看到 |
|---|---|---|
| 按「AI 擬口白」「換個開頭」等按鈕 | `sendMessage(manifest 裡的 prompt)` | 一則使用者訊息 |
| 點選某句口白或某顆鏡頭 | `attachContext` | 提示標籤「已選取 n07／v03」 |
| 手改口白、拖拉、裁切 | `app_apply_ops` ＋ `attachContext` 摘要 | 提示標籤＋下次 `sync` 的修改紀錄 |
| 鏡頭上的「換畫面」按鈕 | `sendMessage("v03 換一顆更有壓迫感的畫面")` | 使用者訊息 |
| AI 呼叫 `open_studio(focus)` | `onToolResult` | 畫面跳轉並播放 |

純手動操作（改字、拖拉、裁切、匯入配音、輸出草稿）**不需要 AI**。

## 6. Skills（隨外掛發布，`plugin/skills/`）

| Skill | 內容 |
|---|---|
| `shorts-studio-operator` | 操作規則：每輪先 `sync`、用編號溝通、不碰鎖定、秒數交給工具、大改用整包、出錯重新同步、**回覆用非技術語言** |
| `story-narration` | Short 口白寫法：第一人稱或旁白視角、開頭拋問題、一行 4–9 字、約 25 句、鋪陳 → 升高 → 停在懸念、**不揭露結局與關鍵反轉**；以歷史口白（外送、特平案、天空無僥倖）為範例 |
| `shot-picking` | 依口白挑畫面：**以段落為單位**（長片連續範圍）、畫面要對得上這幾句話、避免重複、雙人鏡頭用 `fit_blur` 或平移、缺鏡就開需求單 |
| `shot-annotation` | 看圖標註：描述寫法、標籤定義、主體框標法 |
| `edit-qc`（P2） | 品管清單 |

學到的偏好不寫進 SKILL.md，透過 `get_preferences` 讀取（[05](05-preference-learning.md)）。
