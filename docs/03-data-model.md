# 03 資料模型

所有產出物都有 JSON Schema（`schemas/<type>.v<N>.json`），存檔時驗證。**v1 已定稿**（P0-05，見 `schemas/*.v1.json`、`schemas/examples/*.v1.json`、`engine/shorts_studio/core/schemas.py`）。

## 1. 專案資料夾

```
<project>/
├── project.json
├── artifacts/
│   ├── script/v1.json          # 長片劇本（由 docx 解析）
│   ├── narration/v3.json       # Short 口白
│   ├── voiceover/v2.json       # 配音檔＋逐句對齊
│   └── timeline/working.json   # 編輯中（Command Bus 管理），提交時另存 vN
├── index/
│   ├── lines.json              # 長片原台詞（燒入字幕 OCR／SRT／語音辨識）
│   ├── shots.sqlite            # 鏡頭索引
│   └── sheets/                 # 縮圖拼貼
├── audio/                      # 匯入的口白 MP3、配樂
├── proxy/                      # 540p 代理檔
├── inbox/  assets/             # 外部素材投放處／已匯入
├── events.jsonl
├── exports/                    # 剪映草稿副本、mp4、srt、qc 報告
└── .lock
```

## 2. project.json

```json
{
  "schema": "project.v1",
  "id": "prj_20261230_ab12",
  "title": "外送鬼訂單 Short EP1",
  "workflow": { "id": "ai-story-short-v1", "version": 1, "params_override": {} },
  "series": { "id": "ebc-ai-story", "version": 1 },
  "media": [
    { "asset_id": "m1", "root": "share_ai_story", "path": "YT影片-排播/外送員的高額小費-蔡林翰.mp4",
      "kind": "master", "origin": "master", "fingerprint": "size+mtime+head-sha1",
      "duration_ms": 517100, "width": 1920, "height": 1080, "fps": 29.97 }
  ],
  "sources": { "script_docx": { "root": "share_ai_story", "path": "01 腳本/第5期/1215-外送鬼訂單AI/外送員的高額小費.docx" } },
  "stages": {
    "narrate":    { "state": "done",   "artifact": "narration/v3" },
    "voice":      { "state": "done",   "artifact": "voiceover/v2" },
    "storyboard": { "state": "done",   "artifact": "timeline/v1" },
    "arrange":    { "state": "active" },
    "deliver":    { "state": "pending" }
  },
  "created_by": "editor01@pc-02", "app_version": "0.1.0"
}
```

- `root` 是媒體根目錄 ID，每台電腦在 `%APPDATA%\ShortsStudio\settings.json` 對應實際路徑（例如 `share_ai_story` ↔ `\\10.3.19.234\...\【東森AI說故事】`）；`project` 表示專案資料夾本身。
- 長片與劇本**只讀取、不複製**（代理檔與索引放專案內）。

## 3. 長片劇本 `script`（由 docx 解析）

```json
{
  "schema": "script.v1",
  "acts": [
    { "act_id": "A4", "title": "第四幕：指路人", "scenes": [
      { "scene_id": "S4.2", "place": "產業道路空地", "time": "凌晨 00:50",
        "items": [
          { "item_id": "I0412", "type": "visual", "text": "火光照亮兩人慘白的臉，金紙灰燼在夜空中亂飛" },
          { "item_id": "I0413", "type": "dialogue", "speaker": "小寬", "text": "蛤……？你剛剛……在路口有看到人？" },
          { "item_id": "I0414", "type": "sfx", "text": "一陣陰冷強風吹過" },
          { "item_id": "I0415", "type": "os", "text": "那裡的燈光很暗，我只能看見一團死黑的影子。" } ] } ] } ]
}
```

解析規則（寬鬆）：`【…】`幕標題、`場景：… 時間：…`、`[畫面：…]`、`[SFX：…]`、`角色 (語氣): 台詞`、`(OS): …`。解析不了的段落保留為 `type: "text"`。

