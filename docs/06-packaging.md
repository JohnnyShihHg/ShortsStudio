# 06 免安裝綠色版打包與跨電腦部署

> 依 [ADR-0010](adr/0010-editor-interview-dual-mode-free-capcut-portable.md) 定案：比照同事已在使用的 `AutoSub_Portable`，主交付產物直接為**免安裝綠色可攜版 `dist/ShortsStudio_Portable/`**（解壓即用、免寫系統登錄檔、免系統管理員權限、跨舊電腦隨拷隨開）。

## 1. 免安裝綠色版目錄結構（`dist/ShortsStudio_Portable/`）

```text
ShortsStudio_Portable/
├── ShortsStudio.exe            # 桌面視窗主啟動器（自動拉起 engine sidecar 並開啟原生桌面視窗）
├── ShortsStudio-CLI.cmd        # 命令列診斷捷徑（轉發至 engine\shorts-studio-engine.exe）
├── engine/                     # PyInstaller --onedir 產出（主程式 + _internal/，嚴禁 --onefile）
│   ├── shorts-studio-engine.exe
│   └── _internal/
├── ui/                         # Vite 建置之靜態海報前端（內嵌 Noto Serif TC / Noto Sans TC 字型）
├── vendor/
│   └── ffmpeg/                 # ffmpeg.exe / ffprobe.exe
├── models/                     # sherpa-onnx paraformer-zh-int8 + silero_vad（及選配 RapidOCR ONNX）
├── series/                     # ebc-ai-story.yaml 系列模板
├── workflows/                  # ai-story-short-v1.yaml 預設流程與快捷動詞
├── taxonomies/                 # ai-story.yaml 分鏡分類法
├── templates/
│   └── capcut/                 # 去識別化剪映草稿骨架範本（相容免費版 6.0 與 9.x/10.0）
├── plugin/
│   └── skills/                 # 共用 SKILL.md（供背景官方 CLI 與 Antigravity 使用）
└── data/                       # 可攜式本機設定、個人偏好與預設專案區（首次執行自動建立）
    ├── settings.json
    └── projects/
```

- **可攜模式偵測**：當執行檔旁存在 `data/`（或設定 `SHORTS_STUDIO_PORTABLE=1`）時，所有設定與快取優先讀寫綠色資料夾內的 `data/`，整包複製到同事的 Intel 四代舊電腦直接點兩下 `ShortsStudio.exe` 即可運作。
- **桌面視窗啟動器實作策略（零工具鏈阻塞）**：
  - `desktop/` 完全獨立於 `engine/` 之外（確保 `engine/` 通過零 UI 套件 import 邊界測試）。
  - 若建置機具備 Rust／MSVC 工具鏈可編譯 Tauri v2 `ShortsStudio.exe`；若無 MSVC／Rust，採用獨立打包之輕量原生 WebView2／Edge `--app` 桌面視窗啟動器 `ShortsStudio.exe`（管理 `shorts-studio-engine.exe serve` 生命週期、隨機 token 注入與視窗關閉自動清理子行程），確保在任何開發與目標 Windows 10/11 機器 100% 可建置、可雙擊開啟。

## 2. 低規格目標硬體保護（Intel 第四代 `i5-4570`／內顯／8 GB RAM）

| 資源面向 | 強制保護機制 |
|---|---|
| **記憶體（引擎峰值 RSS ≤ 700 MB，待機 ≤ 150 MB）** | 不引入 PyTorch／CUDA；`sherpa-onnx` 與 `RapidOCR` ONNX Session **用畢立即釋放並 `gc.collect()`**；背景官方 AI CLI 子行程採按需喚醒、完成即釋放。 |
| **CPU 與網路磁碟 I/O** | 優先採用同集既有 `.srt`（0 秒免全片 OCR）；模式 A（原片精華濃縮）免配 TTS 直通排片；網路母帶單次順序讀取產本機 540p 代理檔；`ffmpeg` 設 `BELOW_NORMAL_PRIORITY_CLASS` 與 `-threads 2`。 |
| **內顯與前端預覽** | 雙 `<video>` 緩衝交替預載＋Web Audio 主時鐘；**嚴禁在播放 `<video>` 上使用 CSS `backdrop-filter: blur()`**，改以低解析 `<canvas>` 縮放模擬字幕模糊帶與半放大模糊底。 |

## 3. 一鍵打包與自主驗證指令

```powershell
# 建置完整免安裝綠色版至 dist\ShortsStudio_Portable\（並可選打包成 .zip）
powershell -ExecutionPolicy Bypass -File scripts\build-portable.ps1

# 驗證綠色版在精簡 PATH 隔離環境下健康檢查全綠
dist\ShortsStudio_Portable\engine\shorts-studio-engine.exe doctor --json
```
