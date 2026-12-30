# ADR-0002 引擎語言與打包方式

- 狀態：提案（P0-03 驗證後改為已接受或修訂）。**2026-12-30 修訂**：語音改用 sherpa-onnx（同 AutoSub，CPU、ONNX），不再需要 CUDA；打包風險大幅降低。AutoSub 本身即是 PyInstaller onedir 成功案例，可作為方案 B 的參考。

## 背景

媒體處理生態（faster-whisper、PySceneDetect、VAD、看圖模型 SDK）以 Python 為主；但必須能打包成安裝檔，在沒有 Python 的電腦上執行，且要支援 NVIDIA GPU（CUDA 函式庫很大）與無 GPU 的電腦。

## 提案

- 引擎使用 **Python 3.11+**，以 `uv` 管理相依與鎖檔。
- 打包候選（P0-03 擇一）：
  - A. **可攜 Python（python-build-standalone）＋ 依鎖檔安裝的套件**，外加小型啟動 exe。好除錯、好更新。
  - B. **PyInstaller（onedir）**。單一資料夾，啟動快，但 CUDA 相關套件偶有打包問題。
- CUDA 執行函式庫（cuBLAS、cuDNN）以 pip 版 `nvidia-*` 套件隨附，或首次啟動依需要下載，P0-03 決定。

## 不選的方案

- 全部改 Rust：媒體 AI 生態不足，P1 速度太慢。可在 P3 視需要把效能熱點移到 Rust。
- Electron＋Node 寫引擎：語音辨識仍需外部程式，沒有優勢。
