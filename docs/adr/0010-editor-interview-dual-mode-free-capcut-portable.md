# ADR-0010 依剪輯師訪談確立「雙模式剪輯腳本、剪映免費版 6.0+ 零 VIP 相容、補鏡截圖工作包、TDD 與免安裝綠色版交付」

- 狀態：已接受（2026-12-31）
- 修訂：ADR-0006（補鏡工作包）、ADR-0007／ADR-0008（原片精華濃縮與重寫旁白雙主流程並列、剪映免費版遮罩與版面規則）、ADR-0009（優先交付免安裝綠色版＋TDD＋真實素材自主出片驗證）

## 背景

2026-12-31 完成剪輯同事訪談（[questions-for-editor.md](../questions-for-editor.md)、[P0-10-feedback.md](../trials/P0-10-feedback.md)）及使用者交付要求，確認五項關鍵現場事實：

1. **同事實際有兩種主力流程，且時長為 45–180 秒彈性（非死卡 40 秒）**：
   - **模式 A（`condense_original` 原片精華濃縮）**：從原始腳本提取精華片段（常見 45–60 秒，依劇情上限 180 秒，超過拆 EP2），**直接沿用原片口白與原片配樂**，對照影片粗剪預覽後出草稿。
   - **模式 B（`rewrite_narration` 重寫／混編旁白）**：重寫或「原句＋新句」混編旁白，使用 **MiniMax TTS** 配音與 **SUNO** 配樂。
2. **所有電腦皆為「剪映免費版」，且橫跨「舊版 6.0 與最新版（9.x/10.0）」**：
   - 剪映免費版**無法使用「特效蒙版」**（會觸發付費 VIP 限制導致無法免費匯出），必須採用「複製 V1 片段至疊加軌 → 疊加軌套免費基礎模糊特效（`enable_mask: false`）→ 對該疊加影片片段本身套 `common_mask` 影片蒙版」。
   - 同事**不使用 `scale = 1.0` 的 16:9 原比例置中**（手機畫面過小），寬景／雙人鏡應採**半放大（`scale ≈ 1.85–2.2`）＋底軌放大模糊背景**（亦避免依賴舊版或免費版可能受限的 `canvas_blur`）。
3. **第一大耗時痛點為「補鏡頭」，而關鍵幀特效都在粗剪後於剪映施作**：
   - 補鏡頭需擷取原片風格／前後幀截圖 → 寫提示詞 → GPT／Gemini 生圖 → Google Flow `Veo 3.1-Lite [Lower Priority]` 免點數生影片。
   - 關鍵幀移動、特效與字體動畫皆在粗剪完後進剪映做，本工具核心應聚焦於同事最想要的**「讀腳本 → 一站式完成 Shorts 剪輯腳本 → 對照長片粗剪預覽 → 輸出免費版剪映草稿（與 mp4/SRT 實片驗證）」**。
4. **跨多台舊 Windows 電腦（Intel 第四代 i5-4570 等級）最需要「免安裝綠色可攜版」**：
   - 比照已成功部署的 `AutoSub_Portable`，輸出解壓即用的 **`ShortsStudio_Portable/` 綠色免安裝資料夾**，無須安裝程式、無須系統管理員權限、隨身碟或網路複製即可在各台舊電腦執行。
5. **開發品質與自主驗收要求**：全程採 **TDD（Test-Driven Development）** 開發，並以共用資料夾唯讀複製至本機暫存的真實案例素材完成端到端自主出片驗證（剪映草稿 ＋ 9:16 實片 mp4 ＋ SRT ＋ 補鏡截圖工作包）。

## 決策

1. **P1 原生支援雙模式剪輯腳本與彈性時長（45s–180s）**：
   - **模式 A（原片精華濃縮）**由 P2 提前併入 **P1 主流程**：讀取劇本 docx 與長片台詞時間碼（既有 SRT 或語音／字幕對齊）→ 產出濃縮剪輯腳本 → **免匯入外部 TTS，直接連結原片音軌（`A1`/`A3` 原聲）立即產生時間軸與粗剪預覽** → 輸出剪映草稿與 mp4。
   - **模式 B（重寫／混編旁白）**：支援全重寫或混編口白 → 一鍵複製適合 MiniMax TTS 的自然斷句稿 → 匯入單檔／多檔 TTS MP3 對齊 ＋ 選配 SUNO 配樂（或保留原片背景音）→ 粗剪預覽與出片。
   - 時長參數改為 `default_target_ms: 55000`、`max_ms: 180000`；預估超過 180 秒時主動提示拆分為 `EP1 / EP2`。
2. **剪映免費版（6.0 ～ 10.0）零 VIP 相容規範**：
   - **燒入字幕模糊遮罩**：強制採用「疊加軌複製同段影片 ＋ 基礎模糊特效（`enable_mask = false`）＋ 片段級 `common_mask` 影片蒙版」，禁止使用付費版特效遮罩。
   - **半放大補底版面（`fit_blur`）**：預設主畫面 `scale ≈ 2.0`（可調 `1.6–2.4`，不再用 `1.0`），背景一律以「底軌滿版放大（`scale ≥ 3.16`）＋基礎免費模糊特效」實作，確保免費版 6.0 與 10.0 視覺完全一致且零 VIP 鎖。
   - **雙代結構同步寫入**：同時產生根目錄 `draft_content.json` + `draft_meta_info.json`（相容 6.0）與 `Timelines/<id>/draft_content.json`（相容 9.x/10.0）。
3. **升級「一鍵補鏡工作包（Missing-Shot Pack）」**：
   - 針對原片無畫面的口白段落，自動以 `ffmpeg` 從本機代理檔／母帶擷取該段前後鄰近鏡頭或同角色代表幀 PNG（存於專案 `exports/missing_shots/<request_id>/`），並自動產生 **GPT／Gemini 生圖 Prompt** 與 **Google Flow `Veo 3.1-Lite [Lower Priority]` 圖生影 Prompt**。
4. **免安裝綠色版（`dist/ShortsStudio_Portable/`）作為主交付產物**：
   - 打包腳本（`scripts/build-portable.ps1`）直接產出免安裝綠色版資料夾 `dist/ShortsStudio_Portable/`，內含：桌面視窗啟動器 `ShortsStudio.exe`（若開發機具備 Rust/MSVC 則建置 Tauri v2，否則採用獨立於 `engine/` 之外的輕量 WebView2／Edge App 原生視窗啟動器，確保零編譯阻塞且 `engine/` 維持純淨無 UI 依賴）、`engine/`（`PyInstaller --onedir`）、靜態 `ui/`、`vendor/ffmpeg/`、`models/`、內嵌字型、`series/`、`templates/capcut/`、`plugin/skills/` 與本機相對 `data/` 設定目錄。
5. **嚴格 TDD 流程與真實素材本機複製出片驗收**：
   - 每個功能任務必須遵循 **Red → Green → Refactor**（先寫失敗測試 → 實作通過 → 重構並通過 `scripts\check.ps1`）。
   - 最終驗收必須唯讀複製共用資料夾內任一真實案例（如《天秤之下》或《外送鬼訂單》）的劇本與影音至本機 gitignored 測試區，透過打包完成的 `ShortsStudio_Portable` 實際跑通並驗證產出**可開啟之免費版剪映草稿、對齊之 SRT、以及經 `ffprobe` 與抽幀核驗通過的 9:16 成品 mp4**。
