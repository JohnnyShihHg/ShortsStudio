# P1 核心引擎＋外掛 MVP（約 6 週）

目標：「口白 → 配音對齊 → 自動排片 → 調整 → 剪映草稿」在 Antigravity 外掛模式端到端可用；同事能在自己電腦上用按鈕完成；安裝檔可裝到別台電腦。

建議順序：A 核心 → B 媒體索引 → C 各階段 → D 交付 → E MCP 與 UI → F 外部素材 → G 打包與試用。A、B 可平行。

---

## A. 核心

### P1-01 專案存取與媒體根目錄
- 狀態：todo
- 依賴：P0-05
- 估時：2 天
- 參考：docs/03 §1–2、docs/01 §5
- 產出：`core/project.py`、`core/artifacts.py`、`core/settings.py`
- 驗收：
  - [ ] 建立／開啟／搬移專案資料夾後重新開啟正常
  - [ ] 媒體根目錄對應（含 UNC 路徑 `\\10.3.19.234\...`）；換對應後以 fingerprint 確認同一檔案
  - [ ] 長片、劇本只讀取不複製；同一專案第二個實例唯讀
  - [ ] 產出物提交後不可變

### P1-02 Command Bus 與事件紀錄
- 狀態：todo
- 依賴：P1-01
- 估時：3 天
- 參考：docs/03 §10、ADR-0004
- 產出：`core/commands/`、`core/events.py`
- 驗收：
  - [ ] 支援時間軸 op 與口白 op；`batch` 一次復原
  - [ ] `base_version` 落後 → `version_conflict`；AI 改鎖定內容被拒；覆蓋人改過的內容會標註
  - [ ] 每次修改寫入 `events.jsonl`（含口白修改前後文字、標籤快照欄位）
  - [ ] 隨機 op 屬性測試：復原到底等於初始狀態

### P1-03 流程引擎與系列模板
- 狀態：todo
- 依賴：P1-01
- 估時：3 天
- 參考：docs/02、docs/03 §8、ADR-0003
- 產出：`workflow/`、`workflows/ai-story-short-v1.yaml`、`series/ebc-ai-story.yaml`、通用 `stages/approval/`、manifest 的 `buttons` 支援
- 驗收：
  - [ ] 狀態機與過期傳遞符合 docs/02 §4（改口白 → 下游過期、鎖定保留）
  - [ ] 依階段回傳可用工具與按鈕
  - [ ] 只改 yaml 即可：插入 approval、`narrate.owner: human`、`storyboard.gate: review`（測試證明）

### P1-04 背景工作佇列與硬體偵測
- 狀態：todo
- 依賴：P0-03
- 估時：1 天
- 產出：`core/jobs.py`、`hw/`（編碼器偵測）、`doctor`（含剪映安裝與草稿目錄偵測）
- 驗收：
  - [ ] 工作可查進度、可取消；重啟後未完成工作可重跑
  - [ ] `doctor` 輸出 docs/06 §5 全部項目

---

## B. 媒體索引（ingest，背景）

### P1-05 代理檔、鏡頭切分、縮圖
- 狀態：todo
- 依賴：P1-04
- 估時：2 天
- 產出：`media/{proxy,scenes,sheets}.py`、`stages/ingest/`
- 驗收：
  - [ ] 10 分鐘長片 ≤ 5 分鐘完成（記錄耗時）；540p、GOP 0.5 秒
  - [ ] 鏡頭切分在合成素材與 2 支真實長片上抽查正確
  - [ ] 可單步重跑、可續跑

### P1-06 劇本解析與長片台詞索引
- 狀態：todo
- 依賴：P1-05、P0-09
- 估時：3 天
- 參考：docs/03 §3–4
- 產出：`media/script_docx.py`（docx → `script.v1`）、`media/ocr.py`（燒入字幕 OCR＋字幕區域偵測）、`media/lines.py`（台詞 ↔ 鏡頭 ↔ 劇本項目對照）
- 驗收：
  - [ ] 解析 3 份歷史劇本 docx（外送、天空無僥倖、亡靈書），幕／場景／畫面／台詞／OS 分類正確率 ≥ 90%
  - [ ] 每顆鏡頭能查到「在演劇本哪一段」（抽查 30 顆 ≥ 80%）
  - [ ] 燒入字幕區域寫入鏡頭索引（供遮罩用）

### P1-07 看圖標註與主體位置
- 狀態：todo
- 依賴：P1-05、P0-08
- 估時：3 天
- 參考：docs/04 §3 ingest、docs/05 §2
- 產出：`media/annotate/`（標註介面：宿主 AI 批次模式 `get_untagged_shots`／`write_shot_annotations`；API 模式為可插拔轉接器）、`taxonomies/ai-story.yaml`、`media/reframe.py`（依主體框產生 `crop_suggestion` 與建議版面）、skill `shot-annotation`
- 驗收：
  - [ ] 一支長片的全部鏡頭可在 Antigravity 中由 AI 批次標註完成（記錄批數與耗時）
  - [ ] 自動裁切建議依 P0-08 結論實作；雙人／寬景鏡頭建議 `fit_blur` 或平移
  - [ ] 搜尋 `search_shots("外送員驚恐特寫")` 結果合理（人工抽查）

