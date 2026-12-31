# P0-07a / P0-07c 剪映草稿逆向解析、骨架範本與免費版零 VIP 測試草稿報告

- 日期：2026-12-30（P0-07a）／2026-12-31（P0-07c 免費版零 VIP 修正）
- 狀態：P0-07c 完成（待 `P0-07b` 於同事免費版電腦實機開啟驗證）
- 產出：`templates/capcut/cc-9.9/`、`spikes/capcut/{parser,generator,verify_spike}.py`、`engine/tests/test_capcut_spike.py`、`spikes/capcut/out/ShortsStudio-Test-v1/`（不進 git）

## 1. 解析對象與環境摘要

從 `dataset/cache/`（唯讀複製）完整解析 4 份真實歷史草稿（含任務必驗 3 份）：

| 案例 | CapCut 版本（建立 → 最後修改） | `new_version` | 畫布 / fps | 時長 | 軌道數 | 根/Timeline 同步 | 主軌縫隙 | 模糊遮罩 | 關鍵影格段數 |
|---|---|---|---|---|---|---|---|---|---|
| 外送鬼訂單 | `9.9.0 → 10.0.0` | `197.0.0` | 1080×1920 / 30 | 102.00 s | 4 | ✅ 完全一致 | 0 | 無（初版） | 1 |
| 三國暗影錄 | `9.7.1 → 9.8.0` | `193.0.0` | 1080×1920 / 30 | 76.90 s | 6 | ✅ 完全一致 | 0 | ✅ 鏡面遮罩 | 3 |
| 天空無僥倖 | `9.2.0 → 9.3.0` | `183.0.0` | 1080×1350 / 30 | 37.13 s | 5 | ✅ 完全一致 | 0 | ✅ 鏡面遮罩 | 0 |
| 月桂樹神話 | `9.3.0 → 9.4.0` | `185.0.0` | 1080×1920 / 30 | 669.10 s | 2 | ✅ 完全一致 | 0 | ✅ 線性遮罩 | 0 |

- 產品類型：國際版 **CapCut Desktop**（`app_id: 359289`, `app_source: "cc"`, `version: 360000`）。
- 加密狀態：**全部 `draft_content.json` 皆為未加密明文 UTF-8 JSON**（儘管 `三國暗影錄` 與 `天空無僥倖` 目錄內存有 `crypto_key_store.dat`）。
- 預設草稿目錄：`C:\Users\<user>\AppData\Local\CapCut\User Data\Projects\com.lveditor.draft\`。

## 2. 關鍵結構與幾何公式定案

### 2.1 微秒（`µs`）影格對齊與無縫規則
- CapCut 時間單位為整數微秒（`µs`）。30 fps 下相鄰幀長為 `33333, 33333, 33334 µs` 循環。
- 公式：`frame_to_us(frame, fps=30) = (frame * 1_000_000) // fps`，段長以 `frame_to_us(end_frame) - frame_to_us(start_frame)` 計算，確保所有相鄰段落滿足 `seg[i+1].target_timerange.start == seg[i].target_timerange.start + seg[i].target_timerange.duration`。
- 4 份真實草稿主軌全數通過 0 縫隙、全數對齊 30 fps 影格網格。

### 2.2 縮放與位移座標公式（1920×1080 母帶 → 1080×1920 畫布）
- 16:9 寬度貼齊 9:16 畫布時：`clip.scale = 1.0`。
- 高度滿版填滿基準：`S_fill = (16/9)² = 256/81 ≈ 3.1604938`（實測外送 `3.166`、三國 `3.148–3.159`）。
- 給定正規化裁切中心 `(cx, cy)`（`0..1`）與 `zoom >= 1.0`：
  - `scale = (src_ar / canvas_ar) * zoom`
  - 有效水平夾限：`half_w = min(0.5, 0.5 / scale)`，`cx ∈ [half_w, 1 - half_w]`（當 `zoom = 1.0` 時為 `[81/512, 431/512] ≈ [0.1582, 0.8418]`）
  - `transform.x = -2.0 * scale * (cx - 0.5)`（左移為正、右移為負）
  - `transform.y = 2.0 * zoom * (cy - 0.5)`（上移為正、下移為負；實測 `Shorts-設定.txt` 字幕 `Y = -1260` 對應 `-1260 / 1920 = -0.65625` 完全精確）

### 2.3 段落內跨鏡位移：切分 `segment` vs 關鍵影格
- 歷史草稿**以切分成相鄰 `segment`（各自靜態 `scale/transform`）為主**（如外送 `seg[4..6]`、三國 `seg[6..8]`）；少數片段使用 `common_keyframes`（`KFTypePositionX/Y/ScaleX`，其 `time_offset` 為**來源母帶微秒時間**，用於慢推或拉鏡）。
- **結論（對齊 `docs/03 §7 & §9`）**：引擎匯出 `crop.mode = "shots"` 時，一律在母帶切點展開為**主軌上緊密相接的多個獨立 `segment`**，杜絕關鍵影格線性插值造成的跨鏡滑動。