## 4. 長片原台詞 `lines.json` 與鏡頭索引

`lines.json`：長片中每句台詞（燒入字幕 OCR ＞ 既有 SRT ＞ 語音辨識；可交叉校對），附 `start_ms/end_ms`、`shot_ids`、對應的劇本 `item_id`（模糊比對）。用途：知道每顆鏡頭在演哪一段劇情。

`shots.sqlite`：

| 欄位 | 說明 |
|---|---|
| `shot_id`、`asset_id`、`start_ms`、`end_ms` | 鏡頭範圍 |
| `description` | 一句話描述（看圖模型）：「外送員騎車側面，夜晚，緊張」 |
| `script_items` | 對應的劇本項目（透過台詞與畫面描述比對） |
| `tags`（JSON） | 分類法標籤（[05](05-preference-learning.md)） |
| `subjects`（JSON） | 主體框 `[{label, x, y, w, h}]`（比例座標） |
| `crop_suggestion`（JSON） | 自動裁切建議（§7） |
| `burned_sub`（JSON） | 燒入字幕區域 `{y, h}` |
| `style` | `anime` ｜ `photoreal` ｜ `other`（依創作者不同） |
| `motion` | `static` ｜ `push` ｜ `pan` ｜ `action` |
| `kind`、`origin` | `master_shot`／`external_video`／`still`；`master`／`external`／`ai_generated` |

## 5. Short 口白 `narration`

```json
{
  "schema": "narration.v1",
  "based_on": { "script": "script/v1", "media_index": "idx_7f3a" },
  "target_ms": 40000,
  "voice": "first_person",
  "beats": [
    { "beat_id": "b1", "role": "hook",
      "lines": [ { "line_id": "n01", "text": "如果有一天" }, { "line_id": "n02", "text": "你發現" },
                 { "line_id": "n03", "text": "你要服務的對象" }, { "line_id": "n04", "text": "不是人" } ],
      "picture_hint": "詭異的手、外送員驚恐特寫", "script_items": ["I0901"], "locked": false },
    { "beat_id": "b6", "role": "cliffhanger",
      "lines": [ { "line_id": "n25", "text": "芒草叢邊" }, { "line_id": "n26", "text": "站著一個人影..." } ],
      "picture_hint": "車燈照到芒草叢中的人影（長片沒有 → 需補鏡頭）", "hold_ms": 4000 }
  ],
  "estimated_ms": 36500,
  "ai_reason": "用第一人稱回憶切入，鋪陳高額小費與越走越偏，停在看見人影，不揭露燒金紙與腳踏車"
}
```

- **一行 = 一句字幕**（和同事、AutoSub 的習慣一致），建議 4–9 字。
- `role`：`hook`、`setup`、`rising`、`twist`、`cliffhanger`。
- `picture_hint`／`script_items`：給選鏡用的提示。
- 匯出 `narration.txt`（一行一句）給 TTS 與 AutoSub。

## 6. 配音 `voiceover`

```json
{
  "schema": "voiceover.v1",
  "based_on": { "narration": "narration/v3" },
  "audio": { "root": "project", "path": "audio/narration_v3.mp3", "duration_ms": 37200, "source": "import" },
  "alignment": { "engine": "sherpa-onnx/paraformer-zh", "lines": [
    { "line_id": "n01", "start_ms": 162, "end_ms": 882, "score": 0.97 },
    { "line_id": "n02", "start_ms": 1694, "end_ms": 2114, "score": 0.95 } ] },
  "mismatches": []
}
```

- 對齊：以口白文字對配音做強制對齊（沿用 AutoSub 引擎）；配音念錯或漏句列在 `mismatches`。
- 句間停頓、整體長度由配音決定，時間軸跟著它走。

## 7. 時間軸 `timeline`

