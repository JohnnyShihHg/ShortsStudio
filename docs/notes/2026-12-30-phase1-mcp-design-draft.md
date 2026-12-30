# 45 秒短片剪輯工具：Phase 1（MCP 模式）設計

## 1. Phase 1 的定位

**不自己做 AI 聊天窗**，聊天直接借用現有的 AI 客戶端（Antigravity / Claude Code / Gemini CLI），用的是使用者自己的訂閱，所以這一階段完全不用處理 OAuth。
這個工具只負責三件事：

| 負責 | 不負責（留到 Phase 2/3） |
|---|---|
| 媒體引擎：建素材索引、時間軸狀態、輸出影片 | 內嵌聊天與 LLM 呼叫 |
| MCP 工具：AI 透過工具操作時間軸 | OAuth 與多家 AI 供應商串接 |
| 時間軸 UI：做成 **MCP App**，嵌在 Antigravity 側欄 | Tauri 獨立 App、多人協作 |
| 偏好學習：記錄操作、統計、讓使用者確認後升級成規則 | Skill 市集 |

> [!IMPORTANT]
> 關鍵選擇是把時間軸 UI 做成 **MCP App**（Antigravity 支援）。它直接解決了 MCP 本身「一問一答、伺服器無法主動通知」的問題：
> - 你在 UI 點選或拖拉：`updateModelContext` 會把變更變成**你下一則訊息上的提示標籤**，AI 一定看得到
> - UI 上的按鈕（例如「這鏡換掉」）：`sendMessage` 直接送一則訊息到對話
> - 拖拉的結果存檔：UI 呼叫僅供 UI 使用的工具，跟 AI 走**同一條修改流程**
> - AI 再呼叫一次 `open_timeline`：側欄畫面跟著更新，AI 可以「帶你看」
>
> 如果用的不是 Antigravity，例如 Claude Code，就退回「本機 http 網頁 ＋ 每輪先呼叫 `sync`」的做法，功能一樣，只是少了提示標籤。

## 2. 架構

```mermaid
flowchart LR
  subgraph Client["AI 客戶端（Antigravity）"]
    Chat["對話"]
    App["MCP App：時間軸 / 預覽 / 候選卡"]
  end
  subgraph Server["short45 MCP 伺服器（本機）"]
    Tools["給 AI 用的工具"]
    AppTools["只給 UI 用的工具"]
    Bus["修改流程（Command Bus）：版本檢查 / 鎖定 / 品管檢查 / 復原"]
    Learn["偏好引擎"]
    Media["本機影音伺服器：代理檔 http + Range"]
  end
  subgraph Disk["專案資料夾"]
    PJ["project.json"]
    IDX["shots.sqlite 素材索引"]
    EV["events.jsonl 操作紀錄"]
    PREF["preferences.json"]
  end
  Chat -- tools/call --> Tools
  App -- callServerTool --> AppTools
  App -- "updateModelContext / sendMessage" --> Chat
  Tools --> Bus
  AppTools --> Bus
  Bus --> PJ
  Bus --> EV
  EV --> Learn --> PREF
  Tools --> IDX
  App -- "video src" --> Media
  Worker["素材索引程式：ffmpeg / faster-whisper / PySceneDetect / 看圖模型"] --> IDX
```

## 3. 專案資料夾

```
<project>/
├── project.json          # 時間軸與分鏡表（唯一真相）
├── script.txt            # 腳本
├── proxy/                # 540p 代理檔，GOP 0.5 秒
├── index/
│   ├── transcript.json   # 逐字稿，每個字都有時間點
│   ├── shots.sqlite      # 素材索引（含分類標籤），可搜尋
│   └── sheets/           # 每顆鏡頭的縮圖拼貼
├── events.jsonl          # 所有操作（AI 與人），用來復原和學習
└── exports/
```

`project.json`（簡化）：

```json
{
  "version": 37,
  "program": "關鍵時刻",
  "target_ms": 45000,
  "format": { "aspect": "9:16", "fps": 29.97 },
  "storyboard": [
    { "slot": "hook", "script_lines": [1], "intent": "反直覺金句", "target_ms": 3000 }
  ],
  "timeline": [
    { "clip_id": "c01", "slot": "hook", "shot_id": "sh_0412",
      "in_ms": 251300, "out_ms": 254100, "locked": false,
      "crop": { "mode": "face_track", "speaker": "來賓A" },
      "by": "ai", "reason": "情緒最高、看鏡頭、金句完整" }
  ],
  "ui": { "selected": ["c03"], "playhead_ms": 12400 }
}
```

