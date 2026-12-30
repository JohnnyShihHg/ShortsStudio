# P0-04 歷史資料集清單與盤點報告

- 日期：2026-12-30
- 狀態：完成
- 產出：`scripts/build-dataset.ps1`、`scripts/build_dataset.py`、`dataset/manifest.json`（本機快取於 `dataset/cache/`，已列入 `.gitignore`）

## 1. 掃描方式與唯讀保證

- 以 `scripts/build-dataset.ps1` 包裝 `scripts/build_dataset.py`，僅呼叫唯讀檔案系統 API（`os.scandir`、`os.stat`、`open(..., "rb")`、`shutil.copy2` 單向複製至本機 `dataset/cache/`）。
- **嚴禁寫入、搬動或刪除共用資料夾任何檔案**；**不複製任何 `.mp4/.mov/.mp3/.wav` 影音檔**，單檔快取上限 5 MB（本次快取：`settings=1, drafts=82, case_docs=10`）。
- `dataset/manifest.json` 內所有路徑一律存為相對於邏輯根目錄 `share_ai_story`（即【東森AI說故事】）的正斜線相對路徑；草稿 `referenced_media_hints` 亦已去識別化（不含伺服器 IP、個人資料夾或本機帳號名稱）。
- 本報告不引用同事劇本、口白或字幕內文。

## 2. 整體統計

| 項目 | 數量 |
|---|---|
| 索引案例總數 | 10（涵蓋任務必列 7 集 ＋ 3 集附加案例） |
| `YT影片-已上架/` 長片檔數 | 43 |
| 含無台標母帶（`master_clean`） | 6 |
| 含有台標母帶（`master_logo`） | 7 |
| 含未加密剪映草稿（`capcut_draft_dir`） | 5（全部 `draft_content.json` 皆為明文 JSON） |
| 含 AutoSub SRT／字幕檔 | 3 |
| 含已輸出 Short 成品 mp4 | 7 |

## 3. 案例完整對照表

> 欄位若在 `share_ai_story` 根目錄下無對應檔案則標 `null`（詳見 `dataset/manifest.json` 的 `notes`）。

| 案例 ID | 片名 | 狀態 | 無台標母帶 | 有台標母帶 | 劇本 docx | Short 口白 txt | 配音 MP3 | SRT | 剪映草稿（CapCut 版本／畫布） | Short 成品 | 補鏡素材 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| `waisong-ghost-order` | 外送鬼訂單 | 已上架 | `null`\* | ✅ 606 MB | ✅ | ✅ (1) | 單檔 (1) | ✅ | ✅ 9.9.0→10.0.0／1080×1920 | ✅ (3) | ✅ (5 檔) |
| `sky-no-fluke` | 天空無僥倖 | 已上架 | ✅ 698 MB | ✅ 700 MB | ✅ | ✅ (2) | 多檔分句 (2)＋配樂 | `null` | ✅ 9.2.0→9.3.0／1080×1350 | ✅ (4) | ✅ (4 支 Veo) |
| `sanguo-shadow` | 三國暗影錄 | 已上架 | `null`\*\* | ✅ 1.04 GB | ✅ | ✅ (3) | 單檔 (1) | `null` | ✅ 9.7.1→9.8.0／1080×1920 | ✅ (5) | ✅ (2 支 8s) |
| `scars-bloom` | 傷痕開成花 | 已上架 | ✅ 821 MB | `null` | ✅ | `null` | `null` | ✅ (txt) | `null` | ✅ (3) | `null` |
| `laurel-myth` | 月桂樹神話 | 已上架 | ✅ 613 MB | ✅ 668 MB (.mov) | `null` | ✅ (2) | `null` | `null` | ✅ 9.3.0→9.4.0／1080×1920 | `null` | `null` |
| `turpin-case` | 特平案 | 已上架 | ✅ 555 MB | `null` | `null` | ✅ (1) | `null` | `null` | `null` | ✅ (3) | `null` |
| `tianping-judgment` | **亡靈書審判（天秤之下）** | **排播中（待做 Short）** | ✅ 1.33 GB | ✅ 1.08 GB | ✅ | ✅ (4 份草稿/0-byte) | `null`† | ✅ (.srt＋.ass) | **`null`** | **`null`** | ✅ (2 張參考圖) |
| `rose-tower` | 玫瑰塔之春 | 粗剪中 | `null` | `null` | `null` | ✅ (2) | `null` | `null` | ✅ 9.9.0／1920×1080 | `null` | `null` |
| `folk-taboos` | 民俗禁忌譚 | 已上架 | `null` | ✅ 596 MB | ✅ | ✅ (1) | `null` | `null` | `null` | ✅ (1) | `null` |
| `flying-underwear-rap` | 飛天內褲 RAP | 已上架 | ✅ 581 MB | ✅ 608 MB | ✅ | ✅ (1) | `null` | `null` | `null` | ✅ (3) | `null` |