```json
{
  "schema": "timeline.v1",
  "version": 42,
  "based_on": { "voiceover": "voiceover/v2" },
  "format": { "width": 1080, "height": 1920, "fps": 30 },
  "tracks": {
    "V1": [
      { "clip_id": "v01", "beat_id": "b1", "covers": ["n01", "n02"],
        "src": { "asset_id": "m1", "in_ms": 41400, "out_ms": 43800 },
        "layout": "fill",
        "crop": { "mode": "keyframes", "keys": [ { "t": 0, "cx": 0.5, "cy": 0.5, "zoom": 1.0 },
                                                 { "t": 2400, "cx": 0.55, "cy": 0.5, "zoom": 1.06 } ] },
        "fx": { "sub_blur": "auto" }, "locked": false, "by": "ai",
        "reason": "n01-n02 鋪陳詭異感，用伸出的手特寫" }
    ],
    "V2": [],
    "A1": [ { "clip_id": "a01", "src": { "kind": "voiceover", "ref": "voiceover/v2" }, "at_ms": 0 } ],
    "A2": [ { "clip_id": "m01", "src": { "root": "project", "path": "audio/bgm_tension.mp3" }, "at_ms": 0, "gain_db": -14, "duck_under": "A1" } ],
    "A3": [],
    "T":  [ { "from": "voiceover/v2", "style": "series" } ]
  },
  "ui": { "selected": ["v01"], "playhead_ms": 1200 }
}
```

- **V1 畫面軌**依序排列、不留空隙。**每段是長片的一個「段落」**（連續範圍，常包含長片本身的多顆鏡頭），用 `covers` 記錄對應哪些口白句（通常 2–5 句）；**段落交界吸附在句子起點**。依據：[notes/2026-12-30-editing-pattern.md](notes/2026-12-30-editing-pattern.md)（同事 40 秒約 6–10 段、可見鏡頭約 15 個）。
- 段落內的裁切依**每顆內部鏡頭**各自設定（`crop.per_shot`，對應長片鏡頭切點），也可用關鍵影格。
- **`layout`**：`fill`（9:16 填滿，＝剪映縮放約 3.16）、`fit_blur`（16:9 置中＋上下模糊背景，用於雙人或寬景）、`fit_black`。
- **節奏**：依 `pacing`（預設 `standard`，比同事現行稍快）決定「可見鏡頭」的平均與上限長度；段落內長片原鏡頭超過上限時，在下一個口白句子起點切到下一段或另一顆鏡頭。
- **`crop`**：`center`／`manual`／`keyframes`／`per_shot`（可做慢推、從 A 平移到 B、或依長片內部鏡頭各自設定），預設來自鏡頭索引的 `crop_suggestion`。
- **`fx.sub_blur`**：母帶鏡頭預設 `auto`（依燒入字幕區域加模糊帶）；外部素材預設 `off`；`manual` 搭配 `blur_box {y, h}`。
- **A1 口白**、**A2 配樂**、**A3 音效／原片聲音**（`src.asset_id` ＋ `in_ms/out_ms`，可與畫面錯開：音畫分離模式）。
- **T 字幕**由配音對齊產生，樣式來自系列模板；同事也可在剪映改。
- `link`／`unlink`：原片聲音模式下，畫面與聲音的連動群組（同 ADR-0007）。

## 8. 系列模板 `series/<id>.yaml`

