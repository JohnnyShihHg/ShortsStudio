# 04 MCP 工具與 UI 介面

## 1. 通則

- 伺服器名稱：`shorts-studio`（外掛內實際命名空間由 Antigravity 決定）。
- 會修改資料的工具都帶 `base_version`；版本落後 → 回傳錯誤 `version_conflict` 與差異內容。
- 修改鎖定片段 → 錯誤 `locked`；不在目前階段開放的工具 → 錯誤 `stage_not_active`。
- 修改類工具回傳固定格式：

```json
{ "version": 43, "total_ms": 44620, "diff": ["a05: moved 6→3"],
  "violations": [{ "rule": "max_static_ms", "clip": "v07", "detail": "4.6s > 4.0s" }],
  "user_edits_since_your_last_call": ["v02 locked by user", "a04 trimmed -400ms"] }
```

- 回傳兩份內容：`content`（給 AI 讀的精簡文字）與 `structuredContent`（給 UI 畫面）。超過 1 MiB 的資料改由 UI 專用工具分批抓。

## 2. 共通工具（任何階段都可用）

| 工具 | 說明 |
|---|---|
| `list_projects()` / `open_project(path)` / `create_project(media[], script, workflow)` | 專案 |
| `get_project()` | 專案摘要、各階段狀態、目前作用中階段 |
| **`sync(since_version?)`** | 每輪第一步：狀態摘要、使用者修改紀錄、目前選取與播放位置 |
| `job_status(job_id?)` | 背景工作進度（索引、出片） |
| `open_studio(view?, focus?)` | 開啟／更新 MCP App（側欄）；AI 可藉此帶使用者看某處 |
| `advance_stage()` / `reopen_stage(stage_id)` | 提交階段、重開階段 |
| `get_preferences(slot?)` / `remember_preference(rule, scope)` / `review_learned()` | 偏好（P2 完整，P1 先提供 remember 與 get） |

## 3. 各階段工具（由 manifest 宣告）

### outline（human）
`get_script()`、`get_outline()`、`suggest_outline()`（AI 輔助草擬，人確認）、`update_outline(ops, base_version)`

### storyboard（ai）
`get_outline()`、`search_shots(query, slot?, filters?, k)`、`get_transcript(start_ms, end_ms)`、`inspect_frames(shot_id | range, n)`、`write_storyboard(cards[], base_version)`、`allocate_durations(target_ms)`（程式分配秒數並吸附字邊界）

### select_arrange（human_with_ai）
`get_timeline()`、`search_shots(...)`、`inspect_frames(...)`、`show_candidates(card_id, refs[])`、`replace_ref`、`move_clip`、`trim_clip`、`insert_clip`、`remove_clip`、`fit_duration(target_ms, keep_locked=true)`、`undo(txn?)`

### render（system）
`render(kind="preview" | "final")`、`get_qc_report()`、`export(kind="mp4" | "fcpxml" | "srt")`

### 外部素材（共通，ADR-0006）
`import_assets(paths[], origin?, provenance?, request_id?)`、`list_assets(origin?)`、`create_asset_request(card_id, need, duration_ms)`（產生建議提示詞）、`list_asset_requests(status?)`、`link_asset_to_request(asset_id, request_id)`

## 4. UI 專用工具（AI 看不到，`visibility: ["app"]`）

`app_get_view_data(view)`、`app_apply_ops(ops, base_version)`、`app_set_selection(ids)`、`app_pick_candidate(card_id, ref)`、`app_media_url(asset_id, kind)`、`app_advance_stage()`。

## 5. UI 與 AI 的上下文交接

| UI 事件 | HostBridge 動作 | AI 看到 |
|---|---|---|
| 點選某鏡頭 | `attachContext` | 提示標籤「已選取 v03（第 3 鏡）」 |
| 拖拉、裁切、鎖定 | `callTool(app_apply_ops)` ＋ `attachContext` 摘要 | 提示標籤＋下次 `sync` 的修改紀錄 |
| 按「換一顆」 | `sendMessage("第 3 鏡換成看鏡頭的畫面")` | 一則使用者訊息 |
| AI 呼叫 `open_studio(focus)` | `onToolResult` | 畫面跳轉、播放指定範圍 |

## 6. Skills（隨外掛發布，放 `plugin/skills/`）

| Skill | 內容 |
|---|---|
| `shorts-studio-operator` | 操作規則：每輪先 `sync`、用編號對話、不碰鎖定、秒數交給工具、大改用整包、出錯就重新同步 |
| `storyboard-breakdown` | 如何從主軸拆分鏡：句子挑選原則、聲音與畫面分離、候選理由寫法 |
| `short-structure-45s` | 45 秒結構與節奏規範（可換成 20s / 60s 版） |
| `edit-qc`（P2） | 品管清單與違規處理 |

學到的偏好**不寫進 SKILL.md**，透過 `get_preferences` 讀取（見 [05](05-preference-learning.md)）。
