# 02 流程引擎（為「流程會改」而設計）

剪輯流程一定會改：可能多一道主管審核、選圖改成 AI 先挑、加字幕校對、換成 60 秒版本、換節目。
所以流程**不寫在程式裡**，而是：

> **流程 ＝ 由「階段」組成的設定檔；階段之間只透過「產出物」交接。**

## 1. 三個概念

| 概念 | 說明 | 例子 |
|---|---|---|
| **產出物（artifact）** | 有型別、有 JSON Schema、有版本的資料 | `script`、`outline`、`media_index`、`storyboard`、`timeline`、`render_output`、`qc_report` |
| **階段（stage）** | 吃某些產出物、產出某些產出物的一個步驟；有負責人類型、UI 畫面、可用工具、關卡 | `outline`、`storyboard`、`select_arrange`、`render` |
| **流程（workflow）** | 階段的組合與參數 | `workflows/kwt-short-v1.yaml` |

## 2. 主流程 v1 設定

```yaml
# workflows/kwt-short-v1.yaml
id: kwt-short-v1
name: 關鍵時刻 45 秒短片 v1
schema: 1
params:
  target_ms: 45000
  tolerance_ms: 500
  aspect: "9:16"            # Q1 已決定：直式
  taxonomy: kwt             # taxonomies/kwt.yaml
  structure_skill: short-structure-45s
background:
  - stage: ingest           # 母帶與外部素材一匯入就在背景跑（外部素材入口見 ADR-0006）
stages:
  - id: outline
    stage: outline          # 對應 stages/outline/manifest.yaml
    owner: human            # human | ai | human_with_ai | system
    gate: approve           # 完成需人按「確認」
  - id: storyboard
    stage: storyboard
    owner: ai
    gate: review            # AI 完成後停下給人看，可退回
    params: { candidates_per_card: 5 }
  - id: select_arrange
    stage: select_arrange
    owner: human_with_ai
    gate: approve
  - id: render
    stage: render
    owner: system
    params: { post_steps: [] }   # 之後可加 kwt-promo、kwt-mask
```

## 3. 階段宣告（manifest）

```yaml
# engine/shorts_studio/stages/storyboard/manifest.yaml
id: storyboard
version: 1
inputs:  [outline, media_index]
optional_inputs: [preferences]
outputs: [storyboard]
owner_kinds: [ai, human_with_ai, human]   # 這個階段允許的負責人類型
view: storyboard_review                   # UI 畫面 id
tools:                                    # 這個階段開放給 AI 的工具
  - get_outline
  - search_shots
  - inspect_frames
  - write_storyboard
  - allocate_durations
skills: [storyboard-breakdown]
params_schema: { candidates_per_card: { type: integer, default: 5 } }
```

## 4. 狀態機與「過期」傳遞

每個階段狀態：`pending → active → (review) → done`，可 `reopen`。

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

- 上游重開並產生新版本 → 下游自動標 `stale`，**不自動覆蓋**；由人決定「重跑」或「保留」。
- 重跑時，下游被人鎖定（`locked`）的內容要盡量保留，對不上的列成衝突清單讓人處理。

## 5. 工具隨階段開放

MCP 伺服器依「目前作用中的階段」組合可用工具（共通工具如 `sync`、`get_project` 永遠可用）。
好處：AI 在選圖階段不會誤呼叫重寫分鏡的工具；新增階段時，工具跟著 manifest 一起註冊。

## 6. 常見流程變更怎麼做

| 需求 | 做法 | 需寫程式？ |
|---|---|---|
| 改成 60 秒 | 改 `params.target_ms`，換 `structure_skill` | 否 |
| 選圖改成 AI 先挑、人只審 | `select_arrange.owner: ai` → `gate: review` | 否（階段已支援 ai） |
| 加主管審核 | 加一個 `stage: approval`（通用審核階段） | 否（P1 提供通用審核階段） |
| 加字幕校對 | 新增 `stages/subtitle_review/` | 是，但只寫一個階段 |
| 出片後加 promo | `render.params.post_steps: [kwt-promo]` | 只寫後製步驟外掛 |
| 新的素材來源（Veo API、公司素材庫） | 新增一個匯入器（importer） | 只寫匯入器 |
| 新節目 | 新 workflow ＋ 新 taxonomy ＋ 新 structure skill | 否 |

## 7. 版本相容

- workflow 與 manifest 都有 `version`；專案記錄建立時用的 workflow 版本。
- 開啟舊專案時：若 workflow 有新版，提示「沿用舊流程」或「升級」（升級需 migration）。
