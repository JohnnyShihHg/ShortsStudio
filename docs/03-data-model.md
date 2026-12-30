# 03 資料模型

所有產出物都有 JSON Schema（`schemas/<type>.v<N>.json`），存檔時驗證。以下為 v1 草案，P0-05 定稿。

## 1. 專案資料夾

```
<project>/
├── project.json            # 專案中繼資料、workflow、階段狀態、各產出物目前版本
├── artifacts/
│   ├── script/v1.json
│   ├── outline/v3.json     # 每次提交產生新版本（不可變），project.json 指向目前版本
│   ├── storyboard/v2.json
│   └── timeline/working.json  # 編輯中的時間軸（Command Bus 管理），提交時另存 vN
├── index/                  # media_index：transcript.json、shots.sqlite、sheets/
├── proxy/
├── events.jsonl            # 只附加，不修改
├── exports/
└── .lock
```

## 2. project.json

```json
{
  "schema": "project.v1",
  "id": "prj_20261230_ab12",
  "title": "台積電赴美 45 秒",
  "program": "kwt",
  "workflow": { "id": "kwt-short-v1", "version": 1, "params_override": {} },
  "media": [
    { "asset_id": "m1", "root": "nas_video", "path": "2026/1230/master.mxf",
      "fingerprint": "size+mtime+head-sha1", "duration_ms": 3612000 }
  ],
  "stages": {
    "outline":        { "state": "done",   "artifact": "outline/v3" },
    "storyboard":     { "state": "review", "artifact": "storyboard/v2" },
    "select_arrange": { "state": "pending" },
    "render":         { "state": "pending" }
  },
  "created_by": "user@pc-01", "app_version": "0.1.0"
}
```

- `root` 是媒體根目錄 ID，每台電腦在 `%APPDATA%\ShortsStudio\settings.json` 裡對應實際路徑。
- `fingerprint` 用來確認換電腦後找到的是同一個檔案。

## 3. outline（同事拆腳本、定主軸）

```json
{
  "schema": "outline.v1",
  "thesis": "台積電赴美不是撤退，是用產能換關稅籌碼",
  "segments": [
    { "seg_id": "g1", "role_hint": "hook", "key_point": "美國廠成本比台灣高 50%",
      "script_refs": [{ "line": 3 }, { "line": 4 }], "priority": 1, "target_ms": null }
  ],
  "notes": "結尾要回到台灣優勢"
}
```

〔待決定 Q2〕同事現有格式；P1-07 提供匯入轉換。

## 4. media_index（素材索引）

- `transcript.json`：`[{ "w": "台積電", "s": 251300, "e": 251820, "spk": "S2" }]`（每字時間點）＋句子分段＋靜音段。
- `shots.sqlite`：

| 欄位 | 說明 |
|---|---|
| `shot_id`、`asset_id`、`start_ms`、`end_ms` | 鏡頭範圍 |
| `speaker`、`text` | 這段在講什麼（含全文搜尋） |
| `tags`（JSON） | 分類法標籤，見 [05](05-preference-learning.md)；P1 先放程式算得出的（能量、長度），P2 加看圖標籤 |
| `quality`（JSON） | 黑幀、晃動、切到字 |
| `thumb`、`sheet` | 縮圖路徑 |
| `kind` | `video_shot` ｜ `still` ｜ `graphic`（〔待決定 Q3〕外部素材） |

## 5. storyboard（AI 拆分鏡）

```json
{
  "schema": "storyboard.v1",
  "based_on": { "outline": "outline/v3", "media_index": "idx_7f3a" },
  "target_ms": 45000,
  "cards": [
    {
      "card_id": "k01", "seg_id": "g1", "slot": "hook",
      "audio": { "asset_id": "m1", "in_ms": 251300, "out_ms": 254100,
                 "text": "美國廠成本比台灣高一半" },
      "visual_need": "講者特寫、情緒強，或成本對比圖卡",
      "duration_ms": 2800,
      "candidates": [
        { "ref": { "shot_id": "sh_0412" }, "score": 0.83,
          "reasons": ["看鏡頭", "能量高", "偏好 p_hook_cu"] }
      ],
      "ai_reason": "最有衝突感的一句當開場"
    }
  ]
}
```

- **聲音（audio）與畫面（visual）分開**：分鏡先決定「講哪一句」，選圖階段再決定「畫面放什麼」。預設畫面就是講者本身。

## 6. timeline（選圖排列的編輯中狀態）

```json
{
  "schema": "timeline.v1",
  "version": 42,
  "based_on": { "storyboard": "storyboard/v2" },
  "format": { "aspect": "9:16", "fps": 29.97, "width": 1080, "height": 1920 },
  "tracks": {
    "A":  [{ "clip_id": "a01", "card_id": "k01", "asset_id": "m1", "in_ms": 251300, "out_ms": 254100, "locked": false }],
    "V1": [{ "clip_id": "v01", "card_id": "k01", "ref": { "shot_id": "sh_0412" }, "follow": "a01",
             "crop": { "mode": "face_track" }, "locked": true, "by": "user" }],
    "V2": [],
    "T":  []
  },
  "ui": { "selected": ["v01"], "playhead_ms": 1200 }
}
```

- 軌道：`A` 聲音（講話段）、`V1` 主畫面、`V2` 疊加圖／B-roll、`T` 字幕字卡。
- `follow`：畫面跟著某段聲音的長度（最常見情況），移動聲音時畫面一起動。
- 時間軸的時間位置由各段長度依序推算，不另存起點（避免不一致）。

## 7. 操作與事件

Command Bus 接受的操作（op）：

```json
{ "op": "move", "clip_id": "a05", "to_index": 3, "base_version": 41, "by": "user", "txn": "t_88" }
```

`op` 種類（v1）：`insert`、`remove`、`move`、`trim`、`replace_ref`、`set_lock`、`set_crop`、`pick_candidate`、`set_selection`（不升版本）、`batch`（整包，可一次復原）。

`events.jsonl` 每筆：時間、使用者、來源（`ai`｜`user`｜`system`）、階段、op、修改前後摘要、**當下相關鏡頭的標籤快照**（給偏好學習）。

## 8. 版本與遷移

- 每種產出物 schema 有整數版本；`core/migrations/<type>/v1_to_v2.py`。
- 開啟專案時自動遷移到目前版本，遷移前備份成 `*.bak`。
- 每個 migration 都要有「舊檔 → 新檔」的測試樣本（`tests/fixtures/migrations/`）。