### 2.4 `fit_blur`（16:9 原比例置中＋模糊背景）
觀察到兩種可行做法：
1. **原生 `canvas_blur`**：主軌 `scale: 1.0`，於 `materials.canvases` 將 `type` 設為 `"canvas_blur"`、`blur: 0.5`（註：歷史草稿多設為 `canvas_color`）。
2. **雙軌模糊底（月桂樹神話實測）**：底軌放大（`scale >= 3.16`）掛載 `video_effects` 模糊（`7399464929830423813`），上層疊加軌 `scale: 1.0` 放清晰原比例畫面。
- 目前產生器預設輸出較輕量的 **原生 `canvas_blur`**，待 `P0-07b` 實機確認渲染效果（若未生效可立即切換雙軌模式）。

### 2.5 燒入字幕模糊帶（`fx.sub_blur`）實際結構
`三國暗影錄`、`天空無僥倖`、`月桂樹神話` 三份草稿皆採一致模式：
- 在疊加軌（`type: "video", flag: 2`）放置同段影片副本，並於 `extra_material_refs` 同時掛載：
  1. `materials.video_effects`：`effect_id = "7399464929830423813"`、`resource_id = "7399464929830423813"`、`name = "模糊"`、`adjust_params = [{"name": "effects_adjust_blur", "value": 0.5}]`、`enable_mask = true`
  2. `materials.common_mask`：`resource_id = "7374021024985125377"`、`name = "鏡面"`、`resource_type = "mirror"`、`config = {width: 0.5, height: 0.14~0.28, centerX: 0.0, centerY: -0.78~-0.86, feather: 0.15~0.25, invert: false}`（月桂另有用 `線性` `7374020197990011409`）。
- 外部補拍素材（`sub_blur: false`）則不生成該疊加段。

### 2.6 字幕、音訊、台標軌與路徑格式
- **字幕（`materials.texts`）**：內層 `content` 為 JSON 字串，含 `text` 與 `styles`（色碼 RGB 0–1、粗體、描邊寬度 `0.08`、字級 `14–16`）；`transform.y = -0.65625`、`scale ≈ 1.15`（對齊 `Shorts-設定.txt`）。
- **音訊（`materials.audios`）**：口白與配樂皆設 `type: "extract_music"`、`category_name: "local"`；淡入／淡出透過 `materials.audio_fades`（單位 `µs`）掛載於 `extra_material_refs`。產生器自動將過長配樂裁切至草稿總長。
- **獨立台標軌**：最頂層獨立 `video` 軌（`flag: 2, attribute: 4`），素材 `type: "photo"` 覆蓋全長，方便同事一鍵開關輸出「有台標／無台標」兩版。
- **路徑格式**：支援正斜線 UNC（`//server/share/...`）、正斜線本機路徑，以及跨機免斷鏈佔位符 `##_draftpath_placeholder_0E685133-18CE-45ED-8CB8-2904A212EC80_##/Resources/...`。

## 3. 伴隨檔結構與 UUID / 時間戳關聯

| 檔案 | 角色與關聯 |
|---|---|
| `draft_content.json`（及 `.bak`） | 主時間軸資料；`id` 為 **`timeline_id`** |
| `Timelines/<timeline_id>/draft_content.json` | 必須與根目錄 `draft_content.json` **位元組完全一致** |
| `Timelines/project.json` | `main_timeline_id` 必須等於 `timeline_id`；獨立 `id`（`tl_proj_id`） |
| `timeline_layout.json` | `dockItems[0].timelineIds` 須包含 `timeline_id` |
| `draft_meta_info.json` | 獨立 `draft_id`（不同於 `timeline_id`）、`draft_name`、`draft_fold_path`、`draft_root_path`、`tm_duration`（`µs` 須等於 `draft_content.duration`）、`draft_materials[type=0].value` 登記素材 |
| `draft_settings` | INI 格式，存秒級 `draft_create_time` / `draft_last_edit_time` |
| `draft_virtual_store.json` / `draft_biz_config.json` / `performance_opt_info.json` | 空結構伴隨檔 |
| `crypto_key_store.dat` | 僅出現於 9.2–9.8 部分歷史草稿；9.9/10.0 草稿無此檔亦正常讀取 |

## 4. 骨架範本與本機測試草稿自檢結果

- **去識別化稽查**：`templates/capcut/cc-9.9/`（9 檔＋README）通過 `check_template_deidentified`，零個人路徑、零裝置 ID、零劇本文字殘留。
- **測試草稿產出**：`spikes/capcut/out/ShortsStudio-Test-v1/`（`--embed-media`，素材置於 `Resources/media/` 以 placeholder 引用，總長 12.0 s = 360 幀）：
  - `Track 0`（V1 主軌）：3 段無縫相接（`0–4s fill cx=0.50`、`4–8s fit_blur canvas_blur`、`8–12s fill cx=0.70`）
  - `Track 1`（模糊遮罩疊加軌）：3 段對應 `模糊` 特效＋`鏡面` 遮罩
  - `Track 2`（字幕軌）：3 句 `Shorts-設定` 樣式字幕
  - `Track 3`（A1 口白）：12.0 s 合成語音
  - `Track 4`（A2 配樂）：30.0 s 測試配樂自動裁切為 **12.0 s** 並加 **1.5 s** 淡出
  - `Track 5`（獨立台標軌）：覆蓋全長 12.0 s 測試紅標 PNG