## 4. 分鏡分類法：偏好學習的基礎

**沒有分類標籤就學不到偏好**。素材索引程式會替每顆鏡頭打上固定欄位的標籤（全部用固定選項，不寫自由文字，這樣才能統計）：

| 欄位 | 可選值（初版，可依節目擴充） | 來源 |
|---|---|---|
| `speaker` | 主持人 / 來賓A… / 旁白 / 無 | 分辨說話者 ＋ 人工對應一次 |
| `framing` 景別 | 特寫 / 中景 / 全景 / 雙人 / 多人 | 看圖模型 |
| `content` 類型 | 棚內談話 / 資料畫面 / 圖卡字卡 / 反應鏡頭 / 地圖圖表 | 看圖模型 |
| `gaze` 視線 | 看鏡頭 / 看來賓 / 低頭看稿 / 側臉 | 看圖模型 |
| `energy` 能量 | 高 / 中 / 低 | 聲音能量 ＋ 音高（程式算） |
| `utterance` 語句功能 | 金句 / 提問 / 數據 / 結論 / 轉折 / 鋪陳 | LLM 讀逐字稿 |
| `quality` 品質 | 眨眼 / 晃動 / 切到字 / 正常 | 程式 ＋ 看圖模型 |

短片裡的位置 `slot`：`hook / setup / evidence / turn / payoff / cta`。

## 5. MCP 介面

### 5.1 給 AI 用的工具（約 18 個）

所有會修改時間軸的工具都**必須帶 `base_version`**（這次修改是根據哪一版）。回傳內容固定包含：新版本號、總長、差異摘要、品管違規清單，以及上次之後人做了哪些修改。

| 類別 | 工具 | 說明 |
|---|---|---|
| 專案 | `create_project(master_paths, script_path, program)` | 建專案並在背景跑素材索引 |
| | `ingest_status(project)` | 索引進度 |
| 觀察 | **`sync(since_version)`** | 每輪第一個呼叫：回傳狀態摘要、使用者修改紀錄、目前選取與播放位置 |
| | `get_timeline()` | 完整時間軸（文字形式） |
| | `search_shots(query, slot?, filters?, k=8)` | **由程式排序**：語意符合度 × 偏好分數 × 品質 |
| | `get_transcript(start_ms, end_ms)` | 逐字稿片段 |
| | `inspect_frames(shot_id \| range, n=4)` | 回傳圖片，讓 AI 真的看畫面 |
| 編輯 | `apply_storyboard(clips[], base_version)` | 整條重排，算一筆可整包復原的修改 |
| | `replace_clip / move_clip / trim_clip / insert_clip / remove_clip` | 單一修改 |
| | `fit_duration(target_ms, keep_locked=true)` | **由程式湊秒數**，切點吸附到字的邊界與換氣點 |
| | `undo(txn_id?)` | 復原 |
| 引導 | `open_timeline(focus_clip?, play_range?)` | MCP App，開在側欄，再呼叫一次就更新畫面 |
| | `show_candidates(clip_id, shot_ids[])` | 在 UI 彈出候選卡讓你點選 |
| 學習 | `get_preferences(slot?)` | 合併各層範圍後的生效規則（給 AI 讀的文字版） |
| | `remember_preference(rule, scope, evidence)` | 記下你明確講出的偏好，會先請你確認 |
| | `review_learned()` | 列出「統計上浮現、還沒確認」的偏好 |
| 輸出 | `export(kind="mp4" \| "fcpxml" \| "srt")` | 用原始母帶出片，可沿用現有的直拷管線 |

### 5.2 只給 UI 用的工具（AI 看不到）

`app_get_timeline`、`app_apply_ops(ops, base_version)`、`app_set_lock`、`app_set_selection`、`app_pick_candidate`、`app_media_url`。

### 5.3 版本衝突與人機同步

