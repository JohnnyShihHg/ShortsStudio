# 05 偏好學習（口白風格＋選鏡偏好）

## 1. 三層知識，SKILL.md 不自我改寫

| 層 | 內容 | 誰寫 | 存放 |
|---|---|---|---|
| ① 操作方法 | 工具怎麼用、紅筆提案規矩 | 人 | `plugin/skills/shorts-studio-operator/` |
| ② 製作心法 | 口白寫法、段落選鏡原則、品管 | 人（依系列切換） | `plugin/skills/story-narration/`、`shot-picking/`、`edit-qc/` |
| ③ 學到的偏好 | 偏好的鏡頭種類、版面、長度、口白用語 | 操作紀錄統計＋人確認 | `preferences.json`，經 `get_preferences` 讀取 |

不讓 AI 改寫 `SKILL.md`：會悄悄偏移、無法追溯、難以回退。偏好存成結構化資料，每條有證據、信心值、可一鍵撤銷。

## 2. 分類法（`taxonomies/ai-story.yaml`）

> **跨模組一致性規範**：資料庫（`shots.sqlite`）、Schema（`project.v1`、`timeline.v1`、`preferences.v1`）與統計引擎內部一律儲存**英文穩定 ID**，UI 呈現時再對照 `labels_zh` 顯示繁體中文，避免中英文混用導致匹配失效。

```yaml
id: ai-story
version: 1
fields:
  framing:
    source: vlm
    values:
      extreme_closeup: 大特寫
      closeup: 特寫
      medium: 中景
      wide: 全景
      scenery: 空景
      pov: 主觀視角
  subject:
    source: vlm
    values:
      single: 單人
      two_person: 雙人
      group: 群體
      object: 物件
      environment: 場景
  emotion:
    source: vlm
    values:
      horror: 恐怖
      tense: 緊張
      sad: 悲傷
      warm: 溫馨
      funny: 搞笑
      calm: 平靜
  character:
    source: vlm_with_script
    values: dynamic                   # 依劇本角色表動態產生
  motion:
    source: video_analysis
    values:
      static: 靜止
      push: 推鏡
      pan: 搖鏡
      action: 動作
  layout_difficulty:
    source: subject_boxes
    values:
      centered: 置中
      off_center: 偏邊
      two_split: 雙人分開
      wide_scene: 寬景
  style:
    source: vlm
    values:
      anime: 動畫
      photoreal: 寫實
      other: 其他
roles: [hook, setup, rising, twist, cliffhanger]
```

## 3. 學習訊號

| 訊號 | 例子 | 學什麼 |
|---|---|---|
| 明確說出 | 「開頭都用最恐怖的特寫」 | 確認後直接生效 |
| 候選清單選擇 | `candidates[]` 5 段中選了 A，未選 B–E | 選鏡偏好（具備完整選中與未選分母） |
| 換段落／接受或拒絕紅筆 | 把 `wide` 換成 `closeup`、或拒絕 AI 紅筆換鏡 | 選鏡偏好 |
| 改版面（含內部單鏡 `shot_id`） | 雙人鏡頭從 `fill` 改 `fit_blur` | 版面偏好 |
| 調裁切（含內部單鏡 `shot_id`） | 主體框外的水平偏移習慣 | 裁切習慣 |
| 鎖定／刪除 | 鎖住或刪掉某段 | 認可／淘汰 |
| **口白定稿對照** | 比對「AI 初擬稿 → 同事完成步驟 ① 定稿」（排除打字過程半成品錯字） | 口白用語與短句節奏（存成乾淨的「修改前→後」範例對） |
| **歷史資料** | 過去的口白 txt、剪映草稿 | 初始偏好（冷啟動） |

事件寫入 `events.jsonl` 時附上英文穩定標籤快照：

```json
{"ts":"2026-12-30T19:40:02","by":"user","op":"pick_candidate","role":"hook",
 "chosen":{"framing":"extreme_closeup","emotion":"horror","subject":"object"},
 "rejected":[{"framing":"wide","emotion":"calm"},{"framing":"medium","subject":"two_person"}],
 "project":"prj_20261230_ab12","series":"ebc-ai-story","user":"editor01"}
```

## 4. 統計（程式算，不交給 LLM）

每個「位置 `role` × 標籤值 `f`」計算扣除候選出現率後的選中提升率：

$$\text{lift}(r,f)=\frac{P(\text{選中}\mid r,f)}{P(\text{出現在候選}\mid r,f)}$$

- 先驗 Beta(2,2)；時間衰減半衰期 30 天（可設定）。
- 升級門檻：樣本 ≥ 6、lift ≥ 1.5、跨 ≥ 2 個專案 → 「待確認」。
- 長度／版面偏好：各位置的段落與內部鏡頭長度中位數、`fit_blur` 使用比例。
- 口白：不做統計，存定稿抽取的「修改前→後」範例對（最近 20 組），由 `get_preferences(scope="narration")` 提供給 AI 參考。

## 5. 生命週期

```mermaid
stateDiagram-v2
  [*] --> observing: 事件累積
  observing --> pending_confirmation: 過門檻
  pending_confirmation --> confirmed: 使用者同意
  pending_confirmation --> observing: 拒絕（冷卻 14 天）
  [*] --> confirmed: 明確說出並確認
  confirmed --> retired: 近期常被違反 / 使用者撤銷
```

## 6. 範圍與優先

範圍：`global` → `series`（AI 說故事）→ `creator`（創作者／畫風，例如 `anime` vs `photoreal`）→ `project`。
優先：範圍窄 > 寬；明確 > 統計；新 > 舊。只在單集說的話預設存 `project`。

## 7. 生效方式

1. **排序**：`search/scorers/preference.py` 可插拔評分器；總分 = 語意 0.5 ＋ 偏好 0.3 ＋ 品質 0.2（可設定）。
2. **提示**：`get_preferences` 回傳白話規則與口白範例，AI 寫紅筆理由時引用規則 ID。
3. **評估**：用歷史 Short 重播——AI 口白 vs 同事口白、AI 選鏡 vs 同事草稿實際用的段落（P2-07）。
