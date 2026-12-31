# P0-09 技術驗證：配音對齊、雙路徑長片台詞抽取與 ONNX 記憶體釋放

- 日期：2026-12-31
- 狀態：完成
- 產出：
  - `engine/shorts_studio/vendor/autosub/{__init__.py,adapter.py,aligner.py,asr_engine.py,txt_parser.py}`（唯讀複製自 `D:\AutoSub\core\{aligner,asr_engine,txt_parser}.py`，絕不修改 `D:\AutoSub`）
  - `spikes/align-ocr/{pipeline.py,run_spike.py}`
  - `engine/tests/test_align_ocr_spike.py`

## 1. AutoSub 引擎移植與資源轉接（`vendor/autosub/`）

1. **零外部相依**：`shorts_studio.vendor.autosub` 改寫原 `from core.*` 匯入為相對匯入（`.adapter`、`.txt_parser`），不需將 `D:\AutoSub` 加入 `sys.path`。
2. **路徑與執行緒轉接（`adapter.py`）**：
   - `resources/bin/ffmpeg.exe` → `vendor/ffmpeg/ffmpeg.exe`（支援 `SHORTS_STUDIO_FFMPEG_DIR` 覆寫）。
   - `resources/models/*` → `models/*` 或 `vendor/models/*`（支援 `SHORTS_STUDIO_MODELS_DIR` 覆寫）。
   - `get_default_threads()` 與 `AlignmentConfig.max_threads` 硬性上限 `<= 4`；`ffmpeg` 子行程一律套用 `BELOW_NORMAL_PRIORITY_CLASS`（`0x00004000`）與 `-threads 2`。
3. **ONNX Session 釋放**：`asr_engine.clear_recognizer_cache()` 清除 `_RECOGNIZER_CACHE` 後立即執行 `gc.collect()`。

## 2. 中文強制對齊與多檔拼接實測

- 測試音檔：
  - `engine/tests/fixtures/generated/voiceover_60s_zh.wav`（60.00s，16 kHz 單聲道 PCM，21 段中文旁白＋2 句超出 60 秒截斷之尾句，對照 Silero VAD 語音起訖邊界）
  - `engine/tests/fixtures/generated/voiceover_short.mp3`（12.00s 音訊擷取、無聲片段補間與多段 MP3 拼接 `gap_ms=180`）
  - `dataset/cache/01 腳本/第5期/1215-外送鬼訂單AI/`（驗證快取 `.txt` 與 `.srt` 解析；因 `build_dataset.py` 略過大於 5 MB 之影音檔，本機無 MP3 時於測試內優雅跳過音訊比對）

| 指標 | 實測數值 | 規格門檻 |
|---|---|---|
| 60 秒中文對齊起點誤差中位數 | **80.0 ms**（最大 120.0 ms） | `<= 100 ms` |
| 60 秒中文對齊終點誤差中位數 | **100.0 ms**（最大 156.0 ms） | `<= 100 ms` |
| 推論執行緒數 | **4** | `<= 4` |
| 60 秒音檔牆鐘時間 | **10.457 s**（RTF ≈ 0.174） | — |
| 基準 RSS（載入前） | **64.57 MB** | — |
| 峰值 RSS（Paraformer INT8 推論中） | **402.57 MB** | `<= 700 MB` |
| 卸載後 RSS（`clear_recognizer_cache()` + `gc.collect()`） | **123.17 MB** | `<= 150 MB` |

> 註：`voiceover_short.mp3` 為純合成正弦波音調，`silero_vad.onnx` 會觸發 AutoSub 內建「非靜音無語音時切 10s 重疊段」退路機制；真實人聲則以 `voiceover_60s_zh.wav` 與語音片段拼接驗證 Silero VAD 分段與強制對齊。

## 3. 長片台詞雙路徑驗證（`spikes/align-ocr/pipeline.py`）

| 路徑 | 適用情境 | 實測表現 |
|---|---|---|
| **Path A（既有 SRT 優先）** | 同資料夾已附 `.srt` | 直接解析時間碼並於 `y=0.78..0.95` 抽樣 10 幀（`ffmpeg` 一次多輸入 `vstack` 輸出灰階條），定位 `burned_sub_box = {x: 0.0, y: 0.8117, w: 1.0, h: 0.135}`（對照 `expected.json` `{y: 0.80, h: 0.12}` 重疊度高），總耗時 **1.531 s**（`< 2 s`）。 |
| **Path B（無 SRT 退路）** | 無 `.srt` 檔（如三國暗影錄） | 單次順序管線裁切底部字幕條（`y=0.78..0.95`，2 fps 灰階）以亮度＋高亮像素變化偵測字幕切換點（`detect_subtitle_strip_transitions`），並以 `sherpa-onnx`（4 執行緒）對齊過濾非旁白標記後的劇本台詞；對齊完成後立即卸載 ONNX，峰值 RSS **412.31 MB**、卸載後 **126.84 MB**。 |

## 4. P1 整合建議

1. `media/lines.py` 與 `media/align.py` 直接複用 `shorts_studio.vendor.autosub` 與 `spikes/align-ocr/pipeline.py` 定案的 `concat_audio_segments`、`detect_burned_sub_box` 與 `detect_subtitle_strip_transitions`。
2. 每次配音或長片對齊結束皆以 `try ... finally: clear_recognizer_cache()` 確保舊電腦（i5-4570 / 8 GB RAM）常駐待機記憶體維持於 `<= 150 MB`。
