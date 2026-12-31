# Vendored read-only from D:\AutoSub\core\asr_engine.py
"""Audio extraction (16kHz mono PCM), Silero VAD chunking, and Paraformer-zh ASR engine."""

from __future__ import annotations

import gc
import re
import shutil
import subprocess
import threading
import wave
from collections.abc import Callable
from pathlib import Path

from .adapter import (
    AlignmentConfig,
    ASRResult,
    CharTimestamp,
    get_ascii_temp_dir,
    get_default_threads,
    resolve_resource,
)
from .txt_parser import normalize_for_alignment

SAMPLE_RATE = 16000
VAD_WINDOW_SIZE = 512

_AUDIO_STREAM_RE = re.compile(r"Stream\s+#\d+:\d+.*?:\s*Audio:", re.IGNORECASE)
_SPECIAL_TOKEN_RE = re.compile(r"<(?:unk|s|/s|blank|pad|eos|bos)>", re.IGNORECASE)

_RECOGNIZER_LOCK = threading.Lock()
_RECOGNIZER_CACHE: dict[tuple[str, str, int], object] = {}


class ASRCancelledError(InterruptedError):
    """Raised when ASR processing is cancelled via cancel_event."""


def _creation_flags() -> int:
    return getattr(subprocess, "CREATE_NO_WINDOW", 0) | 0x00004000


def _check_cancel(cancel_event: threading.Event | None) -> None:
    if cancel_event is not None and cancel_event.is_set():
        raise ASRCancelledError("語音辨識已取消")


def _get_ffmpeg_exe() -> Path:
    ffmpeg = resolve_resource("resources/bin/ffmpeg.exe")
    if not ffmpeg.exists():
        raise FileNotFoundError(f"找不到內建 FFmpeg：{ffmpeg}")
    return ffmpeg


def _probe_has_audio(ffmpeg_exe: Path, media_path: Path) -> bool:
    """Quickly probe media_path with ffmpeg -hide_banner -i to check for an audio stream."""
    try:
        proc = subprocess.run(
            [str(ffmpeg_exe), "-hide_banner", "-i", str(media_path)],
            capture_output=True,
            timeout=15,
            creationflags=_creation_flags(),
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"探測音軌逾時：{media_path}") from exc
    stderr_text = proc.stderr.decode("utf-8", errors="replace")
    return bool(_AUDIO_STREAM_RE.search(stderr_text))


def extract_audio_wav(
    video_path: str | Path,
    out_wav_path: str | Path,
    cancel_event: threading.Event | None = None,
) -> Path:
    """Extract 16 kHz mono 16-bit PCM WAV from video_path into out_wav_path."""
    _check_cancel(cancel_event)
    src = Path(video_path)
    if not src.exists():
        raise FileNotFoundError(f"找不到影片或音訊檔案：{src}")

    ffmpeg_exe = _get_ffmpeg_exe()
    if not _probe_has_audio(ffmpeg_exe, src):
        raise RuntimeError("影片不含音軌，無法進行語音辨識對齊")

    dst = Path(out_wav_path)
    dst.parent.mkdir(parents=True, exist_ok=True)

    cmd = [
        str(ffmpeg_exe),
        "-y",
        "-nostats",
        "-loglevel",
        "error",
        "-threads",
        "2",
        "-i",
        str(src),
        "-vn",
        "-ac",
        "1",
        "-ar",
        str(SAMPLE_RATE),
        "-acodec",
        "pcm_s16le",
        str(dst),
    ]
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        creationflags=_creation_flags(),
    )
    stderr_chunks: list[bytes] = []
    max_stderr_bytes = 65536
    stderr_total = 0

    def _drain_stderr() -> None:
        nonlocal stderr_total
        pipe = proc.stderr
        if pipe is None:
            return
        try:
            while True:
                chunk = pipe.read(4096)
                if not chunk:
                    break
                if stderr_total < max_stderr_bytes:
                    keep = chunk[: max_stderr_bytes - stderr_total]
                    stderr_chunks.append(keep)
                    stderr_total += len(keep)
        except OSError:
            pass

    drain_thread = threading.Thread(target=_drain_stderr, daemon=True)
    drain_thread.start()

    try:
        while proc.poll() is None:
            if cancel_event is not None and cancel_event.is_set():
                proc.terminate()
                try:
                    proc.wait(timeout=2.0)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    try:
                        proc.wait(timeout=2.0)
                    except subprocess.TimeoutExpired:
                        pass
                raise ASRCancelledError("音訊擷取已取消")
            threading.Event().wait(0.05)

        proc.wait()
        drain_thread.join(timeout=1.0)
    finally:
        if proc.stderr is not None:
            try:
                proc.stderr.close()
            except OSError:
                pass
        drain_thread.join(timeout=0.5)

    stderr_bytes = b"".join(stderr_chunks)
    if proc.returncode != 0 or not dst.exists():
        err_msg = stderr_bytes.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"FFmpeg 擷取音訊失敗：{err_msg[-400:]}")
    return dst


