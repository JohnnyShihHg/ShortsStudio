# ADR-0002 引擎語言與打包方式

- 狀態：**已接受（2026-12-30）**（經 P0-03 驗證定案；實測報告見 [P0-03-packaging.md](../spikes/P0-03-packaging.md)）
- 2026-12-30 修訂：語音改用 `sherpa-onnx` CPU ONNX（同 AutoSub），**不再需要 CUDA／PyTorch**，打包體積與維護成本大幅降低。

## 背景

媒體處理與語音對齊生態（`sherpa-onnx`、`numpy`、`pydantic` 等）以 Python 為主；但必須能打包成安裝檔，在**沒有 Python 的公司 Windows 電腦**（最低規格 i5-4570／HD4600／8 GB）上可靠執行，並同時支援 P1–P2 外掛模式（Antigravity MCP stdio）與 P3 獨立模式（Tauri sidecar）。

## 決策

1. **引擎語言與環境管理**：Python 3.11+（固定 3.11.x），開發期以 `uv` 管理相依與鎖檔。
2. **打包方式**：採用 **PyInstaller `--onedir`**（嚴禁 `--onefile`），產生原生 `shorts-studio-engine.exe`＋`_internal/`。
   - **P0-03 實測基準**（`sherpa-onnx 2.0.4` + `numpy 2.2.6`，精簡 `PATH` 隔離環境）：
     - 執行期體積：**80.54 MB**（較可攜式 Python 的 104.85 MB 小 23%）。
     - 啟動時間：冷啟動 **2.449 s**、熱啟動中位數 **0.429 s**（較可攜式 Python 的 4.998 s／0.602 s 快）。
     - 60 秒中文音檔辨識（CPU 4 執行緒）：總牆鐘 **11.930 s**（模型載入 2.451 s、VAD 0.875 s、ASR 8.055 s、RTF **0.1488**）。
3. **語音推論與硬體依賴**：使用 `sherpa-onnx` CPU ONNX（`paraformer-zh-int8`＋`silero_vad`），**不打包 CUDA／cuBLAS／cuDNN／PyTorch**。建置腳本需顯式排除 `torch`、`tensorflow`、`pytest`、`edge_tts`、`tkinter`、`customtkinter`，並驗證 `_internal/` 包含 `onnxruntime.dll`、`sherpa-onnx-c-api.dll`、`sherpa-onnx-cxx-api.dll` 與 `_sherpa_onnx*.pyd`。
4. **大型外部資產分離**：
   - 語音／OCR 模型（`vendor/models/`，目前約 **232.78 MB**）與 `vendor/ffmpeg/`（`ffmpeg.exe`／`ffprobe.exe`）**獨立於 PyInstaller bundle 外**，方便安裝包拆分離線模型包與熱更新引擎程式碼。
5. **Windows 編碼防護**：PyInstaller 執行檔在繁中 Windows（`cp950`）會忽略 `PYTHONUTF8=1`，正式入口必須在啟動時明確呼叫 `sys.stdout.reconfigure(encoding="utf-8")` 與 `sys.stderr.reconfigure(encoding="utf-8")`。

## 不選的方案

- **可攜式 Python（python-build-standalone + site-packages）**：P0-03 實測可運作（104.85 MB、冷啟動 4.998 s、RTF 0.1740），但體積較大、啟動較慢、執行時產生 `.pyc`，且需額外 `.cmd` 啟動包裝，對 MCP stdio 與 Tauri sidecar 較不理想。
- **PyInstaller `--onefile`**：每次啟動需解壓 80+ MB 至 `%TEMP%`，啟動慢且易觸發公司防毒誤報。
- **全部改 Rust**：媒體與 AI 生態開發成本高；P3 視實際效能瓶頸再評估局部移至 Rust。
- **Electron＋Node 寫引擎**：語音辨識仍需外部行程，無架構優勢。

## 後續追蹤

- P1-14 產出 Inno Setup 安裝檔後，於 Windows Sandbox 或無開發環境的同事電腦（i5-4570／內顯／8 GB）完成最終實機驗證。
