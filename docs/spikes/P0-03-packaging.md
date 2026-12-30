# P0-03 技術驗證：引擎打包（sherpa-onnx CPU）

- 日期：2026-12-30
- 驗證程式：`spikes/packaging/`（`asr_spike.py`、`build_portable_python.py`、`build_pyinstaller.py`、`verify_isolated.py`）
- 結論：**採用方案 B：PyInstaller `--onedir`（主程式 + `_internal/`）**，並將模型（`vendor/models/`）與 `vendor/ffmpeg/` 分離放置，不打進 `.exe`；同步更新 ADR-0002 為「已接受」。

## 1. 測試環境與方法

- 作業系統：Windows 10 Pro / Build 26100（24H2，x64）
- CPU：`Intel(R) Xeon(R) CPU E5-2640 0 @ 2.50GHz`（24 邏輯執行緒，推論設 `num_threads=4`）
- Python：uv 受管可攜版 `cpython-3.11.18-windows-x86_64-none`
- 套件版本：`sherpa-onnx 2.0.4`、`sherpa-onnx-core 2.0.4`、`numpy 2.2.6`、`pyinstaller 6.22.3`
- 模型（唯讀複製自 `D:\AutoSub\resources\models\` 至 `vendor/models/`，共 **232.78 MB**）：
  - `silero_vad.onnx`（643,854 bytes）
  - `paraformer-zh-int8/model.int8.onnx`（243,371,218 bytes）
  - `paraformer-zh-int8/tokens.txt`（75,756 bytes）
- 測試音檔：`engine/tests/fixtures/generated/voiceover_60s_zh.wav`（`edge-tts` `zh-TW-HsiaoChenNeural` 合成虛構故事旁白，轉為 16kHz 單聲道 16-bit PCM WAV，實測 **60.00 秒**、1,920,078 bytes，不進 git）
- **隔離環境說明**：本開發機未安裝 Windows Sandbox（`where.exe WindowsSandbox.exe` 查無），因此改採以下嚴格隔離方式驗證「無 Python 環境可執行」：
  - 將打包產物、模型與測試音檔全部複製到 repo 外的 `%TEMP%\shorts_studio_p003_test\`；
  - 清除所有 `PYTHON*`、`VIRTUAL_ENV`、`UV_*`、`CONDA*` 等環境變數，僅保留系統基本變數並將 `PATH` 縮減為 `C:\Windows\System32;C:\Windows`（確保完全不會碰到系統 Python 或開發 `.venv`）。
  - **後續建議**：P1-16 產出安裝檔後，仍建議在 Windows Sandbox 或一台未安裝開發環境的同事電腦（i5-4570／內顯／8 GB）做一次最終冒煙測試。

## 2. 實測比較表

| 指標 | 方案 A：可攜式 Python（`portable_python`） | 方案 B：PyInstaller `--onedir`（採用） |
|---|---|---|
| 啟動入口 | `asr_spike.cmd` → `python\python.exe -s` | `asr_spike.exe`（原生 exe） |
| 執行期大小（不含模型） | 104.85 MB（建置時 100.95 MB，執行後產生 `__pycache__`） | **80.54 MB**（小約 23%） |
| 模型大小（共用外掛目錄） | 232.78 MB | 232.78 MB |
| 總大小（執行期 + 模型） | 337.63 MB | **313.32 MB** |
| 冷啟動（`--smoke-test`） | 4.998 s | **2.449 s**（快約 2×） |
| 熱啟動 3 次（秒） | 0.602 / 0.598 / 0.603 | 0.429 / 0.415 / 0.466 |
| 熱啟動中位數 | 0.602 s | **0.429 s**（快約 29%） |
| 60 秒音檔牆鐘時間 | 14.831 s | **11.930 s** |
| 模型載入時間 | 3.589 s | **2.451 s** |
| Silero VAD 時間 | 1.082 s | **0.875 s** |
| Paraformer ASR 時間 | 9.357 s | **8.055 s** |
| RTF（`(vad+asr) / 60s`） | 0.1740 | **0.1488** |
| VAD 段數／辨識字數 | 21 段／242 字 | 21 段／242 字 |
| 辨識結果預覽 | `如果有一天你在深夜的就医站等最后一班车 月台上的时钟鸣鸣亭在十一点四十五分 远方的铁轨却传来轻微的震动声…` | 完全一致 |
| 與 AutoSub 經驗／Tauri sidecar 契合度 | 需另包啟動器，更新需維護 `.cmd` 與 site-packages | **與 AutoSub 同構**，原生 `.exe` 直接適配 Inno Setup、Antigravity MCP stdio 與 Tauri sidecar |

> 註：辨識預覽中的「就医站」「鸣鸣亭」等為 Paraformer-zh 輸出簡體與同音字正常現象（`aligner` 流程會搭配 OpenCC／拼音對齊原口白 txt）。本驗證確認的是打包環境載入 ONNX 並完成 1 分鐘中文語音辨識。

## 3. 實測抓到的重要坑點（P1 開發必看）

1. **PyInstaller 忽略 `PYTHONUTF8=1`（繁中 Windows `cp950` 當機）**：
   - 第一次執行方案 B 時，ASR 辨識成功但在 `print(json.dumps(...))` 丟出 `UnicodeEncodeError: 'cp950' codec can't encode character '\u533b'`。
   - **解法**：正式引擎 CLI／MCP 入口啟動時必須明確呼叫 `sys.stdout.reconfigure(encoding="utf-8")` 與 `sys.stderr.reconfigure(encoding="utf-8")`（或使用 UTF-8 明確寫入）。