def load_wav_mono_16k(wav_path: str | Path) -> tuple[object, float]:
    """Read 16 kHz mono PCM WAV into normalized float32 numpy array and duration in seconds."""
    import numpy as np  # Lazy import

    with wave.open(str(wav_path), "rb") as wf:
        sr = wf.getframerate()
        channels = wf.getnchannels()
        sampwidth = wf.getsampwidth()
        n_frames = wf.getnframes()
        raw_frames = wf.readframes(n_frames)

    if sr != SAMPLE_RATE or channels != 1 or sampwidth != 2:
        raise ValueError(
            f"WAV 格式必須為 {SAMPLE_RATE}Hz 單聲道 16-bit PCM，"
            f"實際為 {sr}Hz {channels}ch {sampwidth * 8}-bit"
        )

    samples = np.frombuffer(raw_frames, dtype=np.int16).astype(np.float32) / 32768.0
    duration = float(len(samples)) / float(SAMPLE_RATE)
    return samples, duration


def detect_speech_segments(
    samples,
    sample_rate: int = SAMPLE_RATE,
    threshold: float = 0.5,
    min_silence_duration: float = 0.25,
    min_speech_duration: float = 0.25,
    max_speech_duration: float = 10.0,
    cancel_event: threading.Event | None = None,
) -> list[tuple[float, float, object]]:
    """Run Silero VAD on float32 audio samples, returning [(start_s, end_s, seg_samples), ...]."""
    import numpy as np  # Lazy import
    import sherpa_onnx  # Lazy import

    _check_cancel(cancel_event)
    vad_model = resolve_resource("resources/models/silero_vad.onnx")
    if not vad_model.exists():
        raise FileNotFoundError(f"找不到 Silero VAD 模型：{vad_model}")

    vad_cfg = sherpa_onnx.VadModelConfig()
    vad_cfg.silero_vad.model = str(vad_model)
    vad_cfg.silero_vad.threshold = float(threshold)
    vad_cfg.silero_vad.min_silence_duration = float(min_silence_duration)
    vad_cfg.silero_vad.min_speech_duration = float(min_speech_duration)
    vad_cfg.silero_vad.max_speech_duration = float(max_speech_duration)
    vad_cfg.silero_vad.window_size = VAD_WINDOW_SIZE
    vad_cfg.sample_rate = int(sample_rate)

    vad = sherpa_onnx.VoiceActivityDetector(vad_cfg, buffer_size_in_seconds=30)

    total = len(samples)
    for offset in range(0, total, VAD_WINDOW_SIZE):
        _check_cancel(cancel_event)
        chunk = samples[offset : offset + VAD_WINDOW_SIZE]
        if len(chunk) < VAD_WINDOW_SIZE:
            padded = np.zeros(VAD_WINDOW_SIZE, dtype=np.float32)
            padded[: len(chunk)] = chunk
            chunk = padded
        vad.accept_waveform(chunk)
    vad.flush()

    segments: list[tuple[float, float, object]] = []
    while not vad.empty():
        seg = vad.front
        seg_samples = np.array(seg.samples, dtype=np.float32)
        start_s = float(seg.start) / float(sample_rate)
        end_s = start_s + float(len(seg_samples)) / float(sample_rate)
        segments.append((start_s, end_s, seg_samples))
        vad.pop()

    # Fallback: if VAD found 0 segments on non-silent audio,
    # slice into 10s chunks with 0.5s overlap.
    if not segments and total > 0:
        max_abs = float(np.max(np.abs(samples)))
        rms = float(np.sqrt(np.mean(samples * samples)))
        if max_abs > 1e-3 or rms > 1e-4:
            chunk_len = int(10.0 * sample_rate)
            stride = int(9.5 * sample_rate)
            pos = 0
            while pos < total:
                end_pos = min(total, pos + chunk_len)
                seg_samples = samples[pos:end_pos]
                if len(seg_samples) >= int(0.1 * sample_rate):
                    segments.append(
                        (
                            float(pos) / float(sample_rate),
                            float(end_pos) / float(sample_rate),
                            seg_samples,
                        )
                    )
                if end_pos >= total:
                    break
                pos += stride

    return segments


