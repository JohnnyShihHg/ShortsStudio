# P1 核心引擎＋外掛 MVP（約 5 週）

目標：主流程四階段（同事拆主軸 → AI 拆分鏡 → 同事選圖排列 → 出片）在 Antigravity 外掛模式端到端可用，且能安裝到別台電腦。

建議順序：A 核心 → B 媒體 → C 流程與階段 → D MCP 與 UI → E 打包與實測。A、B 可平行。

---

## A. 核心

### P1-01 專案存取與媒體根目錄
- 狀態：todo
- 依賴：P0-05
- 估時：2 天
- 參考：docs/03 §1–2、docs/01 §5
- 目標：建立／開啟／鎖定專案；產出物版本化存取；母帶路徑可跨電腦解析。
- 產出：`core/project.py`、`core/artifacts.py`、`core/settings.py`（使用者設定與媒體根目錄對應）
- 驗收：
  - [ ] 建立專案 → 關閉 → 把資料夾搬到別的路徑 → 重新開啟正常
  - [ ] 媒體根目錄改對應到另一個路徑後，母帶仍能由 fingerprint 確認並開啟
  - [ ] 同一專案第二個引擎實例開啟時得到唯讀或明確錯誤
  - [ ] 產出物提交後不可變，`project.json` 指向目前版本

### P1-02 Command Bus 與事件紀錄
- 狀態：todo
- 依賴：P1-01
- 估時：3 天
- 參考：docs/03 §7、ADR-0004
- 目標：所有修改的唯一入口。
- 產出：`core/commands/`（op 定義、驗證、套用、交易、復原／重做）、`core/events.py`
- 驗收：
  - [ ] 支援 docs/03 §7 全部 op；`batch` 可一次復原
  - [ ] `base_version` 落後回傳 `version_conflict` 與差異
  - [ ] AI 來源修改 `locked` 片段被拒；人改過的片段被 AI 覆蓋時回傳標註
  - [ ] 每次修改寫入 `events.jsonl`，含來源、階段、前後摘要、標籤快照欄位（P1 標籤可為空）
  - [ ] 1000 次隨機 op 的屬性測試：復原到底等於初始狀態

### P1-03 流程引擎
- 狀態：todo
- 依賴：P1-01
- 估時：3 天
- 參考：docs/02 全文、ADR-0003
- 目標：讀 workflow 與 stage manifest，管理階段狀態。
- 產出：`workflow/engine.py`、`workflow/registry.py`、`workflows/kwt-short-v1.yaml`、通用 `stages/approval/`
- 驗收：
  - [ ] 依 manifest 檢查輸入產出物就緒才能進入階段
  - [ ] 狀態機與「過期」傳遞符合 docs/02 §4
  - [ ] 依目前作用中階段回傳可用工具清單
  - [ ] 只改 yaml 即可：插入 approval 階段、把 select_arrange 改為 owner=ai（以測試證明）
  - [ ] workflow 版本不符時給出升級提示

### P1-04 背景工作佇列與硬體偵測
- 狀態：todo
- 依賴：P0-03
- 估時：1.5 天
- 參考：docs/06 §4
- 產出：`core/jobs.py`（進度、取消、錯誤保存）、`hw/`、`doctor` 指令
- 驗收：
  - [ ] 工作在背景執行，`job_status` 可查進度；引擎重啟後未完成工作標為失敗可重跑
  - [ ] 偵測結果寫入 `hw.json`；無 GPU 時自動退回 CPU／x264
  - [ ] `doctor` 輸出 docs/06 §5 全部項目

---

## B. 媒體

### P1-05 素材索引（ingest 階段）
- 狀態：todo
- 依賴：P1-04、P0-04
- 估時：4 天
- 參考：docs/03 §4
- 目標：母帶 → 代理檔、逐字稿（每字時間）、靜音段、鏡頭切分、縮圖拼貼 → `media_index`。
- 產出：`media/{proxy,asr,vad,scenes,sheets}.py`、`stages/ingest/`、`search/index.py`（SQLite＋全文搜尋）
- 驗收：
  - [ ] 1 小時母帶在開發機 ≤ 15 分鐘完成（記錄各步驟耗時）
  - [ ] 代理檔 540p、GOP 0.5 秒，瀏覽器跳轉流暢
  - [ ] 以腳本當辨識提示詞
  - [ ] 合成測試素材的場景切換與靜音段偵測符合預期 JSON
  - [ ] 每個步驟可單獨重跑；中斷後可續跑