```mermaid
sequenceDiagram
  participant U as 你
  participant A as MCP App
  participant S as 伺服器 / 修改流程
  participant M as AI
  U->>A: 把 c05 拖到 c04 前面，並鎖定 c01-c04
  A->>S: app_apply_ops(move, lock, base=37)
  S-->>A: v38（記錄 by=user）
  A->>A: updateModelContext("已移動 c05，鎖定 c01-c04")
  U->>M: 「後面重排，壓在 44.5 秒」＋ 提示標籤
  M->>S: sync(since=37) 拿到使用者修改紀錄
  M->>S: get_preferences(slot=evidence) / search_shots(...)
  M->>S: apply_storyboard(..., base=38)
  S-->>M: v39，總長 44.4 秒，0 個違規
  M->>S: open_timeline(play_range=後半段)
  S-->>A: 畫面更新並播放
```

規則都由程式強制執行，不靠 AI 自律：
- `locked` 的片段，任何來自 AI 的修改**一律拒絕**
- `base_version` 太舊 → 回傳 `409 + 差異內容`，要求 AI 重新 sync
- 人手動改過的片段**自動加一把軟鎖**：AI 可以改，但回傳時會標註「覆蓋了使用者的修改」

## 6. Skill 與偏好學習（重點）

### 6.1 分三層，**SKILL.md 本身不會自己改寫**

| 層 | 內容 | 誰寫 | 存放處 |
|---|---|---|---|
| ① 操作方法 | 每輪先 sync、不要碰鎖定的片段、秒數交給 `fit_duration`、對話時用 c01 這種編號 | 人寫，跟著版本控管 | `skills/short45-editor/SKILL.md` |
| ② 剪輯心法 | 45 秒結構、換鏡節奏、品管清單、字幕安全框 | 人寫，可依節目切換 | `skills/short45-editor/structure.md`、`qc.md` |
| ③ **學到的偏好** | 偏好的分鏡種類、各段長度、開場類型… | **由操作紀錄統計＋你確認** | `preferences.json`，透過 `get_preferences` 讀取 |

為什麼不讓 AI 直接改 SKILL.md：改寫會讓規則悄悄跑掉、無法追查來源、也很難回退。偏好改存成**結構化資料**，每一條都附上證據和信心值，可以追查、可以撤銷。

### 6.2 學習訊號從哪來

| 訊號 | 例子 | 強度 |
|---|---|---|
| 明確說出 | 「以後開頭都用來賓特寫講金句」 | 最強，確認後直接生效 |
| 候選卡選擇 | 給 4 張，你選了特寫看鏡頭那張、沒選資料畫面 | 強（等於兩兩比較） |
| 替換 | 把「低頭看稿」換成「看鏡頭」 | 強，代表淘汰了前者 |
| 鎖定 | 鎖住某顆 | 中，代表認可 |
| 刪除 | 刪掉圖卡鏡頭 | 中，代表淘汰 |
| 修剪 | 開場總被你從 3.5 秒剪到約 2.6 秒 | 學的是**長度** |
| 出片 | 最後成品的整體組成 | 弱，但可當成範例存起來 |

每一筆都寫進 `events.jsonl`，**同時記下當下鏡頭的分類標籤**，之後換素材也能沿用：

```json
{"ts":"2026-12-30T19:40:02","by":"user","op":"pick_candidate","slot":"hook",
 "chosen":{"framing":"特寫","gaze":"看鏡頭","utterance":"金句","energy":"高"},
 "rejected":[{"content":"資料畫面"},{"framing":"中景","gaze":"低頭看稿"}],
 "project":"20261230_關鍵時刻","program":"關鍵時刻"}
```

### 6.3 統計由程式算，不交給 LLM

針對每個「位置 × 標籤值」計算**選中率**，並扣掉這種鏡頭本來在素材裡就很常見的因素（lift）：

$$
\text{lift}(s,f)=\frac{P(\text{選中}\mid s,f)}{P(\text{出現在候選中}\mid s,f)}
$$

- 加上一個保守的預設值（Beta(2,2)）並讓舊紀錄隨時間淡化（半衰期約 30 天），避免一兩次操作就定案
- 升級門檻：**樣本數 ≥ 6、lift ≥ 1.5、跨 ≥ 2 個專案** → 列為「待確認偏好」
- 長度偏好：取各位置修剪後長度的中位數與四分位距