---

## C. 各階段

### P1-08 口白階段（narrate）
- 狀態：todo
- 依賴：P1-03、P1-06
- 估時：3 天
- 參考：docs/03 §5、docs/04 §3、docs/02 §3
- 產出：`stages/narrate/`、工具 `propose_narration`、`update_narration`、`estimate_narration_duration`（語速以歷史配音校正）、`export_narration_txt`；skill `story-narration`（以歷史口白為範例）
- 驗收：
  - [ ] 對外送鬼訂單劇本擬出口白，格式一行一句、估計長度在目標內、不揭露結局（附對話紀錄，與同事版本並列比較）
  - [ ] 按鈕「AI 擬口白／換個開頭／再短一點／給我三種版本」可用
  - [ ] 同事手改口白後，AI 下一輪能說出改了什麼

### P1-09 配音與對齊階段（voice）
- 狀態：todo
- 依賴：P1-08、P0-09
- 估時：2 天
- 參考：docs/03 §6
- 產出：`stages/voice/`、`media/align.py`（sherpa-onnx 強制對齊，沿用 AutoSub 引擎）
- 驗收：
  - [ ] 匯入 MP3 → 每句起訖時間；念錯／漏句列出並在 UI 標示
  - [ ] 外送鬼訂單：與同事 AutoSub SRT 比較，誤差中位數 ≤ 100 ms
  - [ ] 口白改動後只需重配有改的句子（支援分句音檔拼接，選配）

### P1-10 自動排片階段（storyboard）
- 狀態：todo
- 依賴：P1-09、P1-07
- 估時：3 天
- 參考：docs/03 §7、docs/04 §3
- 產出：`stages/storyboard/`、`build_timeline()`（每 beat 產生候選、切點吸附句子邊界、套用裁切與版面、字幕遮罩、配樂底）、skill `shot-picking`
- 驗收：
  - [ ] 外送鬼訂單：產生的時間軸與同事草稿比較，記錄鏡頭重疊率（作為基準，不設門檻）
  - [ ] 每段附 5 個候選與理由；同一顆鏡頭不重複使用（除非指定）
  - [ ] 找不到合適鏡頭時自動建立缺鏡需求單

### P1-11 調整階段（arrange）
- 狀態：todo
- 依賴：P1-10、P1-02
- 估時：2 天
- 產出：`stages/arrange/` 全部工具
- 驗收：
  - [ ] 每個工具回傳 docs/04 §1 格式，含「上次之後使用者的修改」
  - [ ] 選擇候選、換版面、改裁切都記錄事件

---

## D. 交付

### P1-12 剪映草稿輸出
- 狀態：todo
- 依賴：P1-11、P0-07
- 估時：4 天
- 參考：ADR-0008、docs/03 §9
- 產出：`deliver/capcut/`（範本式產生器、版本偵測）、`stages/deliver/`
- 驗收：
  - [ ] 輸出的草稿在同事電腦的剪映可直接開啟：片段、裁切、16:9 置中＋背景、字幕遮罩、口白、配樂、字幕（系列樣式）、台標都在正確位置
  - [ ] 重複輸出不覆蓋舊版（`-v2`、`-v3`）；不修改同事既有草稿
  - [ ] 剪映版本不支援時明確提示並改輸出 mp4＋SRT

### P1-13 mp4／SRT 備案輸出與品管
- 狀態：todo
- 依賴：P1-11
- 估時：3 天
- 產出：`media/render.py`（ffmpeg：9:16 裁切關鍵影格、`fit_blur`、字幕遮罩、台標、口白＋配樂混音與壓低）、`export_srt`、`media/qc.py`
- 驗收：
  - [ ] 預覽（低解析）與正式兩種模式；編碼器自動選擇與退路
  - [ ] 品管：總長、黑幀、音量、遮罩是否蓋住燒入字幕、主體被裁出畫面
  - [ ] SRT 與剪映草稿字幕一致

---

## E. MCP 與 UI

### P1-14 MCP 伺服器
- 狀態：todo
- 依賴：P1-03、P1-02
- 估時：2 天
- 參考：docs/04
- 產出：`mcp/server.py`（官方 Python SDK、stdio）、依 manifest 註冊工具與按鈕、錯誤模型、`sync`、`open_studio`、UI 專用工具、本機影音伺服器（token）
- 驗收：
  - [ ] 在 Antigravity 中切換階段後工具清單改變
  - [ ] 錯誤格式一致；影音伺服器只接受本機＋token