- 備註：〔待決定 Q3〕若含外部圖片素材庫，另開 P1-05b 匯入。

### P1-06 腳本對齊與搜尋排序框架
- 狀態：todo
- 依賴：P1-05
- 估時：2 天
- 參考：docs/05 §7
- 產出：`media/align.py`（腳本句 → 逐字稿範圍）、`search/` 可插拔評分器（文字符合、品質；偏好評分器 P1 先回 0）
- 驗收：
  - [ ] 對齊結果存入索引，可用腳本行號查到時間範圍
  - [ ] `search_shots` 回傳分數與理由；新增評分器只需註冊一個類別
  - [ ] 評分權重可由設定調整

### P1-07 出片引擎與基本品管
- 狀態：todo
- 依賴：P1-04
- 估時：4 天
- 參考：docs/03 §6、docs/06 §4
- 目標：時間軸 → ffmpeg 出片，用原始母帶。
- 產出：`media/render.py`（時間軸編譯為 ffmpeg 指令）、`media/qc.py`、`stages/render/`
- 驗收：
  - [ ] 支援 A／V1／V2 軌、`follow`、裁切（〔待決定 Q1〕9:16 時：先做固定中心／手動框，人臉追蹤列 P1-07b）
  - [ ] 接點吸附字邊界，無爆音（短淡入淡出）
  - [ ] 編碼器自動選擇與退路
  - [ ] 品管：總長、黑幀、音量（LUFS）、靜止過長；輸出 `qc_report`
  - [ ] 快速預覽出片（低解析）與正式出片兩種模式
  - [ ] `post_steps` 外掛介面（P1 為空，P4 接既有工具）

---

## C. 流程各階段

### P1-08 主軸階段（outline，同事操作）
- 狀態：blocked
- 依賴：P1-03
- 估時：2 天
- 目標：匯入同事拆好的腳本主軸，或在 UI 中編輯。
- 產出：`stages/outline/`（匯入轉換器介面＋第一個轉換器）、工具 `get_script`、`get_outline`、`update_outline`、`suggest_outline`
- 驗收：
  - [ ] 匯入同事現有格式並轉成 `outline.v1`
  - [ ] 轉換器可插拔（新格式只加一個轉換器）
  - [ ] 人按確認才完成（gate=approve）
- 備註：blocked：〔待決定 Q2〕現有格式。

### P1-09 分鏡階段（storyboard，AI）
- 狀態：todo
- 依賴：P1-06、P1-03
- 估時：3 天
- 參考：docs/03 §5、docs/04 §3
- 產出：`stages/storyboard/`、工具 `write_storyboard`、`allocate_durations`、`inspect_frames`；skill `storyboard-breakdown`、`short-structure-45s`
- 驗收：
  - [ ] `allocate_durations` 以程式分配秒數，總長落在 target ± tolerance，切點吸附字邊界／換氣點
  - [ ] 每張分鏡卡附 k 個候選與理由
  - [ ] 在 Antigravity 中用 skill 從測試專案產出完整分鏡（附對話紀錄）
  - [ ] 上游主軸改版後，分鏡標為過期且可重跑

### P1-10 選圖排列階段（select_arrange，同事＋AI）
- 狀態：todo
- 依賴：P1-09、P1-02
- 估時：3 天
- 參考：docs/04 §3–5
- 產出：`stages/select_arrange/`（分鏡 → 初始時間軸、全部編輯工具、`fit_duration`、`show_candidates`、`undo`）
- 驗收：
  - [ ] `fit_duration` 只調整未鎖定片段
  - [ ] 每個工具回傳 docs/04 §1 固定格式，含「上次之後使用者的修改」
  - [ ] 選擇候選會記錄 `pick_candidate` 事件（含未選的候選）

---

## D. MCP 與 UI