- **反向解析與無縫自檢**：`parser.py --verify --require-features` **全數通過**（`timeline_copy_synced: true`、`main_track_gaps: []`、`misaligned_segments: []`、`dangling_refs: []`、`audio_overflows: []`）。

## 5. 明天 `P0-07b` 實機驗證步驟（交由使用者帶去同事電腦）

1. 將整個資料夾 `C:\ShortsStudio\spikes\capcut\out\ShortsStudio-Test-v1\` 複製到同事電腦：
   `C:\Users\<使用者帳號>\AppData\Local\CapCut\User Data\Projects\com.lveditor.draft\ShortsStudio-Test-v1\`
2. 打開 CapCut Desktop（並記錄右上角／「關於」的精確版本號 → 回填 `Q17`）。
3. 檢查首頁是否出現 `ShortsStudio-Test-v1` 草稿，點開後逐項確認：
   - [ ] 3 段主軌片段無黑格跳接、無遺失媒體提示（`##_draftpath_placeholder_` 可正常解析）
   - [ ] 第 2 段 `fit_blur` 上下是否出現模糊背景（若僅黑邊，改採雙軌模式）
   - [ ] 3 段下方是否正確套用「模糊＋鏡面遮罩」（確認同事機快取有 `7399464929830423813` 與 `7374021024985125377`）
   - [ ] 3 句中文字幕位置與描邊正常、A2 配樂尾段有 1.5s 淡出、台標軌可一鍵隱藏／顯示

---

## 6. `P0-07c` 剪映免費版（6.0～10.0）零 VIP 與半放大雙軌修正（2026-12-31）

依 `ADR-0010` 剪輯同事訪談回饋，於 `P0-07c` 對 `templates/capcut/cc-9.9/snippets.json` 與 `spikes/capcut/{generator,parser,verify_spike}.py` 進行四項硬性修正並以 TDD 驗證通過：

1. **零 VIP 特效鎖（`enable_mask: false`）**：
   - 修正 `templates/capcut/cc-9.9/snippets.json` 預設 `blur_video_effect.enable_mask = false`，並在 `generator.py` 強制所有 `materials.video_effects[]` 皆設 `enable_mask = false`。
   - 燒入字幕模糊遮罩改為：**`sub_blur_overlay` 疊加軌複製同段影片 ＋ 基礎免費模糊特效（`7399464929830423813`, `enable_mask: false`）＋ 片段級 `common_mask`（`7374021024985125377` 鏡面蒙版）**，不觸發免費版付費特效蒙版鎖。
2. **廢除 `scale = 1.0` 與 `canvas_blur`，改為半放大雙軌（`fit_blur`）**：
   - **軌道順序硬性固定**：
     - `tracks[0]`（`flag: 0` 主軌）：維持 100% 無縫相接；`fill` 段放裁切放大畫面（`scale >= 3.16049`），`fit_blur` 段放**滿版放大背景（`scale >= 3.16049` ＋ 免費模糊特效 `enable_mask: false`、無 `common_mask`、`volume = 0.0`）**。
     - `tracks[1]`（`fit_blur_fg`, `flag: 2`，緊接於 `tracks[0]` 上方）：僅放 `fit_blur` 的**半放大置中主畫面（預設 `scale = 2.0`，可調範圍 `1.6–2.4`、`transform = (0, 0)`）**。
     - `tracks[2]`（`sub_blur_overlay`, `flag: 2`，位於前兩軌上方）：`scale` 與 `transform` 對齊當段前景（`fill` 對齊 `>= 3.16049` 並用 `centerY: -0.78, height: 0.18`；`fit_blur` 對齊 `fit_scale ≈ 2.0` 並依比例設 `centerY ≈ -0.4936, height: 0.14`）。
3. **動態 `draft_meta_info.json` 路徑與雙代同步**：
   - `draft_root_path` 與 `draft_fold_path` 改依輸出目錄解析結果動態填入（移除 `<user>` 假路徑）；根目錄 `draft_content.json` 與 `Timelines/<id>/draft_content.json` 維持位元組完全一致。
4. **驗證器與 TDD 測試補強**：
   - `parser.py` `verify_draft()` 新增強制斷言：拒絕任何 `video_effects.enable_mask == True`、拒絕任何 `canvas_blur`、拒絕 9:16 畫布內出現 `16:9` 影片 `scale == 1.0`，並檢查軌道順序與動態路徑。
   - 新增 `engine/tests/test_capcut_spike.py`（4 項測試，涵蓋預設零 VIP、雙軌順序、`fit_scale` 可調與 `--verify` 反向拒絕測試）並重新產出 `spikes/capcut/out/ShortsStudio-Test-v1/` 驗證全綠。
