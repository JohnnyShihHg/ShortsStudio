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
| 語音模型（faster-whisper） | 首次啟動下載，或「離線模型包」安裝 | `%LOCALAPPDATA%\ShortsStudio\models\` |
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

| 項目 | 偵測 | 選擇 |
|---|---|---|
| 語音辨識 | CUDA 可用、GPU 型號與 VRAM | GPU：Pascal（如 Quadro P2000）用 int8，較新卡可用 float16；無 GPU → CPU int8＋較小模型 |
| 編碼器 | `ffmpeg -encoders` ＋ 試編 1 秒 | nvenc → qsv → amf → x264 |
| 解碼 | 同上 | 有硬體就用，失敗自動退回軟解 |

結果快取在 `%LOCALAPPDATA%\ShortsStudio\hw.json`，`doctor` 可重新偵測。

## 5. `shorts-studio-engine doctor`

檢查並輸出報告（也給 AI 讀）：版本、ffmpeg、GPU／編碼器、模型是否就緒、媒體根目錄是否可存取、外掛是否註冊、埠是否可用。安裝完自動執行一次。

## 6. 建置流程（P1-14 實作）

```powershell
# 示意，實際指令待 P1-14 定案
installer\build.ps1 -Version 0.1.0     # 建 UI → 打包引擎 → 下載 ffmpeg → 產生 Inno Setup 安裝檔
```

產物：`installer\output\ShortsStudio-Setup-0.1.0.exe`、`ShortsStudio-Models-offline.zip`（選用）。