def _get_paraformer_recognizer(num_threads: int):
    """Lazily load and cache OfflineRecognizer.from_paraformer."""
    import sherpa_onnx  # Lazy import

    model_path = resolve_resource("resources/models/paraformer-zh-int8/model.int8.onnx")
    tokens_path = resolve_resource("resources/models/paraformer-zh-int8/tokens.txt")
    if not model_path.exists():
        raise FileNotFoundError(f"找不到 Paraformer 模型：{model_path}")
    if not tokens_path.exists():
        raise FileNotFoundError(f"找不到 Paraformer 詞彙表：{tokens_path}")

    key = (str(model_path), str(tokens_path), int(num_threads))
    with _RECOGNIZER_LOCK:
        rec = _RECOGNIZER_CACHE.get(key)
        if rec is None:
            rec = sherpa_onnx.OfflineRecognizer.from_paraformer(
                paraformer=str(model_path),
                tokens=str(tokens_path),
                num_threads=int(num_threads),
                sample_rate=SAMPLE_RATE,
                feature_dim=80,
                decoding_method="greedy_search",
                provider="cpu",
            )
            _RECOGNIZER_CACHE[key] = rec
        return rec


def clear_recognizer_cache() -> None:
    """Release cached ASR recognizer instances and collect garbage."""
    with _RECOGNIZER_LOCK:
        _RECOGNIZER_CACHE.clear()
    gc.collect()


def strip_paraformer_token(token: str) -> str:
    """Strip Paraformer special markers (<unk>, <s>, </s>, <blank>, @@) and whitespace."""
    cleaned = _SPECIAL_TOKEN_RE.sub("", token)
    cleaned = cleaned.replace("@@", "").strip()
    return cleaned


def clean_paraformer_token(token: str) -> str:
    """Strip Paraformer special markers and normalize for alignment."""
    cleaned = strip_paraformer_token(token)
    if not cleaned:
        return ""
    return normalize_for_alignment(cleaned)


def _decode_segment_tokens(
    recognizer,
    seg_start: float,
    seg_end: float,
    seg_samples,
) -> tuple[list[CharTimestamp], str]:
    """Decode one VAD segment into 1-char-per-entry CharTimestamp items."""
    stream = recognizer.create_stream()
    stream.accept_waveform(SAMPLE_RATE, seg_samples)
    recognizer.decode_stream(stream)
    result = stream.result

    tokens = list(getattr(result, "tokens", []) or [])
    timestamps = list(getattr(result, "timestamps", []) or [])
    raw_text = str(getattr(result, "text", "") or "").strip()

    if not tokens:
        return [], raw_text

    seg_dur = max(0.05, seg_end - seg_start)
    if not timestamps:
        step = seg_dur / float(len(tokens))
        paired = [(tok, idx * step) for idx, tok in enumerate(tokens)]
    else:
        n = min(len(tokens), len(timestamps))
        paired = [(tokens[i], float(timestamps[i])) for i in range(n)]

    # Filter out special/empty tokens while keeping display casing, digits, and symbols (e.g. '%').
    filtered: list[tuple[str, float]] = []
    for raw_tok, t_rel in paired:
        disp_tok = strip_paraformer_token(raw_tok)
        if disp_tok:
            filtered.append((disp_tok, max(0.0, t_rel)))

    chars: list[CharTimestamp] = []
    count = len(filtered)
    prev_end = seg_start
    for idx, (disp_tok, t_rel) in enumerate(filtered):
        n_chars = len(disp_tok)
        tok_start = seg_start + t_rel
        if idx > 0 and tok_start < prev_end:
            tok_start = prev_end

        min_tok_span = 0.002 * n_chars
        if idx + 1 < count:
            next_start = seg_start + filtered[idx + 1][1]
            if next_start > tok_start:
                tok_end = min(next_start, tok_start + 0.28 * n_chars)
            else:
                tok_end = tok_start + max(0.005, min_tok_span)
        else:
            if seg_end > tok_start:
                tok_end = min(seg_end, tok_start + 0.30 * n_chars)
            else:
                tok_end = tok_start + max(0.05, min_tok_span)

        if tok_end <= tok_start:
            tok_end = tok_start + max(0.002, min_tok_span)
        prev_end = tok_end

        def _norm_single_char(ch: str) -> str:
            if ch.isascii():
                return ch.lower()
            norm = normalize_for_alignment(ch)
            return norm if norm else ch

        # Expand multi-character tokens (e.g. English words, numbers) 1-to-1
        if n_chars == 1:
            chars.append(
                CharTimestamp(
                    char=_norm_single_char(disp_tok),
                    start=tok_start,
                    end=tok_end,
                    display_char=disp_tok,
                    continuing=False,
                )
            )
        else:
            span = tok_end - tok_start
            step = span / float(n_chars)
            for c_i, ch in enumerate(disp_tok):
                c_start = tok_start + c_i * step
                c_end = tok_end if c_i == n_chars - 1 else (tok_start + (c_i + 1) * step)
                chars.append(
                    CharTimestamp(
                        char=_norm_single_char(ch),
                        start=c_start,
                        end=c_end,
                        display_char=ch,
                        continuing=(c_i > 0),
                    )
                )

    return chars, raw_text