```yaml
id: ebc-ai-story
version: 1
canvas: { width: 1080, height: 1920, fps: 30 }
target_ms: 40000
pacing:                            # 剪接節奏預設（使用者 2026-12-30：比同事現行稍快一點即可，不要超快）
  default: standard
  presets: { fast: { avg_shot_ms: 1800, max_shot_ms: 2800 }, standard: { avg_shot_ms: 2200, max_shot_ms: 3500 }, relaxed: { avg_shot_ms: 2800, max_shot_ms: 4500 } }   # relaxed ≈ 同事現行
overlays:
  logo: { file: assets/ebc_ai_logo.png, capcut: { scale: 2.0, x: -2200, y: 1400 } }   # 依 shorts-壓霸位置 截圖
source_masks:
  burned_sub: { detect: auto, fallback: { y: 0.80, h: 0.12 }, treatment: blur }
captions:                          # 依 Shorts-設定.txt
  font: 思源黑體 Bold              # Noto Sans TC Bold
  size_capcut: 15                  # 14–16
  bold: true
  style_preset: 1                  # 剪映「樣式：第一種」
  scale_range: [1.04, 1.35]
  position_capcut: { x: 0, y: -1260 }
  bubble_style: { font: 思源中宋, size_capcut: 10, stroke: 9, align: vertical_center }  # 漫畫對話框（選用）
end_card: { file: null, duration_ms: 0 }   # 〔待確認 Q15〕各集不一定有
audio:
  narration_lufs: -16
  bgm_duck_db: -10
```

## 9. 剪映草稿 `capcut_draft`（交付物）

- 以**範本草稿**（從同事真實草稿抽出的骨架，存於 `templates/capcut/<版本>/`）為底，產生新的草稿資料夾：`<剪映草稿目錄>/<專案名>-ShortsStudio-v<N>/`。
- 對應關係（P0-07 驗證後定稿）：

| 時間軸 | 剪映草稿 |
|---|---|
| V1 片段（`fill`） | 主視訊軌 segment：`source_timerange`、`target_timerange`、`clip.scale ≈ 3.16`、`clip.transform.x/y`（由 `cx/cy` 換算） |
| `fit_blur` | 視訊 segment `scale 1.0` ＋ 畫布模糊背景（`canvases`） |
| `crop.keyframes` | 位置／縮放關鍵影格 |
| `fx.sub_blur` | 遮罩／模糊調整（比照同事草稿做法） |
| V2 外部素材 | 疊加視訊軌 |
| A1 口白、A2 配樂、A3 音效 | 音訊軌 |
| T 字幕 | 文字軌（樣式依系列模板） |
| 系列台標 | 疊加貼圖軌 |

- 寫入前偵測剪映版本；不支援或已加密 → 只輸出 mp4＋SRT 並提示。
- 草稿路徑與素材路徑都用**絕對路徑**（剪映要求），依該電腦的媒體根目錄對應換算。

## 10. 操作與事件

Command Bus 的操作（op）：`insert`、`remove`、`move`、`trim`、`slip`、`replace_src`、`set_layout`、`set_crop`、`set_fx`、`link`／`unlink`、`set_lock`、`pick_candidate`、`set_selection`（不升版本）、`batch`。口白另有：`edit_line`、`split_line`、`merge_lines`、`move_line`、`delete_line`、`insert_line`。

`events.jsonl`：時間、使用者、來源（`ai`｜`user`｜`system`）、階段、op、前後摘要、相關鏡頭的標籤快照、**口白修改前後文字**（給口白風格學習）。

## 11. 外部素材與缺鏡需求單（ADR-0006）

同事已有的做法：Flow／Veo 生成 9:16 片段（如 `Rider_moving_down_dark_lane_*.mp4`）、Gemini 生成 9:16 圖（如 `外送員視角_人影_近景_1080x1920.png`）。

- 素材記錄 `origin: ai_generated` ＋ `provenance`（工具、提示詞、產生者、對應需求單）。
- 需求單：`request_id`、`beat_id`、`need`、`duration_ms`、`aspect: "9:16"`、`style`（依前後鏡頭：`anime`／`photoreal`）、`suggested_prompt`（Flow 用英文提示詞＋Gemini 圖片提示詞）、`status`。

## 12. 版本與遷移

每種產出物 schema 有整數版本；`core/migrations/<type>/v1_to_v2.py`；開啟專案自動遷移並備份；每個 migration 附舊檔樣本測試。
