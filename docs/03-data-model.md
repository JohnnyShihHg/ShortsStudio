# 03 資料模型

所有持久化產出物都有 JSON Schema（`schemas/<type>.v<N>.json`），存檔時驗證。
- **目前狀態**：初版 Schema 已於 `P0-05` 建立（`schemas/*.v1.json`、`engine/shorts_studio/core/schemas.py`）。
- **P1 前修訂豁免（ADR-0009）**：在 `P0-07`（剪映草稿實測）完成後，將由 **`P0-11` 一次性原地修訂 `*.v1.json`** 補齊下方標註之段落內部鏡頭、候選清單、副導紅筆提案與配樂裁切欄位（在 P1 首版安裝檔交付同事建案前豁免 `v1_to_v2` migration）。

## 1. 專案資料夾

預設自動建立於本機 `%USERPROFILE%\Videos\ShortsStudio\<日期-片名>\`（不強迫非技術使用者挑選路徑，整包資料夾可自由搬移）：

```
<project>/
├── project.json
├── artifacts/
│   ├── script/v1.json          # 長片劇本（由 docx 解析）
│   ├── narration/v3.json       # Short 口白（含副導紅筆提案與字幕顯示覆寫）
│   ├── voiceover/v2.json       # 配音檔（單檔或多檔拼接）＋逐句對齊
│   └── timeline/working.json   # 編輯中時間軸（Command Bus 管理），提交時另存 vN
├── index/
│   ├── manifest.json           # media_index.v1：母帶指紋、台詞與切鏡就緒狀態、標註進度
│   ├── lines.json              # 長片原台詞（既有 AutoSub SRT ＞ 底部差異觸發 OCR ＞ 語音辨識）
│   ├── shots.sqlite            # 鏡頭索引
│   └── sheets/                 # 縮圖拼貼（由本機代理檔產生）
├── audio/                      # 匯入／拼接後的口白音檔、配樂
├── proxy/                      # 540p 本機代理檔（單次順序讀取母帶產生）
├── inbox/  assets/             # 外部素材投放處／已匯入
├── events.jsonl                # 操作事件紀錄（供復原與偏好學習）
├── exports/                    # 剪映草稿副本、srt、備案 mp4、qc 報告
└── .lock
```

- **相對路徑安全規範**：所有專案內儲存之相對路徑除禁止磁碟代號（`C:`）與開頭斜線外，**必須嚴格阻擋 `..` 目錄穿越（Path Traversal）**（`P0-11` 補強於 JSON Schema 與 `schemas.py`）。

## 2. `project.json`

```json
{
  "schema": "project.v1",
  "id": "prj_20261230_ab12",
  "title": "外送鬼訂單 Short EP1",
  "workflow": { "id": "ai-story-short-v1", "version": 1, "params_override": {} },
  "series": { "id": "ebc-ai-story", "version": 1 },
  "media": [
    { "asset_id": "m1", "root": "share_ai_story", "path": "YT影片-排播/外送員的高額小費-蔡林翰.mp4",
      "kind": "master", "origin": "master", "fingerprint": "size:635437056+head64k:a1b2...+tail64k:c3d4...",
      "duration_ms": 517100, "width": 1920, "height": 1080, "fps": 29.97 }
  ],
  "sources": { "script_docx": { "root": "share_ai_story", "path": "01 腳本/第5期/1215-外送鬼訂單AI/外送員的高額小費.docx" } },
  "stages": {
    "narrate": { "state": "done",   "artifact": "narration/v3" },
    "voice":   { "state": "done",   "artifact": "voiceover/v2" },
    "arrange": { "state": "active", "artifact": "timeline/v1" },
    "deliver": { "state": "pending" }
  },
  "created_by": "editor01@pc-02", "app_version": "0.1.0"
}
```

- `root` 是媒體根目錄 ID，每台電腦在 `%APPDATA%\ShortsStudio\settings.json` 對應實際路徑（例如 `share_ai_story` ↔ `\\10.3.19.234\...\【東森AI說故事】`）；`project` 表示專案資料夾本身。
- **`fingerprint` 與歸檔自動重定位**：採用 `size + head64k_sha1 + tail64k_sha1`（**不把易因 SMB 搬移而改變的 `mtime` 納入相等性判斷**）。當長片由 `YT影片-排播\` 歸檔移至 `YT影片-已上架\` 時，開啟專案可依檔名與指紋自動於根目錄下重定位。
- 若同集同時存在 `-LOGO.mp4` 與無台標母帶，優先提示選用無台標母帶。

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

解析規則（寬鬆）：`【…】`幕標題、`場景：… 時間：…`、`[畫面：…]`、`[SFX：…]`、`角色 (語氣): 台詞`、`(OS): …`。解析不了的段落保留為 `type: "text"`。選取長片後若同資料夾無 docx，自動於 `01 腳本` 目錄依片名關鍵字搜尋候選劇本。

## 4. 媒體索引清單 `media_index`、長片原台詞 `lines.json` 與 `shots.sqlite`

- **`index/manifest.json`（`media-index.v1`，`P0-11` 新增）**：記錄 `index_id`、對應 `asset_id` 與 `fingerprint`、`proxy_ready`、`lines_source`（`srt`｜`ocr`｜`asr`）、`shot_count`、`annotated_shot_count`。
- **`lines.json` 來源優先序（修正對齊 ADR-0007／ADR-0009）**：
  **`既有 AutoSub SRT／ASS ＞ 底部字幕條畫面差異觸發 OCR ＞ 語音辨識`**。
  當排播資料夾已有 `.srt` 時直接採用（0 秒免跑全片 OCR，僅抽樣定位燒入字幕遮罩框 `y, h`），保護舊電腦 CPU 與記憶體。
- **`shots.sqlite` 欄位**（分類法標籤內部一律存**英文穩定 ID**，與 `taxonomies/ai-story.yaml` 及 `preferences.v1` 一致）：

| 欄位 | 說明 |
|---|---|
| `shot_id`、`asset_id`、`start_ms`、`end_ms` | 鏡頭範圍（對齊母帶影格邊界） |
| `description` | 一句話描述（劇本對照初填；入圍候選鏡頭再由看圖模型精標） |
| `script_items`（JSON） | 對應的劇本項目 `item_id[]`（透過台詞時間與畫面描述比對） |
| `tags`（JSON） | 分類法標籤（英文穩定 ID，見 [05](05-preference-learning.md)） |
| `subjects`（JSON） | 主體框 `[{label, x, y, w, h}]`（母帶 `0..1` 比例座標） |
| `crop_suggestion`（JSON） | 單鏡自動裁切與建議版面（`layout` + `cx, cy, zoom`） |
| `burned_sub`（JSON） | 燒入字幕區域 `{y, h}` |
| `style` | `anime` ｜ `photoreal` ｜ `other` |
| `motion` | `static` ｜ `push` ｜ `pan` ｜ `action` |
| `asset_kind`、`origin` | `master`／`external_video`／`still`；`master`／`external`／`ai_generated` |

## 5. Short 剪輯腳本與口白 `narration`（支援雙模式、紅筆提案與字幕覆寫）

```json
{
  "schema": "narration.v1",
  "mode": "rewrite_narration",
  "episode_part": 1,
  "based_on": { "script": "script/v1" },
  "target_ms": 55000,
  "max_ms": 180000,
  "voice": "first_person",
  "beats": [
    { "beat_id": "b1", "role": "hook",
      "lines": [
        { "line_id": "n01", "text": "如果有一天", "caption_text": null, "proposal": null,
          "source_span": { "asset_id": "m1", "start_ms": 62100, "end_ms": 63500 } },
        { "line_id": "n02", "text": "你發現", "proposal": { "text": "你在深夜發現", "reason": "加強時間氛圍" } },
        { "line_id": "n03", "text": "你要服務的對象" },
        { "line_id": "n04", "text": "不是人" }
      ],
      "picture_hint": "詭異的手、外送員驚恐特寫", "script_items": ["I0901"], "locked": false },
    { "beat_id": "b6", "role": "cliffhanger",
      "lines": [ { "line_id": "n25", "text": "芒草叢邊" }, { "line_id": "n26", "text": "站著一個人影..." } ],
      "picture_hint": "車燈照到芒草叢中的人影（長片沒有 → 需補鏡頭）", "hold_ms": 4000 }
  ],
  "estimated_ms": 52000,
  "split_suggestion": null,
  "ai_reason": "用第一人稱回憶切入，鋪陳高額小費與越走越偏，停在看見人影，不揭露結局"
}
```

- **`mode`（ADR-0010 雙模式）**：
  - `"condense_original"`（模式 A 原片精華濃縮）：每句附 `source_span` 對應長片原句時間區間，可直接免 TTS 產生包含原片口白＋原片配樂之時間軸（無须進入步驟 ② 匯入 MP3）。
  - `"rewrite_narration"`（模式 B 重寫／混編旁白）：匯出適合 **MiniMax TTS** 的自然斷句稿，並於步驟 ② 對齊匯入之單檔／多檔 TTS MP3（亦允許混編時個別保留有 `source_span` 的原片句）。
- **時長彈性與拆集**：`target_ms` 預設 `55000`（45–60s），硬上限 `max_ms: 180000`（180s）；超過 180s 時填入 `split_suggestion` 提示拆分為 `EP1 / EP2`。

- **一行 = 一句短字幕**（建議 4–9 字，與同事及 AutoSub 習慣一致）。
- **`proposal`（`P0-11` 補齊）**：儲存尚未決定的副導紅筆修改建議（原句劃線、紅字顯示 `proposal.text`，同事點「採用／不要」才寫入正式 `text` 或清除）。支援單句級與整段 beat 級紅筆提案。
- **`caption_text`（`P0-11` 補齊，選填）**：配音完成後，若同事在步驟 ②／③ **僅修正字幕錯別字或標點（不重配音）**，寫入 `caption_text`（未填時預設等於 `text`），不升版觸發配音過期。
- **雙格式複製／匯出**：
  1. `narration.txt`（一行一句，供字幕對齊）；
  2. **TTS 配音用自然斷句稿**（同一 beat 內自動串接標點，避免外部 TTS 逐行斷氣）。

## 6. 配音 `voiceover`（支援單檔與多檔分句拼接）

```json
{
  "schema": "voiceover.v1",
  "based_on": { "narration": "narration/v3" },
  "audio": { "root": "project", "path": "audio/narration_v3.mp3", "duration_ms": 37200, "source": "import" },
  "segments_imported": [],
  "alignment": { "engine": "sherpa-onnx/paraformer-zh", "lines": [
    { "line_id": "n01", "start_ms": 162, "end_ms": 882, "score": 0.97 },
    { "line_id": "n02", "start_ms": 1694, "end_ms": 2114, "score": 0.95 } ] },
  "mismatches": []
}
```

- 支援拖入**單一整段 MP3/WAV**，或**多個分句音檔**（如《天空無僥倖》的分句 TTS 檔，系統依序無縫拼接為 `audio/narration_vN.wav/.mp3`，記錄於 `segments_imported` 並直接獲得精準句界）。
- 強制對齊沿用 AutoSub 引擎；念錯或漏句列於 `mismatches`。

## 7. 時間軸 `timeline`（段落式剪接 ＋ 內部鏡頭 `shots[]` ＋ 候選與紅筆提案）

```json
{
  "schema": "timeline.v1",
  "version": 42,
  "based_on": { "voiceover": "voiceover/v2" },
  "format": { "width": 1080, "height": 1920, "fps": 30 },
  "tracks": {
    "V1": [
      { "clip_id": "v01", "beat_id": "b1", "covers": ["n01", "n02", "n03", "n04"],
        "src": { "asset_id": "m1", "in_ms": 41400, "out_ms": 46800 },
        "speed": 1.0,
        "layout": "fill",
        "crop": {
          "mode": "shots",
          "shots": [
            { "shot_id": "sh_031", "in_ms": 41400, "out_ms": 43800, "layout": "fill", "cx": 0.50, "cy": 0.50, "zoom": 1.0 },
            { "shot_id": "sh_032", "in_ms": 43800, "out_ms": 46800, "layout": "fit_blur", "cx": 0.50, "cy": 0.50, "zoom": 1.0 }
          ]
        },
        "candidates": [
          { "asset_id": "m1", "in_ms": 120400, "out_ms": 125800, "score": 0.84, "reason": "外送員回頭特寫，壓迫感強", "tags": { "framing": "closeup", "emotion": "tense" } }
        ],
        "proposal": null,
        "fx": { "sub_blur": "auto" }, "locked": false, "by": "ai",
        "reason": "n01-n04 鋪陳詭異感，保留長片原切點並於雙人鏡自動切 fit_blur" }
    ],
    "V2": [
      { "clip_id": "v_ext01", "at_ms": 33200,
        "src": { "asset_id": "ext_png1", "in_ms": 0, "out_ms": 4000 },
        "layout": "fill",
        "crop": { "mode": "keyframes", "keys": [
          { "t": 0, "cx": 0.5, "cy": 0.5, "zoom": 1.0 },
          { "t": 4000, "cx": 0.5, "cy": 0.48, "zoom": 1.08 }
        ] },
        "fx": { "sub_blur": "off" }, "locked": true, "by": "user" }
    ],
    "A1": [ { "clip_id": "a01", "src": { "kind": "voiceover", "ref": "voiceover/v2" }, "at_ms": 0 } ],
    "A2": [ { "clip_id": "m01", "src": { "root": "project", "path": "audio/bgm_tension.mp3", "in_ms": 0, "out_ms": 41200 },
              "at_ms": 0, "gain_db": -14, "duck_under": "A1", "fade_out_ms": 1500 } ],
    "A3": [],
    "T":  [ { "from": "voiceover/v2", "style": "series" } ]
  },
  "ui": { "selected": ["v01"], "playhead_ms": 1200 }
}
```

### `P0-11` 明確化之關鍵幾何與結構約束
1. **段落與內部鏡頭（`crop.mode = "shots"`，取代原粗糙的 `per_shot`）**：
   - `V1` 每段是長片的一個連續「段落」（涵蓋 2–5 句口白，段落交界吸附口白句子起點）。
   - `shots[]` 使用**母帶絕對毫秒 `in_ms..out_ms`**，Pydantic 強制驗證 `shots[0].in_ms == src.in_ms`、`shots[-1].out_ms == src.out_ms` 且相鄰無縫不重疊；對段落執行 `trim`／`slip` 時 Command Bus 自動同步裁切 `shots[]`。
   - 每個內部 `shot` 帶 `shot_id`（供偏好學習記錄）與選填 `layout` 覆寫（解決單一段落內單人鏡 `fill` 與雙人鏡 `fit_blur` 混排問題）。
   - `keyframes` 模式的 `t` 明確定義為**片段內相對毫秒（`0 .. out_ms - in_ms`）**；`CropSpec` 依 `mode` 強制驗證必填子欄位。
2. **`(cx, cy, zoom)` 座標幾何定義**：
   - `(cx, cy)` 統一為**「9:16 裁切視窗中心點在母帶畫面上的正規化座標（`0.0` 左／上緣，`0.5` 正中，`1.0` 右／下緣）」**。
   - 在 `16:9` 母帶 `layout: "fill"` 且 `zoom: 1.0`（即高度剛好填滿 `9:16`）時，視窗半寬占母帶寬度 $\frac{81}{512} \approx 0.1582$，引擎自動將有效中心夾限於 $[0.1582, 0.8418]$ 防止露出黑邊，並據此精確換算剪映 `clip.scale`、`clip.transform.x/y`、CSS 預覽偏移與 `ffmpeg crop`。
3. **候選清單 `candidates[]` 與紅筆提案 `proposal`**：
   - `candidates[]` 持久化儲存該段落的前 5 名備選範圍、理由與標籤快照，既供 UI 即點即換，亦作為偏好學習 `lift` 公式的未選中分母。
   - `proposal` 儲存副導 AI 建議替換的新段落或版面（使用者點「採用／不要」才生效）。
4. **靜態圖、`V2` 疊加與 `A2` 配樂長度**：
   - `V2` 疊加軌上的片段**必填 `at_ms`**；靜態圖（`kind: "still"`）以 `in_ms: 0, out_ms: <顯示毫秒>` 表示時長。
   - `A2` 配樂支援 `in_ms`、`out_ms` 與 `fade_in_ms`／`fade_out_ms`，匯出剪映草稿時自動裁切至短片結尾（含 `hold_ms`），避免草稿被 3 分鐘配樂拖長。

## 8. 系列模板 `series/<id>.yaml`

```yaml
id: ebc-ai-story
version: 1
canvas: { width: 1080, height: 1920, fps: 30 }
target_ms: 40000
pacing:
  default: standard                # 比同事現行稍快一點，不要超快
  presets:
    fast:     { avg_shot_ms: 1800, max_shot_ms: 2800 }
    standard: { avg_shot_ms: 2200, max_shot_ms: 3500 }
    relaxed:  { avg_shot_ms: 2800, max_shot_ms: 4500 } # ≈ 同事現行
