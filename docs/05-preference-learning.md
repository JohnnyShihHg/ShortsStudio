# 05 偏好學習（口白風格＋選鏡偏好）

## 1. 三層知識，SKILL.md 不自我改寫

| 層 | 內容 | 誰寫 | 存放 |
|---|---|---|---|
| ① 操作方法 | 工具怎麼用、流程規矩 | 人 | `plugin/skills/shorts-studio-operator/` |
| ② 製作心法 | 口白寫法、選鏡原則、品管 | 人（依系列切換） | `plugin/skills/story-narration/`、`shot-picking/`、`edit-qc/` |
| ③ 學到的偏好 | 偏好的鏡頭種類、版面、長度、口白用語 | 操作紀錄統計＋人確認 | `preferences.json`，經 `get_preferences` 讀取 |

不讓 AI 改寫 SKILL.md：會悄悄偏移、無法追溯、難以回退。偏好存成結構化資料，每條有證據、信心值、可撤銷。

## 2. 分類法（`taxonomies/ai-story.yaml`）

```yaml
id: ai-story
version: 1
fields:
  framing:   { values: [大特寫, 特寫, 中景, 全景, 空景, 主觀視角], source: vlm }
  subject:   { values: [單人, 雙人, 群體, 物件, 場景], source: vlm }
  emotion:   { values: [恐怖, 緊張, 悲傷, 溫馨, 搞笑, 平靜], source: vlm }
  character: { values: dynamic, source: vlm_with_script }   # 依劇本角色表：阿翰、小寬…
  motion:    { values: [靜止, 推鏡, 搖鏡, 動作], source: video_analysis }
  layout_difficulty: { values: [置中, 偏邊, 雙人分開, 寬景], source: subject_boxes }
  style:     { values: [動畫, 寫實], source: vlm }
roles: [hook, setup, rising, twist, cliffhanger]
```

## 3. 學習訊號

| 訊號 | 例子 | 學什麼 |
|---|---|---|
| 明確說出 | 「開頭都用最恐怖的特寫」 | 確認後直接生效 |
| 候選卡選擇 | 5 張中選了 A，沒選 B–E | 選鏡偏好（兩兩比較） |
| 換鏡頭 | 把「全景」換成「特寫」 | 選鏡偏好 |
| 改版面 | 雙人鏡頭從 `fill` 改 `fit_blur` | 版面偏好 |
| 調裁切 | 主體框外的偏移 | 裁切習慣 |
| 鎖定／刪除 | 鎖住或刪掉某顆 | 認可／淘汰 |
| **改口白** | AI 寫「我那天接到一張單」→ 改成「那天深夜 我接到一單」 | 口白用語與節奏（存成「修改前→後」範例） |
| **歷史資料** | 過去的口白 txt、剪映草稿 | 初始偏好（冷啟動） |

事件寫入 `events.jsonl` 時附上標籤快照：

```json
{"ts":"2026-12-30T19:40:02","by":"user","op":"pick_candidate","role":"hook",
 "chosen":{"framing":"大特寫","emotion":"恐怖","subject":"物件"},
 "rejected":[{"framing":"全景","emotion":"平靜"},{"framing":"中景","subject":"雙人"}],
 "project":"prj_20261230_ab12","series":"ebc-ai-story","user":"editor01"}
```

## 4. 統計（程式算，不交給 LLM）

每個「位置 × 標籤值」計算扣除素材出現率後的選中率：

$$\text{lift}(r,f)=\frac{P(\text{選中}\mid r,f)}{P(\text{出現在候選}\mid r,f)}$$

- 先驗 Beta(2,2)；時間衰減半衰期 30 天（可設定）。
- 升級門檻：樣本 ≥ 6、lift ≥ 1.5、跨 ≥ 2 個專案 → 「待確認」。
- 長度／版面偏好：各位置的鏡頭長度中位數、`fit_blur` 使用比例。
- 口白：不做統計，存「修改前→後」範例對（最近 20 組），由 `get_preferences(scope="narration")` 提供給 AI 參考。

## 5. 生命週期

```mermaid
stateDiagram-v2
  [*] --> 觀察中: 事件累積
  觀察中 --> 待確認: 過門檻
  待確認 --> 已確認: 使用者同意
  待確認 --> 觀察中: 拒絕（冷卻 14 天）
  [*] --> 已確認: 明確說出並確認
  已確認 --> 淘汰: 近期常被違反 / 使用者撤銷
```

## 6. 範圍與優先

範圍：`global` → `series`（AI 說故事）→ `creator`（創作者，例如動畫風 vs 寫實風）→ `project`。
優先：範圍窄 > 寬；明確 > 統計；新 > 舊。只在單集說的話預設存 `project`。

## 7. 生效方式

1. **排序**：`search/scorers/preference.py` 可插拔評分器；總分 = 語意 0.5 ＋ 偏好 0.3 ＋ 品質 0.2（可設定）。
2. **提示**：`get_preferences` 回傳精簡規則與口白範例，AI 寫理由時引用規則 ID。
3. **評估**：用歷史 Short 重播——AI 口白 vs 同事口白、AI 選鏡 vs 同事草稿實際用的鏡頭（P2-07）。
