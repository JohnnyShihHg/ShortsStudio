# 05 分鏡偏好學習

## 1. 三層知識，SKILL.md 不自我改寫

| 層 | 內容 | 誰寫 | 存放 |
|---|---|---|---|
| ① 操作方法 | 工具怎麼用、流程規矩 | 人 | `plugin/skills/shorts-studio-operator/` |
| ② 剪輯心法 | 結構、節奏、品管 | 人（依節目切換） | `plugin/skills/short-structure-*/`、`edit-qc/` |
| ③ 學到的偏好 | 偏好的分鏡種類、各段長度… | 操作紀錄統計 ＋ 人確認 | `preferences.json`，經 `get_preferences` 讀取 |

不讓 AI 改寫 SKILL.md：會悄悄偏移、無法追溯、難以回退。偏好存成結構化資料，每條有證據、信心值、可撤銷。

## 2. 分類法（偏好學習的基礎）

`taxonomies/<program>.yaml`，欄位全部是固定選項，可依節目擴充（有版本）：

```yaml
id: kwt
version: 1
fields:
  speaker:   { values: [主持人, 來賓, 旁白, 無], source: diarization }
  framing:   { values: [特寫, 中景, 全景, 雙人, 多人], source: vlm }
  content:   { values: [棚內談話, 資料畫面, 圖卡字卡, 反應鏡頭, 地圖圖表], source: vlm }
  gaze:      { values: [看鏡頭, 看來賓, 低頭看稿, 側臉], source: vlm }
  energy:    { values: [高, 中, 低], source: audio }
  utterance: { values: [金句, 提問, 數據, 結論, 轉折, 鋪陳], source: llm_transcript }
slots: [hook, setup, evidence, turn, payoff, cta]
```

## 3. 學習訊號

| 訊號 | 例子 | 權重 |
|---|---|---|
| 明確說出 | 「以後開頭都用來賓特寫講金句」 | 確認後直接生效 |
| 候選卡選擇 | 5 張中選了 A，沒選 B–E（兩兩比較） | 強 |
| 替換 | 把「低頭看稿」換成「看鏡頭」 | 強 |
| 鎖定 | 鎖住某顆 | 中 |
| 刪除 | 刪掉圖卡鏡頭 | 中 |
| 修剪 | 開場總被剪到 2.6 秒左右 | 學長度 |
| 出片 | 成品整體組成，存成範例 | 弱 |

事件寫入 `events.jsonl` 時附上**標籤快照**，換素材也能沿用：

```json
{"ts":"2026-12-30T19:40:02","by":"user","op":"pick_candidate","slot":"hook",
 "chosen":{"framing":"特寫","gaze":"看鏡頭","utterance":"金句","energy":"高"},
 "rejected":[{"content":"資料畫面"},{"framing":"中景","gaze":"低頭看稿"}],
 "project":"prj_20261230_ab12","program":"kwt","user":"editor01"}
```

## 4. 統計（程式算，不交給 LLM）

每個「位置 × 標籤值」計算扣除素材出現率後的選中率：

$$\text{lift}(s,f)=\frac{P(\text{選中}\mid s,f)}{P(\text{出現在候選}\mid s,f)}$$

- 先驗 Beta(2,2)；時間衰減半衰期 30 天（可設定）。
- 升級門檻（可設定）：樣本 ≥ 6、lift ≥ 1.5、跨 ≥ 2 個專案 → 「待確認」。
- 長度偏好：各位置修剪後長度的中位數與四分位距。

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

範圍：`global` → `program` → `speaker` → `project`。
優先：範圍窄 > 範圍寬；明確 > 統計；新 > 舊。只在單集說的話預設存 `project`。
個人偏好存使用者資料夾；節目層偏好可匯出／匯入（P4 共用同步）。

```json
{
  "schema": "preferences.v1",
  "rules": [
    { "id": "p_hook_cu", "scope": "program:kwt", "slot": "hook",
      "prefer": {"framing":"特寫","utterance":"金句","gaze":"看鏡頭"},
      "avoid": {"content":"資料畫面"}, "weight": 0.8,
      "status": "confirmed", "source": "implicit",
      "evidence": {"n": 11, "lift": 2.3, "projects": 4}, "updated": "2026-12-30" },
    { "id": "p_hook_len", "scope": "global", "slot": "hook",
      "duration_ms": {"median": 2600, "iqr": [2300, 2900]}, "status": "confirmed" }
  ]
}
```

## 7. 生效方式

1. **排序（主要）**：`search/scorers/preference.py` 是可插拔評分器；總分 = 語意 0.5 ＋ 偏好 0.3 ＋ 品質 0.2（權重可設定）。
2. **提示**：`get_preferences(slot)` 回傳精簡文字，AI 寫選片理由時引用規則 ID。
3. **評估**：P2-07 用歷史專案重播，追蹤「同事最終選擇落在前 5 名候選」的比例。