def transcribe_wav(
    wav_path: str | Path,
    config: AlignmentConfig | None = None,
    cancel_event: threading.Event | None = None,
    progress_cb: Callable[[float, str], None] | None = None,
) -> ASRResult:
    """Run Silero VAD + Paraformer-zh INT8 on a 16 kHz mono WAV file."""
    cfg = config or AlignmentConfig()
    num_threads = (
        int(cfg.num_threads)
        if cfg.num_threads is not None
        else get_default_threads(cfg.max_threads)
    )
    num_threads = max(1, min(4, num_threads))

    if progress_cb:
        progress_cb(0.10, "正在進行語音活動偵測 (Silero VAD)...")
    samples, duration = load_wav_mono_16k(wav_path)
    segments = detect_speech_segments(samples, SAMPLE_RATE, cancel_event=cancel_event)

    _check_cancel(cancel_event)
    if progress_cb:
        progress_cb(0.25, "正在載入 Paraformer 語音辨識模型...")
    recognizer = _get_paraformer_recognizer(num_threads)

    all_chars: list[CharTimestamp] = []
    raw_texts: list[str] = []
    vad_ranges: list[tuple[float, float]] = [(s, e) for s, e, _ in segments]

    total_segs = max(1, len(segments))
    for seg_idx, (seg_start, seg_end, seg_samples) in enumerate(segments):
        _check_cancel(cancel_event)
        seg_chars, seg_raw = _decode_segment_tokens(recognizer, seg_start, seg_end, seg_samples)

        # Deduplicate overlap regions (e.g. 0.5s-overlapping fallback chunks) at midpoint
        left_cut: float | None = None
        if seg_idx > 0:
            prev_end = segments[seg_idx - 1][1]
            if prev_end > seg_start + 0.05:
                left_cut = (prev_end + seg_start) * 0.5
        right_cut: float | None = None
        if seg_idx + 1 < len(segments):
            next_start = segments[seg_idx + 1][0]
            if seg_end > next_start + 0.05:
                right_cut = (seg_end + next_start) * 0.5

        if left_cut is not None or right_cut is not None:
            kept_chars: list[CharTimestamp] = []
            keep_group = True
            for ch in seg_chars:
                if not ch.continuing:
                    keep_group = True
                    if left_cut is not None and ch.start < left_cut:
                        keep_group = False
                    if right_cut is not None and ch.start >= right_cut:
                        keep_group = False
                if keep_group:
                    kept_chars.append(ch)
            seg_chars = kept_chars

        if all_chars and seg_chars:
            if seg_chars[0].start < all_chars[-1].start:
                shift = all_chars[-1].end - seg_chars[0].start
                if shift > 0.0:
                    for ch in seg_chars:
                        ch.start += shift
                        ch.end += shift
            elif all_chars[-1].end > seg_chars[0].start:
                all_chars[-1].end = max(all_chars[-1].start + 1e-4, seg_chars[0].start)

        all_chars.extend(seg_chars)
        if seg_raw:
            raw_texts.append(seg_raw)
        if progress_cb:
            frac = 0.30 + 0.60 * (float(seg_idx + 1) / float(total_segs))
            progress_cb(frac, f"語音辨識中 ({seg_idx + 1}/{len(segments)})...")

    return ASRResult(
        chars=all_chars,
        raw_text=" ".join(raw_texts),
        duration=duration,
        vad_segments=vad_ranges,
    )


def run_asr(
    media_path: str | Path,
    config: AlignmentConfig | None = None,
    cancel_event: threading.Event | None = None,
    progress_cb: Callable[[float, str], None] | None = None,
    cached_wav_path: str | Path | None = None,
) -> ASRResult:
    """Extract 16kHz mono WAV (unless cached_wav_path is provided) and run VAD + Paraformer ASR."""
    _check_cancel(cancel_event)
    temp_dir: Path | None = None
    try:
        if cached_wav_path is not None:
            wav_path = Path(cached_wav_path)
            if not wav_path.exists():
                if progress_cb:
                    progress_cb(0.02, "正在擷取 16kHz 音軌...")
                extract_audio_wav(media_path, wav_path, cancel_event=cancel_event)
        else:
            temp_dir = get_ascii_temp_dir(prefix="autosub_asr_")
            wav_path = temp_dir / "audio_16k.wav"
            if progress_cb:
                progress_cb(0.02, "正在擷取 16kHz 音軌...")
            extract_audio_wav(media_path, wav_path, cancel_event=cancel_event)

        return transcribe_wav(
            wav_path,
            config=config,
            cancel_event=cancel_event,
            progress_cb=progress_cb,
        )
    finally:
        if temp_dir is not None:
            shutil.rmtree(temp_dir, ignore_errors=True)
