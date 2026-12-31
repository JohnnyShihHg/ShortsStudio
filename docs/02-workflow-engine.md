# 02 輕量流程協調、系列模板與過期追蹤

> 依 [ADR-0009](adr/0009-standalone-cli-oauth-slim-workflow.md) 瘦身修訂：**保留真彈性（系列模板 YAML、快捷動詞提示詞設定、產出物因果版本 `based_on` 過期追蹤）**，移除會造成開工阻塞、跨步查詢失明與 Prompt Cache 失效的重型 DAG 簽核狀態機與動態工具隱藏。

## 1. 核心設計哲學：四個自由分頁 ＋ 三份因果產出物

剪輯工作台不是單向公文簽核系統，而是**四個隨時可來回切換的工作分頁**，背後對應有明確因果依賴的版本化產出物：

```mermaid
flowchart LR
  BG["背景非阻塞索引 (ingest)：單次讀母帶產 540p 代理檔 + 鏡頭切點 + 既有 SRT / 底部差異 OCR"]
  S1["① 剪輯腳本 (narrate)：模式 A 原片濃縮 ｜ 模式 B 重寫旁白 (45-180s)"]
  S2["② 配音對齊 (voice)：模式 B 匯入 MiniMax TTS 單/多檔 MP3（模式 A 自動跳過）"]
  AUTO["確定性初排 build_timeline (<1s 程式自動算)"]
  S3["③ 粗剪預覽與剪接 (arrange) → timeline/working (含一鍵補鏡截圖+Flow 提示詞包)"]
  S4["④ 交付 (deliver) → 剪映免費版 6.0+ 草稿 + 9:16 mp4 + SRT"]

  S1 -- "模式 A：直接沿用原片聲音+配樂" --> AUTO
  S1 -- "模式 B：需新配音" --> S2 --> AUTO
  AUTO --> S3 --> S4
  BG -. "劇本/既有 SRT 0 秒供腳本；代理檔與切點供初排與預覽" .-> S1
  BG -.-> AUTO
```

### 解決的三大流程卡點
1. **0 秒開工、不鎖死等待 `media_index`**：只要選好長片並找到 `劇本.docx`（或既有長片 `.srt`），同事立刻就能在「① 口白」擬稿與修改；背景同時轉 540p 代理檔與切鏡頭，互不阻塞。
2. **步驟 ② → ③ 確定性無縫銜接**：同事在「② 配音」拖入單檔或多檔分句 MP3 完成強制對齊後，**由 Python 引擎確定性程式立刻執行 `build_timeline()`（< 1 秒）**，依劇本段落對照、節奏（`pacing`）與預設裁切排好初版時間軸並切入「③ 剪接」，不卡在等待 AI 多輪對話。AI 的看圖選鏡與微調以非阻塞的「副導紅筆提案」疊加其上。
3. **自由切分頁、工具不隱藏**：同事在「③ 剪接」隨時可點回「① 口白」查看或複製配音文字、點回「② 配音」重聽；`ToolRegistry` 中的所有工具固定全數註冊（保留 LLM Prompt Cache，且讓 AI 在剪接時仍可呼叫 `get_script` 查長片劇本），僅在寫入型工具內部檢查前置資料是否就緒。

## 2. 過期（Stale）偵測與兩級文字修改

每個下游產出物都記錄 `based_on`（例如 `voiceover/v2` 記錄 `based_on.narration = "narration/v3"`，`timeline` 記錄 `based_on.voiceover = "voiceover/v2"`）：

| 使用者動作 | 是否觸發下游過期？ | 系統行為 |
|---|---|---|
| **僅改字幕顯示文字**（在步驟 ② 或 ③ 修正同音錯字「他→她」、刪標點、長句拆兩行短字幕，配音不重錄） | **否** | 直接更新字幕顯示文字覆寫與時間切點，不打回步驟 ①，不影響已排好的畫面段落 |
| **改台詞內容並需重配音**（在步驟 ① 增刪改句子或重排順序，產生新版 `narration/v4`） | **是**（`voiceover` 與 `timeline` 標示「有新版口白待同步」） | 頂部步驟列以朱紅點提示；匯入新配音對齊後，局部重跑受影響句子的段落，**所有 `locked: true` 與使用者手動指定過的段落原封不動保留** |
| **切換節奏預設**（`快 / 標準 / 緩`） | 否（直接重算未鎖定段） | `set_pacing(fast\|standard\|relaxed)` 重新切分未鎖定段落的可見鏡頭上限，保留 `locked: true` 段落 |

## 3. 設定檔化的「真彈性」範圍

真正會隨節目系列、集數長度與話術微調的項目，全部抽成設定檔，免改程式碼：

1. **系列模板 `series/<id>.yaml`**（詳見 [03-data-model.md](03-data-model.md) §8）：
   - 畫布規格（`1080×1920`、`30fps`）、目標長度（`target_ms: 40000`、`tolerance_ms: 3000`）
   - 節奏預設（`fast` / `standard` 預設可見鏡頭平均 2.2 秒 / `relaxed` 約同事現行 2.8 秒）
   - 台標素材與剪映座標、原片燒入字幕（及選配原片台標）遮罩預設、剪映字幕樣式、結尾卡、口白與配樂響度壓低（ducking）參數。
2. **流程預設與快捷動詞設定 `workflows/ai-story-short-v1.yaml`**：
   - 綁定系列模板、分鏡分類法（`taxonomy: ai-story`）、預設交付項目（`[capcut_draft, srt]`）以及各步驟畫面的**快捷動詞提示詞**：

```yaml
id: ai-story-short-v1
name: AI 說故事 Short（口白驅動）v1
schema: 1
series: ebc-ai-story
params:
  target_ms: 55000                # 預設 45–60 秒精華區間
  max_ms: 180000                  # YouTube Shorts 上限 180 秒（超過提示拆 EP1 / EP2）
  tolerance_ms: 10000
  taxonomy: ai-story
  narration_skill: story-narration
  pacing: standard
  outputs: [capcut_draft, video_9x16, srt]
buttons:
  narrate:
    - { id: draft,    label: "擬初稿",     prompt: "依 story-narration 規則，從劇本擬一版 Short 口白提案" }
    - { id: new_hook, label: "換個開頭",   prompt: "保留後段，重寫前 3 句開頭紅筆提案，要更有懸念" }
    - { id: shorter,  label: "再短一點",   prompt: "刪減到估計長度落在目標內，保留結尾懸念，以紅筆提案呈現" }
    - { id: variants, label: "三種切入角", prompt: "給三種不同切入角度的口白版本，各附一句白話說明" }
  arrange:
    - { id: refine,   label: "副導巡一遍", prompt: "檢查目前時間軸有沒有畫面跟口白搭不上或主體被切到的段落，提出紅筆換鏡建議" }
    - { id: alt_shot, label: "讓它再找找", prompt: "針對目前選取的段落，再找 3 段更有張力的候選畫面" }
```

3. **次要流程預留（P2 選配）**：`original-audio`（不配新口白、重切原片台詞與音畫分離 J/L-cut）保留於 `timeline.v1` 的 `A3` 軌與 `links` 結構中，待同事確認有實際需求再實作對應分頁模式。