### P1-11 MCP 伺服器
- 狀態：todo
- 依賴：P1-03、P1-02
- 估時：2 天
- 參考：docs/04
- 產出：`mcp/server.py`（官方 Python SDK、stdio）、依階段 manifest 註冊工具、錯誤模型、`sync`、`open_studio`、UI 專用工具、影音伺服器（本機、token）
- 驗收：
  - [ ] 在 Antigravity 中可列出並呼叫工具；切換階段後工具清單改變
  - [ ] 錯誤 `version_conflict`、`locked`、`stage_not_active` 有一致格式
  - [ ] 影音伺服器只接受本機與正確 token

### P1-12 MCP App 外殼與 HostBridge
- 狀態：todo
- 依賴：P0-02、P1-11
- 估時：2 天
- 參考：docs/01 §2
- 產出：`ui/bridge/{types.ts,extapps.ts}`、畫面路由（依目前階段）、主題（host style 變數）、單一 HTML 建置
- 驗收：
  - [ ] UI 只依賴 `HostBridge` 介面（以 lint 規則或測試保證不直接 import ext-apps）
  - [ ] 依 `capabilities()` 隱藏不支援的按鈕
  - [ ] 每次操作立即存到伺服器，UI 無本地狀態也能重建

### P1-13 選圖排列畫面
- 狀態：todo
- 依賴：P1-12、P1-10
- 估時：5 天
- 產出：`ui/views/select-arrange/`：分鏡卡列＋候選格、時間軸（拖拉排序、裁切把手、鎖定）、預覽播放器（依時間軸跳播代理檔）
- 驗收：
  - [ ] 點候選即替換；拖拉排序；裁切；鎖定
  - [ ] 選取與修改透過 `attachContext` 出現在下一則訊息
  - [ ] 「換一顆」等快捷按鈕經 `sendMessage` 送出
  - [ ] AI 呼叫 `open_studio(focus)` 時畫面跳轉並播放
  - [ ] 時間軸顯示總長與違規提示

### P1-14 主軸與分鏡審閱畫面
- 狀態：todo
- 依賴：P1-12、P1-08、P1-09
- 估時：2 天
- 產出：`ui/views/outline/`、`ui/views/storyboard-review/`、出片畫面（進度、品管報告、開啟成品）
- 驗收：
  - [ ] 主軸可編輯段落與重點；確認後進入下一階段
  - [ ] 分鏡卡可看理由、退回指定卡請 AI 重做

### P1-15 外掛 Skills
- 狀態：todo
- 依賴：P1-11
- 估時：1 天
- 參考：docs/04 §6
- 產出：`plugin/skills/shorts-studio-operator/SKILL.md` 等
- 驗收：
  - [ ] 在 Antigravity 中，AI 每輪先 `sync`、用編號溝通、遇到 `locked` 不重試
  - [ ] 以 5 個腳本化情境手動測試並記錄結果

---

## E. 打包與實測

### P1-16 安裝檔 v0（Inno Setup）
- 狀態：todo
- 依賴：P0-03、P1-11、P1-12
- 估時：3 天
- 參考：docs/06
- 產出：`installer/build.ps1`、`installer/shorts-studio.iss`、外掛註冊、首次啟動模型下載與離線模型包
- 驗收：
  - [ ] 在另一台（或 Windows Sandbox）沒有開發環境的電腦安裝後，`doctor` 全綠
  - [ ] 安裝後 Antigravity 自動出現外掛與側欄入口
  - [ ] 解除安裝會移除程式但保留使用者資料與專案
  - [ ] 覆蓋安裝新版本不影響既有專案

### P1-17 端到端測試與實戰試用
- 狀態：blocked
- 依賴：P1-13、P1-14、P1-16
- 估時：3 天
- 目標：達成 P1 → P2 關卡。
- 產出：`tests/e2e/`（合成素材全流程自動測試）、`docs/trials/P1-trial.md`（試用紀錄與問題清單）
- 驗收：
  - [ ] 自動 E2E：建專案 → 索引 → 匯入主軸 → 分鏡 → 選圖（模擬 op）→ 出片 → 品管通過
  - [ ] 兩位同事、兩台電腦，各完成 3 支真實短片；記錄耗時與命中率
- 備註：blocked：〔待決定 Q4〕真實樣本與試用同事。

## 新增任務

（開發中發現的工作加在這裡）