overlays:
  logo: { file: assets/ebc_ai_logo.png, capcut: { scale: 2.0, x: -2200, y: 1400 } }
source_masks:
  burned_sub:  { detect: auto, fallback: { y: 0.80, h: 0.12 }, treatment: blur }
  burned_logo: { detect: off,  fallback: { x: 0.78, y: 0.02, w: 0.20, h: 0.10 }, treatment: none } # 選配
captions:
  font: 思源黑體 Bold
  size_capcut: 15
  bold: true
  style_preset: 1
  scale_range: [1.04, 1.35]
  position_capcut: { x: 0, y: -1260 }
  bubble_style: { font: 思源中宋, size_capcut: 10, stroke: 9, align: vertical_center }
end_card: { file: null, duration_ms: 0 }
audio:
  narration_lufs: -16
  bgm_duck_db: -10
```

## 9. 剪映草稿 `capcut_draft`（主要交付物）

- 以從同事真實草稿抽出的**骨架範本**（`templates/capcut/<版本>/`，含 `draft_content.json` 與 `draft_meta_info.json`）為底，寫入 `<剪映草稿目錄>/<專案名>-ShortsStudio-v<N>/`。
- **關鍵轉換規則**（經 `P0-07` 實測定案）：
  1. **微秒整數與影格邊界對齊**：所有毫秒時間換算為微秒整數（`µs`），並嚴格對齊畫布 `fps` 影格整數倍，杜絕段落接縫 1 格黑屏。
  2. **段落 `shots[]` 自動展開為相鄰無縫 `segment`**：當一段 `V1` 段落含有多顆不同位移或不同 `layout`（`fill` vs `fit_blur`）的內部鏡頭時，匯出器自動在母帶原切點展開為剪映主軌上緊密相接的多個 `segment`，每顆鏡頭獨立套用 `clip.scale`、`clip.transform` 與 `canvases` 模糊背景，避免關鍵影格線性插值造成跨鏡滑動。
  3. **燒入字幕遮罩（`fx.sub_blur`）——剪映免費版零 VIP 鐵則（ADR-0010）**：
     剪映免費版禁止對模糊特效直接套特效遮罩（`video_effects.enable_mask` 必須為 `false`，否則觸發付費功能阻擋匯出！）。匯出器一律採用同事實測免費版做法：**在疊加視訊軌複製同段影片片段 → 套用基礎免費模糊特效（`enable_mask: false`）→ 對該疊加影片片段本身掛載 `common_mask` 影片蒙版遮罩**。外部補拍素材（`sub_blur: "off"`）區段不產生此疊加段。
  4. **半放大補底版面（`layout: "fit_blur"`）——廢除 `scale = 1.0` 與 `canvas_blur`（ADR-0010）**：
     寬景或雙人鏡頭**不使用 `scale = 1.0` 原比例小圖置中**，改以**底軌滿版放大（`scale ≥ 3.16`）套基礎免費模糊特效 ＋ 上層主畫面半放大置中（預設 `scale ≈ 2.0`，即 `fit_zoom ≈ 0.63`）**雙軌實作，確保在**剪映免費版舊版 6.0 與最新版 10.0** 皆零 VIP 鎖且畫面夠大清晰。
  5. **雙版本相容（6.0 ＋ 9.x/10.0）與獨立台標軌**：同時寫入根目錄 `draft_content.json` + `draft_meta_info.json`（供舊版 6.0 讀取）與 `Timelines/<id>/draft_content.json`（供 9.x/10.0 讀取）；系列台標置於最上層獨立軌，一鍵開關即可輸出「有台標／無台標」兩版。
- 寫入前偵測剪映版本；不支援時明確提示並提供 SRT＋備案 mp4。

## 10. 操作與事件（Command Bus & `events.jsonl`）

- **時間軸操作（細粒度 op）**：`insert`、`remove`、`move`、`trim`、`slip`、`split_clip`、`replace_src`、`set_layout`、`set_crop`、`set_fx`、`set_pacing`、`pick_candidate`、`propose_clip`、`accept_proposal`、`reject_proposal`、`set_lock`、`link`／`unlink`、`set_selection`（不升版本）、`batch`。
- **口白操作（整段快照防輸入法卡頓）**：前端中文輸入法 `compositionend` 後以整段快照 `save_narration(beats, base_version)` 或字幕微調 `update_caption_text(line_id, caption_text)` 寫入；AI 建議走 `propose_narration`（寫入 `proposal` 紅筆欄位）與 `resolve_narration_proposal`。
- **`events.jsonl`**：只附加（append-only），記錄時間、使用者、來源（`ai`｜`user`｜`system`）、op、前後摘要、**候選選擇之選中與未選標籤快照**；口白在同事確認完成步驟 ① 時自動比對「AI 初擬稿 vs 定稿」寫入乾淨的句子修改範例對。

## 11. 外部素材與「一鍵補鏡工作包」（ADR-0006 ＋ ADR-0010）

- 素材記錄 `origin: ai_generated` ＋ `provenance`（工具、提示詞、產生者、對應 `request_id`）。
- **補鏡工作包（Missing-Shot Pack）**：解決剪輯師最花時間的「拉原片截圖＋寫提示詞」步驟：
  - 自動以 `ffmpeg` 擷取該缺鏡段落前後鄰近鏡頭或同角色代表幀 PNG，存至專案 `exports/missing_shots/<request_id>/ref_01.png`…（記錄於 `reference_frames` 相對路徑陣列）；
  - 自動產生 `suggested_prompt`：`image_prompt`（供 **GPT／Gemini** 搭配參考截圖生 9:16 圖）與 `veo_lite_prompt`（供 **Google Flow `Veo 3.1-Lite [Lower Priority]`** 免點數圖生影）。

## 12. 版本與遷移

每種持久化產出物 Schema 有整數版本；P1 首版正式交付後，任何欄位變動皆須提供 `core/migrations/<type>/v1_to_v2.py` 自動遷移與舊檔樣本測試。