### 6.4 生命週期：觀察 → 待確認 → 已確認 → 淘汰

```mermaid
stateDiagram-v2
  [*] --> 觀察中: 操作紀錄累積
  觀察中 --> 待確認: 統計過門檻
  待確認 --> 已確認: 你同意
  待確認 --> 觀察中: 你拒絕（設冷卻期）
  [*] --> 已確認: 明確說出並確認
  已確認 --> 淘汰: 最近操作經常違反這條 / 你撤銷
```

AI 會在適當時機（例如出片後）呼叫 `review_learned()` 主動問你：
> 「最近 4 支片你在開頭有 9 次選『來賓特寫＋金句』，資料畫面被換掉 5 次。要把『開頭優先用來賓特寫金句、避免資料畫面』記成關鍵時刻的規則嗎？」

### 6.5 偏好檔格式與適用範圍

範圍由寬到窄：`global` → `program`（關鍵時刻）→ `speaker`（特定來賓）→ `project`（這一集）。
**範圍越窄越優先；明確說出的優先於統計出來的；新的優先於舊的。** 只在單一集講的話，預設只記在 `project`，不會擴散到其他集。

```json
{
  "rules": [
    { "id": "p_hook_cu", "scope": "program:關鍵時刻", "slot": "hook",
      "prefer": {"framing":"特寫","utterance":"金句","gaze":"看鏡頭"},
      "avoid": {"content":"資料畫面"},
      "weight": 0.8, "status": "confirmed", "source": "implicit",
      "evidence": {"n": 11, "lift": 2.3, "projects": 4}, "updated": "2026-12-30" },
    { "id": "p_hook_len", "scope": "global", "slot": "hook",
      "duration_ms": {"median": 2600, "iqr": [2300, 2900]}, "status": "confirmed" },
    { "id": "p_no_reading", "scope": "global", "slot": "*",
      "avoid": {"gaze":"低頭看稿"}, "weight": 1.0, "status": "confirmed", "source": "explicit" }
  ]
}
```

### 6.6 偏好在兩個地方生效

1. **程式排序（主要）**：`search_shots` 的分數 = 語意符合度 × 0.5 + 偏好 × 0.3 + 品質 × 0.2。這樣不管 AI 有沒有讀到偏好，候選順序本身就已經照你的喜好排好。
2. **提示詞**：`get_preferences(slot)` 回傳幾行精簡的文字規則，讓 AI 寫選片理由時能引用，例如「依 p_hook_cu 選了特寫」，你一看就知道為什麼。

## 7. SKILL.md 草稿（第 ① 層）

```markdown
---
name: short45-editor
description: 用 short45 MCP 把母帶＋腳本剪成 45 秒短片，並依自然語言或手動修改迭代。
---
# 每一輪的固定流程
1. 先呼叫 `sync(since_version)`。如果有使用者修改，用一句話複述你看到的變更。
2. 「這顆／第 N 鏡」→ 以 `ui.selected` 或 cNN 為準；不確定就先問。
3. 選片前呼叫 `get_preferences(slot)`；找替代鏡頭一律用 `search_shots`，前 3 名用 `inspect_frames` 確認。
4. 不要自己算秒數，改完一律呼叫 `fit_duration`。
5. 動到 3 顆以上就用 `apply_storyboard`（整包可復原），並 `open_timeline(play_range)` 給使用者看。
6. 碰到 `locked` 或 409 錯誤，不要硬試，回報並重新 sync。
7. 使用者講出可重複的偏好時 → `remember_preference`，先確認範圍（這一集／這個節目／全部）。
8. 出片後呼叫 `review_learned()`；有待確認的偏好就問使用者。
# 回覆格式
每次修改後列出：版本、總長、改了哪幾顆（cNN：原因）、品管違規。
```

## 8. 技術選型

