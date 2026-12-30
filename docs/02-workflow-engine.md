# 02 流程引擎（為「流程會改」而設計）

流程一定會改：可能多一道主管審核、改成同事先寫口白、直接串 TTS、換成 60 秒、換系列。
所以流程**不寫在程式裡**：

> **流程 ＝ 由「階段」組成的設定檔；階段之間只透過「產出物」交接；節目外觀由「系列模板」決定。**

## 1. 四個概念

| 概念 | 說明 | 例子 |
|---|---|---|
| **產出物（artifact）** | 有型別、有 JSON Schema、有版本的資料 | `script`、`media_index`、`narration`、`voiceover`、`timeline`、`capcut_draft`、`render_output`、`captions`、`qc_report` |
| **階段（stage）** | 吃某些產出物、產出某些產出物；有負責人類型、UI 畫面、可用工具、按鈕、關卡 | `ingest`、`narrate`、`voice`、`storyboard`、`arrange`、`deliver` |
| **流程（workflow）** | 階段的組合與參數 | `workflows/ai-story-short-v1.yaml` |
| **系列模板（series）** | 台標、字幕樣式、遮罩、結尾卡、預設長度 | `series/ebc-ai-story.yaml` |

## 2. 主流程設定

```yaml
# workflows/ai-story-short-v1.yaml
id: ai-story-short-v1
name: AI 說故事 Short（口白驅動）v1
schema: 1
series: ebc-ai-story
params:
  target_ms: 40000
  tolerance_ms: 3000            # 口白配音長度不可精準控制，容許範圍較寬
  taxonomy: ai-story
  narration_skill: story-narration
  pacing: standard            # 節奏：standard（預設，比同事現行稍快：可見鏡頭平均約 2.2 秒）｜fast（約 1.8 秒）｜relaxed（約同事現行 2.8 秒）
background:
  - stage: ingest               # 匯入長片即在背景跑
stages:
  - id: narrate                 # ① 寫口白
    stage: narrate
    owner: human_with_ai        # AI 先擬，同事修改
    gate: approve
  - id: voice                   # ② 配音與對齊
    stage: voice
    owner: human                # 同事匯入 TTS MP3（之後可改 owner: system 直接串 TTS）
    gate: none                  # 對齊完成自動往下
  - id: storyboard              # ③ AI 依口白挑鏡頭、排時間軸
    stage: storyboard
    owner: ai
    gate: none
  - id: arrange                 # ④ 同事調整
    stage: arrange
    owner: human_with_ai
    gate: approve
  - id: deliver                 # ⑤ 交付
    stage: deliver
    owner: system
    params:
      outputs: [capcut_draft, srt]   # 備案：[video_9x16, srt]
      post_steps: []
```

次要流程（同一引擎，不同設定）：`workflows/ai-story-short-original-audio-v1.yaml`——不配新口白，直接重切原片台詞（`narrate` 改為「挑原片台詞」、無 `voice`）。P2 視需要實作。

## 3. 階段宣告（manifest）

```yaml
# engine/shorts_studio/stages/narrate/manifest.yaml
id: narrate
version: 1
inputs:  [media_index]
optional_inputs: [script, preferences]
outputs: [narration]
owner_kinds: [human_with_ai, ai, human]
view: narration_editor
tools: [get_script, get_story_lines, search_shots, inspect_frames, propose_narration, update_narration, estimate_narration_duration]
skills: [story-narration]
buttons:                          # 按鈕優先 UI：按鈕 → 預設指令
  - { id: draft,     label: "AI 擬口白",   prompt: "依 story-narration 規則，從劇本擬一版 Short 口白" }
  - { id: new_hook,  label: "換個開頭",     prompt: "保留後段，重寫前 3 句開頭，要更有懸念" }
  - { id: shorter,   label: "再短一點",     prompt: "刪減到估計長度落在目標內，保留結尾懸念" }
  - { id: variants,  label: "給我三種版本", prompt: "給三種不同切入角度的口白版本，各附一句說明" }
```

按鈕在外掛模式下透過 `sendMessage` 把 `prompt` 送給 AI；獨立模式直接交給自家 AI 迴圈。沒有 AI 也能手動編輯。

## 4. 狀態機與「過期」傳遞

```mermaid
stateDiagram-v2
  [*] --> pending
  pending --> active: 輸入產出物都就緒
  active --> review: 負責人提交（gate=review/approve）
  review --> done: 核可
  review --> active: 退回
  active --> done: gate=none
  done --> active: reopen
  done --> stale: 上游產出物有新版本
  stale --> active: 重新處理（保留已鎖定內容）
```

- 例：時間軸排好後同事改了第 7 句口白並重新配音 → `voice`、`storyboard`、`arrange` 標過期；重跑時只重排受影響的句子，**已鎖定的鏡頭保留**。

## 5. 工具隨階段開放

MCP 伺服器依目前作用中的階段組合可用工具（`sync`、`get_project` 等共通工具永遠可用），避免 AI 在調整階段誤呼叫重寫口白的工具。

## 6. 常見流程變更怎麼做

| 需求 | 做法 | 要寫程式？ |
|---|---|---|
| 改成 60 秒 | 改 `params.target_ms` 或系列模板 | 否 |
| 同事自己寫口白，AI 只排片 | `narrate.owner: human` | 否 |
| 初版時間軸也要人先看 | `storyboard.gate: review` | 否 |
| 加主管審核 | 插入通用 `stage: approval` | 否 |
| 換系列（台標、字幕樣式） | 新的 `series/*.yaml` | 否 |
| 直接串 TTS 服務 | `voice.owner: system` ＋ TTS 轉接器 | 只寫轉接器 |
| 不配口白、重切原片台詞 | 改用 original-audio 流程 | 寫一個「挑原片台詞」階段 |
| 只要 mp4 不要剪映草稿 | `deliver.params.outputs: [video_9x16, srt]` | 否 |
| 新素材來源（Veo API、素材庫） | 新增匯入器 | 只寫匯入器 |

## 7. 版本相容

- workflow、manifest、系列模板都有 `version`；專案記錄建立時的版本。
- 開啟舊專案時若有新版，提示「沿用」或「升級」（升級需 migration）。