2. **`sherpa-onnx 2.0.4` 拆出 `sherpa-onnx-core`**：
   - 2.x 版將原生 DLL／`.pyd` 拆到 `sherpa-onnx-core` 套件；PyInstaller 需帶 `--collect-all sherpa_onnx`，且不可誤排除相依的原生庫。建置腳本應自動檢查 `_internal/` 內存在 `onnxruntime.dll`、`sherpa-onnx-c-api.dll`、`sherpa-onnx-cxx-api.dll` 與 `_sherpa_onnx*.pyd`。
3. **嚴禁 `--onefile`**：
   - 使用 `--onedir`，避免每次啟動解壓 80+ MB 到 `%TEMP%` 並避開防毒軟體掃描延遲（亦與 AutoSub 規範一致）。
4. **模型與 FFmpeg 獨立存放**：
   - 模型（~233 MB）與 `ffmpeg/ffprobe` 獨立置於安裝目錄或 `%LOCALAPPDATA%\ShortsStudio\models\`，升級引擎程式碼時使用者不需重下載模型。
5. **不可攜入開發依賴**：
   - 建置腳本需顯式排除 `torch`、`tensorflow`、`pytest`、`edge_tts`、`tkinter`、`customtkinter`，並於建置後掃描 `_internal/` 驗證無違規套件。
6. **低階電腦效能備註**：
   - 開發機 Xeon E5-2640（4 執行緒）RTF ≈ 0.149（60 秒音檔約 9 秒辨識）；公司目標舊機 i5-4570（4 核心）推估 RTF 約 0.25–0.4（60 秒約 15–25 秒），完全滿足 P1 離線配音對齊需求。

## 4. 決策

採用 **方案 B：PyInstaller `--onedir`**（詳見 [ADR-0002](../adr/0002-engine-language-packaging.md)）。
- 比可攜式 Python **小 23%**、冷啟動**快 2 倍**、熱啟動**快 29%**、無執行期 `.pyc` 寫入問題。
- 原生 `shorts-studio-engine.exe` 直接供 Antigravity MCP (`stdio`)、Inno Setup 與 P3 Tauri sidecar 呼叫，且與團隊既有的 AutoSub 打包模式一致、可重用經驗。
