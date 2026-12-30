# 06 安裝包與跨電腦部署

## 1. 目標

任何一台公司 Windows 電腦：執行安裝檔 → 首次啟動檢查／下載模型 → 可用。不需要先裝 Python、ffmpeg、Node。

## 2. 安裝內容

| 元件 | 來源 | 安裝位置 |
|---|---|---|
| 引擎 `shorts-studio-engine.exe` ＋ 可攜 Python 執行環境與套件 | 建置時打包（方式見 ADR-0002，P0-03 驗證） | `%LOCALAPPDATA%\Programs\ShortsStudio\engine\` |
| ffmpeg / ffprobe | 建置腳本下載固定版本（GPL build，含 nvenc/qsv/amf） | `...\ShortsStudio\vendor\ffmpeg\` |
| MCP App UI（單一 HTML） | `ui/` 建置產物 | 隨引擎 |
| Antigravity 外掛 | `plugin/` 範本，安裝時把路徑填進 `mcp_config.json` | `%USERPROFILE%\.gemini\config\plugins\shorts-studio\` |
| 語音辨識／對齊模型（sherpa-onnx `paraformer-zh-int8`＋silero VAD，沿用 AutoSub） | 隨安裝檔附帶（約數十 MB） | `%LOCALAPPDATA%\ShortsStudio\models\` |
| OCR 模型（RapidOCR／PaddleOCR ONNX，辨識燒入字幕） | 隨安裝檔附帶 | 同上 |
| 剔映草稿範本 | `templates/capcut/<版本>/` | 隨引擎 |
| （P3）Tauri 桌面 App | Tauri bundler（NSIS） | `%LOCALAPPDATA%\Programs\ShortsStudio\` |

- 安裝在使用者層級（不需要系統管理員），避開公司電腦權限問題。
- 使用者設定：`%APPDATA%\ShortsStudio\settings.json`（媒體根目錄對應、預設流程、AI 設定）。

## 3. 安裝檔演進

| 階段 | 工具 | 內容 |
|---|---|---|
| P1 | Inno Setup | 引擎＋ffmpeg＋外掛註冊＋`doctor`；版本號手動更新 |
| P3 | Tauri bundler（NSIS） | 桌面 App＋引擎 sidecar；自動更新；程式碼簽章〔待決定：公司憑證〕 |

P1 與 P3 的專案格式、設定檔完全相同，升級不需轉檔。

## 4. 硬體偵測與退路（`hw/`）

> **目標硬體是公司的舊電腦**：以 i5-4570／Intel HD 4600 內顯／8 GB RAM／Windows 10 為最低規格（同 AutoSub）。開發機 Quadro P2000 已算較新的。
> → 語音／OCR 用 CPU ONNX；不引入 PyTorch；代理檔 540p；縮圖預先產生：UI 避免重濾鏡與動畫；看圖標註交給雲端 AI（宿主或 API）。
> 效能測試一律在此規格（或限制 CPU／記憶體的模擬環境）下驗收。

| 項目 | 偵測 | 選擇 |
|---|---|---|
| 語音辨識 | 不需 GPU | sherpa-onnx CPU（和 AutoSub 相同） |
| 看圖標註 | — | 外掛模式由宿主 AI 看縮圖；有 API Key 時可改用雲端模型 |
| 編碼器 | `ffmpeg -encoders` ＋ 試編 1 秒 | nvenc → qsv → amf → x264 |
| 解碼 | 同上 | 有硬體就用，失敗自動退回軟解 |

結果快取在 `%LOCALAPPDATA%\ShortsStudio\hw.json`，`doctor` 可重新偵測。

## 5. `shorts-studio-engine doctor`

檢查並輸出報告（也給 AI 讀）：版本、ffmpeg、編碼器、模型、媒體根目錄（含共用資料夾）是否可存取、**剪映是否安裝、版本、草稿目錄**、外掛是否註冊、埠是否可用。安裝完自動執行一次。

## 6. 建置流程（P1-14 實作）

```powershell
# 示意，實際指令待 P1-14 定案
installer\build.ps1 -Version 0.1.0     # 建 UI → 打包引擎 → 下載 ffmpeg → 產生 Inno Setup 安裝檔
```

產物：`installer\output\ShortsStudio-Setup-0.1.0.exe`、`ShortsStudio-Models-offline.zip`（選用）。