### P1-15 MCP App 外殼與 HostBridge
- 狀態：todo
- 依賴：P0-02、P1-14
- 估時：2 天
- 參考：docs/01 §2
- 產出：`ui/bridge/{types.ts,extapps.ts}`、依階段的畫面路由、步驟列（口白 → 配音 → 剪接 → 交付，演職員表式）、**設計系統**（docs/08 的色彩、字型、膠捲時間軸、紅筆筆記元件；附帶 Noto Serif TC／Noto Sans TC）、單一 HTML 建置
- 驗收：
  - [ ] UI 只依賴 `HostBridge`（lint 規則保證）
  - [ ] 外觀符合 docs/08（明亮、海報感、無卡片網格、無說明段落），經使用者確認
  - [ ] 在低規格電腦（i5-4570／8 GB 等級）操作流暢
  - [ ] 每次操作立即存到伺服器，重開不遺失

### P1-16 口白編輯畫面
- 狀態：todo
- 依賴：P1-15、P1-08
- 估時：3 天
- 產出：`ui/views/narration/`：左側劇本（可展開幕／場景、點段落看該段鏡頭縮圖），右側口白（一行一句可直接改、拖曳排序、每句估計秒數、總長）、按鈕列、「匯出 txt」
- 驗收：
  - [ ] 非技術使用者測試：不看說明能完成「AI 擬口白 → 改兩句 → 確認」
  - [ ] 修改透過 `attachContext` 讓 AI 知道

### P1-17 配音與調整畫面
- 狀態：todo
- 依賴：P1-15、P1-09、P1-11
- 估時：5 天
- 產出：`ui/views/voice/`（匯入 MP3、對齊結果、念錯標示）、`ui/views/arrange/`：9:16 預覽（模擬遮罩、台標、字幕）、時間軸（畫面軌對齊口白句、拖拉排序、換鏡頭候選卡、鎖定）、裁切框拖曳、版面切換、配樂選擇
- 驗收：
  - [ ] 點候選即替換；拖拉；裁切；版面；鎖定
  - [ ] 「換畫面」等按鈕經 `sendMessage` 送出；AI 呼叫 `open_studio(focus)` 時畫面跳轉並播放
  - [ ] 預覽與最終剪映草稿外觀一致（抽查）

### P1-18 交付畫面與 Skills
- 狀態：todo
- 依賴：P1-12、P1-14
- 估時：1.5 天
- 產出：`ui/views/deliver/`（一鍵輸出剪映草稿、開啟資料夾、品管結果）、`plugin/skills/*`（operator、story-narration、shot-picking、shot-annotation）
- 驗收：
  - [ ] 一鍵輸出後提示「到剪映草稿列表打開 XXX」
  - [ ] 5 個腳本化情境下 AI 行為符合 operator 規則（每輪先 sync、不碰鎖定、非技術語言）

---

## F. 外部素材

### P1-19 外部素材入口與缺鏡需求單
- 狀態：todo
- 依賴：P1-05、P1-10
- 估時：2.5 天
- 參考：ADR-0006、docs/03 §11
- 產出：`media/importers/`（檔案、inbox 監看）、需求單（建議 Flow 英文提示詞＋Gemini 圖片提示詞，依前後鏡頭風格）、工具
- 驗收：
  - [ ] 匯入 9:16 影片（720×1280 也可）與 9:16 圖片（自動慢推）；可被搜尋與選用
  - [ ] 需求單 → 匯入 → 出現在對應段落候選
  - [ ] AI 生成素材在時間軸有標記

---

## G. 打包與試用

### P1-20 安裝檔 v0
- 狀態：todo
- 依賴：P0-03、P1-14、P1-15
- 估時：3 天
- 參考：docs/06
- 產出：`installer/`（Inno Setup）、外掛註冊、模型隨附、`doctor`
- 驗收：
  - [ ] 在同事電腦（或 Windows Sandbox）安裝後 `doctor` 全綠，Antigravity 出現外掛與側欄入口
  - [ ] 解除安裝保留使用者資料與專案；覆蓋安裝不影響專案

### P1-21 端到端測試與同事試用
- 狀態：todo
- 依賴：P1-12、P1-17、P1-18、P1-20
- 估時：3 天
- 產出：`tests/e2e/`（合成素材全流程）、`docs/trials/P1-trial.md`
- 驗收：
  - [ ] 自動 E2E：建專案 → 索引 → 口白 → 配音對齊 → 排片 → 調整（模擬 op）→ 剪映草稿＋mp4
  - [ ] 同事在自己電腦獨立完成 3 支真實 Short，**第一支為《天秤之下》**；記錄耗時、AI 口白保留率、選鏡命中率、卡關點、**同事喜不喜歡**
  - [ ] 依試用結果判斷是否提前 P3

## 新增任務

（開發中發現的工作加在這裡）