| 部分 | Phase 1 建議 | 備註 |
|---|---|---|
| MCP 伺服器 | Python 3.11 ＋ 官方 `mcp` SDK（FastMCP），stdio | 迭代最快；faster-whisper 與 PySceneDetect 都是 Python 生態 |
| 素材索引 | ffmpeg、faster-whisper large-v3（每個字都有時間點）、PySceneDetect、分辨說話者 | 用 GPU |
| 看圖打標籤 | 縮圖拼貼一次送 8–16 顆鏡頭給 Gemini Flash 批次處理（或本機看圖模型） | 一集約幾十次呼叫 |
| 索引與紀錄 | SQLite（含全文搜尋）＋ jsonl | |
| 時間軸 UI | React ＋ Vite（打包成單一 HTML）＋ `@modelcontextprotocol/ext-apps` | 側欄入口 `aux_pane` |
| 預覽 | `<video>` 依剪輯表依序跳著播代理檔，字幕用 HTML 疊上去 | 不用先算影片 |
| 出片 | ffmpeg 濾鏡（裁切、字幕、接點）；橫轉直用人臉追蹤裁切 | 之後可呼叫你現有 Rust 工具的直拷管線 |
| 打包 | Antigravity plugin：`~/.gemini/config/plugins/short45/` | `plugin.json` ＋ `mcp_config.json` ＋ skills |

> [!NOTE]
> 如果想直接併進現有的 Rust/Tauri 工具，可以改用 Rust 的 MCP SDK（rmcp）。但素材索引還是會呼叫 Python 工具，所以建議 Phase 1 先用 Python 驗證流程，Phase 3 包 Tauri 時再決定要不要把核心搬到 Rust。

## 9. 里程碑（約 4–5 週）

| 階段 | 內容 | 驗收標準 |
|---|---|---|
| **M0 技術驗證（2–3 天）** | 最小的 MCP App：側欄播放本機 http 代理檔、`updateModelContext` 提示標籤、`callServerTool` 存檔 | 側欄能播影片、拖動時有提示標籤 → **確認可行才繼續** |
| M1 素材索引（1 週） | 代理檔、逐字稿、鏡頭切分、分類標籤、搜尋 | 1 小時母帶 15 分鐘內建完索引；人工抽查 30 顆，標籤正確率 ≥ 80% |
| M2 時間軸與工具（1 週） | `project.json`、修改流程（版本、鎖定、復原、品管檢查）、編輯工具、`fit_duration`、出片 | AI 從腳本產出 43–45 秒初剪，並能出 mp4 |
| M3 MCP App（1 週） | 時間軸拖拉、鎖定、選取變成提示標籤、候選卡、跟著 AI 跳轉播放 | 照 §5.3 的流程完整跑一次 |
| M4 偏好學習（1 週） | 操作紀錄、統計、三個學習工具、排序整合、SKILL.md | 實際剪 3 集後至少浮現 2 條待確認偏好；確認後候選排序明顯改變 |

## 10. 風險與待驗證

| 風險 | 處理方式 |
|---|---|
| MCP App 的安全政策（CSP）不讓 `<video>` 讀 `http://127.0.0.1:port` | 在 M0 先驗證 `resourceDomains`；不行就改用 blob 分段串流（透過 UI 工具分塊抓） |
| 工具回傳上限 1 MiB | 時間軸與縮圖改用只給 UI 的工具分批抓 |
| 側欄沒有關閉通知，畫面可能隨時被卸掉 | 每次操作都立刻存檔，UI 不保留任何狀態 |
| 國台語夾雜、專有名詞辨識錯 | 先把腳本文字當提示詞餵給語音辨識；用腳本比對來修正逐字稿 |
| 偏好學偏（過度學習） | 設門檻、讓舊紀錄淡化、跨專案條件、一定要你確認才生效、可以撤銷 |
| 橫轉直裁切切到人 | 先做說話者人臉追蹤，畫面中有多人時改用雙人構圖或上下分割版面 |

## 11. 需要你決定的事

1. **輸出比例**：母帶是 16:9，短片要 9:16 直式（需要人臉追蹤裁切）還是維持橫式？
2. **主要用哪個 AI 客戶端**：只用 Antigravity（可以用 MCP App），還是也要支援 Claude Code 之類（要另外做本機網頁的版本）？
3. **技術棧**：Phase 1 用 Python 驗證，還是直接用 Rust 併進現有工具？
4. **分類法**：§4 的欄位與選項是否符合你們的剪輯語言（例如要不要加「觀眾反應」「片頭標題卡」）？
5. **字幕、字卡**要不要放進 Phase 1？
