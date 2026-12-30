"""Standalone sherpa-onnx CPU ASR spike for P0-03 packaging evaluation."""

from __future__ import annotations

import argparse
import json
import sys
import time
import wave
from pathlib import Path
from typing import Any

SAMPLE_RATE = 16000
VAD_WINDOW_SIZE = 512


def _load_wav_mono_16k(wav_path: Path):
    import numpy as np

    with wave.open(str(wav_path), "rb") as wf:
        sr = wf.getframerate()
        channels = wf.getnchannels()
        sampwidth = wf.getsampwidth()
        raw = wf.readframes(wf.getnframes())

    if sr != SAMPLE_RATE or channels != 1 or sampwidth != 2:
        raise ValueError(
            f"Expected 16kHz mono 16-bit PCM WAV, got {sr}Hz {channels}ch {sampwidth * 8}-bit"
        )
    samples = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    return samples, len(samples) / float(SAMPLE_RATE)


def run_smoke_test() -> dict[str, Any]:
    import numpy as np
    import sherpa_onnx

    return {
        "ok": True,
        "python": sys.version.split()[0],
        "executable": sys.executable,
        "frozen": bool(getattr(sys, "frozen", False)),
        "sherpa_onnx_version": getattr(sherpa_onnx, "__version__", "unknown"),
        "numpy_version": np.__version__,
    }


def run_asr(audio_path: Path, models_dir: Path, num_threads: int = 4) -> dict[str, Any]:
    import numpy as np
    import sherpa_onnx

    vad_model = models_dir / "silero_vad.onnx"
    paraformer_model = models_dir / "paraformer-zh-int8" / "model.int8.onnx"
    tokens_path = models_dir / "paraformer-zh-int8" / "tokens.txt"
    for p in (vad_model, paraformer_model, tokens_path):
        if not p.is_file():
            raise FileNotFoundError(f"Missing model file: {p}")

    t_start = time.perf_counter()
    samples, duration_s = _load_wav_mono_16k(audio_path)

    # Load recognizer
    t_load0 = time.perf_counter()
    recognizer = sherpa_onnx.OfflineRecognizer.from_paraformer(
        paraformer=str(paraformer_model),
        tokens=str(tokens_path),
        num_threads=int(num_threads),
        sample_rate=SAMPLE_RATE,
        feature_dim=80,
        decoding_method="greedy_search",
        provider="cpu",
    )
    model_load_s = time.perf_counter() - t_load0

    # Silero VAD segmentation
    t_vad0 = time.perf_counter()
    vad_cfg = sherpa_onnx.VadModelConfig()
    vad_cfg.silero_vad.model = str(vad_model)
    vad_cfg.silero_vad.threshold = 0.5
    vad_cfg.silero_vad.min_silence_duration = 0.25
    vad_cfg.silero_vad.min_speech_duration = 0.25
    vad_cfg.silero_vad.max_speech_duration = 10.0
    vad_cfg.silero_vad.window_size = VAD_WINDOW_SIZE
    vad_cfg.sample_rate = SAMPLE_RATE

    vad = sherpa_onnx.VoiceActivityDetector(vad_cfg, buffer_size_in_seconds=30)
    total_samples = len(samples)
    for offset in range(0, total_samples, VAD_WINDOW_SIZE):
        chunk = samples[offset : offset + VAD_WINDOW_SIZE]
        if len(chunk) < VAD_WINDOW_SIZE:
            padded = np.zeros(VAD_WINDOW_SIZE, dtype=np.float32)
            padded[: len(chunk)] = chunk
            chunk = padded
        vad.accept_waveform(chunk)
    vad.flush()

    segments: list[tuple[float, float, Any]] = []
    while not vad.empty():
        seg = vad.front
        seg_samples = np.array(seg.samples, dtype=np.float32)
        start_s = float(seg.start) / float(SAMPLE_RATE)
        end_s = start_s + float(len(seg_samples)) / float(SAMPLE_RATE)
        segments.append((start_s, end_s, seg_samples))
        vad.pop()
    vad_s = time.perf_counter() - t_vad0

    # Transcribe each VAD segment
    t_asr0 = time.perf_counter()
    texts: list[str] = []
    for _start_s, _end_s, seg_samples in segments:
        stream = recognizer.create_stream()
        stream.accept_waveform(SAMPLE_RATE, seg_samples)
        recognizer.decode_stream(stream)
        text = stream.result.text.strip()
        if text:
            texts.append(text)
    asr_s = time.perf_counter() - t_asr0

    total_s = time.perf_counter() - t_start
    full_text = " ".join(texts)
    rtf = (vad_s + asr_s) / duration_s if duration_s > 0 else 0.0

    return {
        "ok": True,
        "python": sys.version.split()[0],
        "frozen": bool(getattr(sys, "frozen", False)),
        "duration_s": round(duration_s, 3),
        "model_load_s": round(model_load_s, 3),
        "vad_s": round(vad_s, 3),
        "asr_s": round(asr_s, 3),
        "total_s": round(total_s, 3),
        "rtf": round(rtf, 4),
        "segments": len(segments),
        "char_count": len(full_text.replace(" ", "")),
        "text_preview": full_text[:180],
    }


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8")  # type: ignore[union-attr]

    parser = argparse.ArgumentParser(description="P0-03 sherpa-onnx packaging spike.")
    parser.add_argument("--smoke-test", action="store_true")
    parser.add_argument("--audio", type=Path)
    parser.add_argument("--models-dir", type=Path)
    parser.add_argument("--threads", type=int, default=4)
    args = parser.parse_args(argv)

    if args.smoke_test:
        print(json.dumps(run_smoke_test(), ensure_ascii=False))
        return 0

    if not args.audio or not args.models_dir:
        parser.error("--audio and --models-dir are required unless --smoke-test is passed.")

    result = run_asr(args.audio, args.models_dir, num_threads=args.threads)
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
