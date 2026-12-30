# 06 安裝包與跨電腦部署

## 1. 目標

任何一台公司 Windows 10/11 電腦（無系統管理員權限）：執行安裝檔 → 開啟桌面上的 **Shorts Studio** → 一鍵登入既有 AI 訂閱帳號（或純手動使用）→ 可用。不需要預先安裝 Python、ffmpeg、Rust、Node。

## 2. 安裝內容

| 元件 | 來源 | 安裝位置 |
|---|---|---|
| 桌面主程式 `ShortsStudio.exe`（Tauri v2 / WebView2 外殼＋海報前端 UI） | `desktop/` ＋ `ui/` 建置產物 | `%LOCALAPPDATA%\Programs\ShortsStudio\` |
| 核心引擎 `shorts-studio-engine.exe` ＋ `_internal/` | **PyInstaller `--onedir`**（已於 `P0-03` 驗證定案，約 80.5 MB，嚴禁 `--onefile`） | `%LOCALAPPDATA%\Programs\ShortsStudio\engine\` |
| `ffmpeg.exe` / `ffprobe.exe` | 建置腳本下載固定版本（獨立於 `.exe` 外） | `%LOCALAPPDATA%\Programs\ShortsStudio\vendor\ffmpeg\` |
| 語音對齊模型（`sherpa-onnx paraformer-zh-int8`＋`silero_vad`）與底部字幕條 OCR 模型（RapidOCR ONNX） | 隨安裝檔或離線模型包附帶（獨立存放，更新程式免重抓模型） | `%LOCALAPPDATA%\ShortsStudio\models\` |
| 官方 AI CLI 執行期引導（`codex` 原生執行檔 ／ `claude` ／ `gemini` CLI） | 桌面設定頁「一鍵安裝／偵測並開啟官方 OAuth 登入」（公司若擋外網下載可附離線執行期包） | `%LOCALAPPDATA%\ShortsStudio\runtimes\` |
| Skills 與系列／剪映草稿範本 | `plugin/skills/`、`series/`、`templates/capcut/<版本>/` | 隨主程式附帶（並可選鍵註冊至 `%USERPROFILE%\.gemini\config\plugins\shorts-studio\` 供工程於 Antigravity 使用） |
| 字型（思源宋體 Heavy `Noto Serif TC`、思源黑體 Bold `Noto Sans TC`） | 隨前端／安裝包內嵌 | 隨主程式附帶 |

- 全程安裝於使用者層級（`%LOCALAPPDATA%`、`%APPDATA%`），避開公司電腦 UAC 管理員權限限制。
- 使用者設定：`%APPDATA%\ShortsStudio\settings.json`（媒體根目錄對應、選用的 AI CLI 類型、剪映草稿目錄覆寫）。

## 3. 安裝檔演進

| 階段 | 工具 | 內容 |
|---|---|---|
| P1（`P1-16`） | Inno Setup 或 Tauri NSIS Bundler | 桌面視窗外殼＋引擎 sidecar＋ffmpeg＋模型＋CLI OAuth 引導＋`doctor`；版本號手動更新 |
| P3（`P3-03`） | Tauri NSIS Bundler ＋ Updater | 內部共用資料夾／伺服器自動更新；程式碼簽章〔待決定：公司憑證〕 |

## 4. 低規格目標硬體保護（`hw/`）

> **最低驗收規格**：公司舊電腦 **i5-4570（4 核 4 緒）／Intel HD 4600 內顯／8 GB RAM／Windows 10**（同 AutoSub）。

| 資源面向 | 強制保護機制 |
|---|---|
| **記憶體（8 GB 總量，扣除 Windows＋剪映後引擎預算 ≤ 700 MB 峰值）** | 1. 不引入 PyTorch／CUDA；<br>2. `sherpa-onnx` 與 `RapidOCR` ONNX Session **用畢立即釋放並 `gc.collect()`**（待機 ≤ 120 MB）；<br>3. 官方 AI CLI 子行程採**按需喚醒、完成後釋放**，不背景常駐多個 Node 行程。 |
| **CPU 與網路磁碟 I/O** | 1. 優先讀取同集**既有 AutoSub `.srt`**（0 秒跳過全片 OCR）；無 SRT 時僅裁底部字幕條並在像素變化幀跑 OCR；<br>2. 網路母帶**單次順序讀取**同時產本機 540p 代理檔（GOP 0.5s）與切鏡；<br>3. `ffmpeg` 以 `BELOW_NORMAL_PRIORITY_CLASS` 與 `-threads 2` 執行。 |
| **內顯與前端預覽** | 1. 雙 `<video>` 緩衝交替預載＋Web Audio 主時鐘，消除切鏡黑屏；<br>2. **禁止在播放中的 `<video>` 上疊加 CSS `backdrop-filter: blur()`**，字幕模糊帶與 `fit_blur` 背景改用低解析 `<canvas>` 縮放繪製。 |
| **備案出片編碼器** | `ffmpeg -encoders` ＋ 試編 1 秒實測：nvenc → qsv（失敗即退）→ amf → `libx264 -preset veryfast` |

## 5. `shorts-studio-engine doctor`

檢查並輸出 JSON／白話報告：引擎版本、UTF-8 輸出環境、ffmpeg、可用硬體／軟體編碼器、ONNX 模型完整性、媒體根目錄（含 `\\10.3.19.234\...` 共用資料夾唯讀可達性）、**剪映安裝版本與草稿目錄可寫性**、已偵測或已登入之官方 AI CLI（`claude`／`codex`／`gemini`）狀態、本機埠可用性。

## 6. 建置流程（`P1-16` 實作）

```powershell
# 示意，實際指令於 P1-16 定案
installer\build.ps1 -Version 0.1.0   # 建置 ui → 打包 PyInstaller onedir engine → 建置 desktop 外殼 → 封裝安裝檔
```