- `\*` **外送鬼訂單**：草稿內原引用 `share_ai_story/YT影片-排播/` 下的無台標長片，目前該檔已不在排播目錄中。
- `\*\*` **三國暗影錄**：草稿引用之無台標長片位於另一共用目錄（`12F音樂圖片區`），不在 `share_ai_story` 根目錄下。
- `†` **亡靈書審判**：目錄內的 `亡靈書審判AI-逐字稿.MP3`（18.27 MB）為**長片音檔**，並非 Short TTS 配音，故 `voiceover_mp3` 標記為 `null`、`longform_audio_mp3` 另列。

## 4. 《亡靈書審判（天秤之下：死者之書的審判）》專節

| 項目 | 狀態 | 相對路徑（`share_ai_story`）與規格 |
|---|---|---|
| 無台標長片母帶 | ✅ 已完成 | `YT影片-排播/亡靈書審判AI/(新)天秤之下：死者之書的審判-鐘梓銘.mp4`（1,430,440,952 bytes，1920×1080，H.264/AAC，30 fps，761.31 秒） |
| 有台標長片母帶 | ✅ 已完成 | `YT影片-排播/亡靈書審判AI/亡靈書審判AI-LOGO.mp4`（1,160,456,314 bytes） |
| 劇本 docx | ✅ 已就緒 | `YT影片-排播/亡靈書審判AI/天秤之下：死者之書(旁白逐字).docx`（23,758 bytes，141 段；`01 腳本/亡靈書審判AI/` 另有同大小複本） |
| 既有 AutoSub SRT／ASS | ✅ 已就緒 | `YT影片-排播/亡靈書審判AI/(新)天秤之下：死者之書的審判-鐘梓銘_subtitled.srt`（2,165 bytes）與 `.ass`（5,062 bytes），為針對 `亡靈書審判AI-shorts.txt` 摘錄對齊的長片時間碼（非全片逐字字幕） |
| Short 口白／腳本草稿 | ⚠️ 草稿階段 | 2026-12-28 建立 `亡靈書審判AI-shorts.txt`、`亡靈書審判AI-shorts-旁白.txt`、`亡靈書審判AI-shorts-腳本.txt`（約 1 分 26 秒版本）；2026-12-30 建立 `亡靈書審判AI-shorts-02-旁白.txt`（**0 bytes**） |
| Short TTS 配音 MP3 | ❌ 尚未產出 | `null`（`亡靈書審判AI-逐字稿.MP3` 為長片旁白音檔） |
| Short 剪映草稿 | ❌ 尚未建立 | `null`（`YT影片-排播/` 與 `01 腳本/` 下皆無 `draft_content.json`） |
| Short 成品 mp4 | ❌ 尚未產出 | `[]` |

> 結論：《天秤之下》的無台標長片、劇本 docx 與部分關鍵時間碼 SRT 皆已齊備，且尚未完成 Short 剪映草稿與 TTS 配音，非常適合作為 **`P0-10a` 紙上試做包**與後續 **P1 首支真實案例**。

## 5. 共用設定與關鍵發現

1. **剪映版本分佈**：歷史草稿涵蓋 CapCut Desktop **9.2.0 → 10.0.0**（`new_version` 183.0.0 → 197.0.0），全部 `draft_content.json` 皆為未加密 JSON（即使部分資料夾內含 `crypto_key_store.dat`）。
2. **字幕樣式設定檔**：`YT影片-排播/Shorts-設定.txt` 定義主字幕（思源黑體粗、14–16t、粗體、樣式一、縮放 104–135、X:0 Y:-1260）與泡泡音（思源中宋、10t、線條 9、直式置中），以及預設草稿根目錄。
3. **配音模式差異**：實測同時存在**單檔整段 MP3**（外送鬼訂單、三國暗影錄）與**多檔分句 MP3**（天空無僥倖），印證 ADR-0009 要求 `voiceover.v1` 同時支援兩種匯入模式的設計正確。
4. **歸檔位移現象**：外送鬼訂單草稿仍指向 `YT影片-排播/`，顯示檔案會從排播移至已上架目錄，印證 `docs/03` 採用 `size + head64k + tail64k` 指紋自動重定位的必要性。
5. **素材完整性提醒**：《天秤之下》的既有 SRT 只覆蓋摘錄片段（01:00–01:22、02:45–02:57、04:36–05:09、05:29–06:07、10:20–10:27），`P0-10a` 須配合 `vendor/ffmpeg` 抽樣擷取關鍵影格縮圖確認實際畫面。
