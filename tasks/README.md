# 任務清單說明

## 檔案

| 檔案 | 階段 |
|---|---|
| [P0-foundation.md](P0-foundation.md) | 基礎、關鍵風險拆彈（剪映草稿／CLI OAuth／雙緩衝播片）與 Schema 收斂 |
| [P1-core-plugin.md](P1-core-plugin.md) | 核心引擎＋獨立桌面 MVP（兼相容 MCP 外掛，按垂直切片推進） |
| [P2-preference-quality.md](P2-preference-quality.md) | 偏好學習＋品質與歷史資料量化評估 |
| [P4-team-extension.md](P4-team-extension.md) | **優先於 P3**：團隊化擴充、本地即時粗剪配音＋網頁 TTS 提示詞包 |
| [P3-standalone-app.md](P3-standalone-app.md) | **放最後**：主動副導紅筆提醒、內部自動更新與 CLI＋MCP 回歸測試（`P3-01` 暫緩） |

> 執行順序（2026-12-31 調整）：`P0 → P1（含 P1-16/P1-17）→ P2 → P4（優先處理）→ P3（放最後；P3-01 暫緩）`。目前專案統一走官方 CLI 訂閱模式，不導入企業／付費 API。

## 任務格式

```markdown
### P1-02 標題
- 狀態：todo | doing | blocked | done
- 依賴：P1-01
- 估時：3 天
- 參考：docs/03-data-model.md §7
- 目標：一句話
- 產出：檔案或功能
- 驗收：
  - [ ] 可檢驗的條件
- 備註：
```

## 規則

- 一次只做一個任務（`doing` 最多一個）。
- `blocked` 要寫原因（通常是〔待決定 Qn〕或外部資源）。
- 任務太大（> 5 天）時先拆成子任務 `P1-09a`、`P1-09b`，寫進同一檔案。
- 新發現的工作：加在該階段檔案最後的「新增任務」區，標上發現日期，不要直接插隊。
