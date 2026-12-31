"""TDD tests for P0-09: AutoSub vendor alignment, dual-path OCR, and ONNX memory release."""

from __future__ import annotations

import gc
import importlib.util
import json
import os
import statistics
import subprocess
import sys
import time
from pathlib import Path
from typing import Any
from unittest import mock

import numpy as np
import psutil
import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURES_DIR = REPO_ROOT / "engine" / "tests" / "fixtures" / "generated"
SPIKE_DIR = REPO_ROOT / "spikes" / "align-ocr"
FFMPEG_EXE = REPO_ROOT / "vendor" / "ffmpeg" / "ffmpeg.exe"

if str(SPIKE_DIR) not in sys.path:
    sys.path.insert(0, str(SPIKE_DIR))


def _load_spike_pipeline() -> Any:
    if "pipeline" in sys.modules:
        return sys.modules["pipeline"]
    spec = importlib.util.spec_from_file_location("pipeline", SPIKE_DIR / "pipeline.py")
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["pipeline"] = mod
    spec.loader.exec_module(mod)
    return mod


def _creation_flags() -> int:
    return getattr(subprocess, "CREATE_NO_WINDOW", 0) | 0x00004000


def test_autosub_vendor_imports_and_resource_mapping() -> None:
    for p in sys.path:
        assert "autosub" not in p.lower() or "shorts_studio" in p.lower(), (
            f"External AutoSub path must not be on sys.path: {p}"
        )

    from shorts_studio.vendor.autosub import adapter, aligner, asr_engine, txt_parser

    ffmpeg_path = adapter.resolve_resource("resources/bin/ffmpeg.exe")
    vad_path = adapter.resolve_resource("resources/models/silero_vad.onnx")
    paraformer_path = adapter.resolve_resource(
        "resources/models/paraformer-zh-int8/model.int8.onnx"
    )

    assert ffmpeg_path == REPO_ROOT / "vendor" / "ffmpeg" / "ffmpeg.exe"
    assert ffmpeg_path.is_file()
    assert vad_path == REPO_ROOT / "vendor" / "models" / "silero_vad.onnx"
    assert vad_path.is_file()
    expected_paraformer = REPO_ROOT / "vendor" / "models" / "paraformer-zh-int8" / "model.int8.onnx"
    assert paraformer_path == expected_paraformer
    assert paraformer_path.is_file()

    assert adapter.get_default_threads(8) <= 4
    assert adapter.AlignmentConfig().max_threads <= 4

    assert hasattr(aligner, "align_script")
    assert hasattr(txt_parser, "parse_txt_text")

    asr_engine._RECOGNIZER_CACHE[("dummy", "dummy", 1)] = object()
    with mock.patch("gc.collect", wraps=gc.collect) as collect_spy:
        asr_engine.clear_recognizer_cache()
        assert collect_spy.called
    assert len(asr_engine._RECOGNIZER_CACHE) == 0


def test_audio_extraction_vad_and_multi_segment_concat(tmp_path: Path) -> None:
    pipeline = _load_spike_pipeline()
    concat_audio_segments = pipeline.concat_audio_segments
    from shorts_studio.vendor.autosub.asr_engine import (
        detect_speech_segments,
        extract_audio_wav,
        load_wav_mono_16k,
    )

    mp3_path = FIXTURES_DIR / "voiceover_short.mp3"
    assert mp3_path.is_file()

    extracted_wav = tmp_path / "extracted.wav"
    extract_audio_wav(mp3_path, extracted_wav)
    assert extracted_wav.is_file()

    samples, duration = load_wav_mono_16k(extracted_wav)
    assert 11.5 <= duration <= 12.5

    # Pure sine tone triggers AutoSub's non-silent chunk fallback in detect_speech_segments
    vad_segs = detect_speech_segments(samples, 16000)
    assert len(vad_segs) >= 1
    assert vad_segs[0][0] == 0.0
    assert vad_segs[-1][1] >= 11.5

    # Verify the 4 tone windows against expected.json via RMS energy
    expected_segs = json.loads((FIXTURES_DIR / "expected.json").read_text(encoding="utf-8"))[
        "voiceover_short"
    ]["segments_ms"]
    arr = np.asarray(samples, dtype=np.float32)
    for exp in expected_segs:
        lo = int((exp["start_ms"] / 1000.0 + 0.1) * 16000)
        hi = int((exp["end_ms"] / 1000.0 - 0.1) * 16000)
        rms = float(np.sqrt(np.mean(arr[lo:hi] ** 2)))
        assert rms > 0.05

    # Multi-segment MP3 concatenation with 180 ms gap
    part1 = tmp_path / "part1.mp3"
    part2 = tmp_path / "part2.mp3"
    subprocess.run(
        [
            str(FFMPEG_EXE),
            "-y",
            "-loglevel",
            "error",
            "-threads",
            "2",
            "-i",
            str(mp3_path),
            "-ss",
            "0.4",
            "-t",
            "2.3",
            "-c:a",
            "libmp3lame",
            "-b:a",
            "64k",
            str(part1),
        ],
        check=True,
        creationflags=_creation_flags(),
    )
    subprocess.run(
        [
            str(FFMPEG_EXE),
            "-y",
            "-loglevel",
            "error",
            "-threads",
            "2",
            "-i",
            str(mp3_path),
            "-ss",
            "2.9",
            "-t",
            "2.8",
            "-c:a",
            "libmp3lame",
            "-b:a",
            "64k",
            str(part2),
        ],
        check=True,
        creationflags=_creation_flags(),
    )

    concat_wav = tmp_path / "concat.wav"
    concat_audio_segments([part1, part2], concat_wav, gap_ms=180)
    assert concat_wav.is_file()

    c_samples, c_dur = load_wav_mono_16k(concat_wav)
    assert 5.0 <= c_dur <= 5.6
    c_arr = np.asarray(c_samples, dtype=np.float32)
    # Gap inserted around ~2.30..2.48s should be near silent
    gap_rms = float(np.sqrt(np.mean(c_arr[int(2.34 * 16000) : int(2.44 * 16000)] ** 2)))
    assert gap_rms < 0.01

    # Also verify Silero VAD detects >= 2 real speech segments on concatenated Chinese speech MP3s
    sp1 = tmp_path / "sp1.mp3"
    sp2 = tmp_path / "sp2.mp3"
    zh_wav = FIXTURES_DIR / "voiceover_60s_zh.wav"
    for ss, dur, out_p in ((0.2, 4.1, sp1), (5.0, 3.8, sp2)):
        subprocess.run(
            [
                str(FFMPEG_EXE),
                "-y",
                "-loglevel",
                "error",
                "-threads",
                "2",
                "-i",
                str(zh_wav),
                "-ss",
                str(ss),
                "-t",
                str(dur),
                "-c:a",
                "libmp3lame",
                "-b:a",
                "64k",
                str(out_p),
            ],
            check=True,
            creationflags=_creation_flags(),
        )
    speech_concat = tmp_path / "speech_concat.wav"
    concat_audio_segments([sp1, sp2], speech_concat, gap_ms=300)
    sc_samples, _ = load_wav_mono_16k(speech_concat)
    sc_vad = detect_speech_segments(sc_samples, 16000)
    assert len(sc_vad) >= 2


def test_chinese_forced_alignment_accuracy_and_memory_release() -> None:
    pipeline = _load_spike_pipeline()
    align_narration_lines = pipeline.align_narration_lines
    from shorts_studio.vendor.autosub.adapter import AlignmentConfig
    from shorts_studio.vendor.autosub.asr_engine import (
        _RECOGNIZER_CACHE,
        clear_recognizer_cache,
        detect_speech_segments,
        load_wav_mono_16k,
    )

    clear_recognizer_cache()
    proc = psutil.Process(os.getpid())
    baseline_rss_mb = proc.memory_info().rss / (1024.0 * 1024.0)

    wav_path = FIXTURES_DIR / "voiceover_60s_zh.wav"
    assert wav_path.is_file()

    # 21 spoken clauses in voiceover_60s_zh.wav + 2 trailing unaligned lines (audio trimmed at 60s)
    spoken_cues = [
        "如果有一天，你在深夜的舊驛站等最後一班車。",
        "月台上的時鐘明明停在十一點四十五分，",
        "遠方的鐵軌卻傳來輕微的震動聲。",
        "你以為是末班車終於進站，",
        "可是濃霧散開之後，",
        "出現在眼前的並不是列車。",
        "而是一盞昏黃的紙燈籠，",
        "靜靜地懸浮在半空中，",
        "緩緩朝你的方向飄了過來。",
        "你試著轉身離開，",
        "卻發現身後的樓梯不見了，",
        "只剩下無止盡的灰色月台。",
        "燈籠越來越近，",
        "裡面的影子似乎正在對你低聲說話。",
        "你聽不清楚那句話的內容，",
        "只感覺四周的空氣忽然變得非常冰冷。",
        "就在你伸手想擋住燈光的那一瞬間，",
        "手腕上的手錶突然倒轉了一格。",
        "遠處的鐘聲再次響起，",
        "這一次，",
        "你清楚地看見月台盡頭站著一個人影。",
    ]
    trailing_cues = [
        "他手裡也提著一模一樣的紙燈籠，正緩緩地朝你點了點頭。",
        "你還來不及開口問他是誰，眼前的燈火就忽然熄滅了。",
    ]

    samples, _ = load_wav_mono_16k(wav_path)
    vad_segs = detect_speech_segments(samples, 16000)
    assert len(vad_segs) == len(spoken_cues)

    cfg = AlignmentConfig(gap_fill_enabled=False, max_threads=4)
    items, stats = align_narration_lines(
        spoken_cues + trailing_cues,
        wav_path,
        config=cfg,
        cleanup_onnx=True,
    )

    assert len(items) == len(spoken_cues) + len(trailing_cues)
    assert len(_RECOGNIZER_CACHE) == 0

    start_errors_ms: list[float] = []
    end_errors_ms: list[float] = []
    for idx, (vad_start, vad_end, _) in enumerate(vad_segs):
        item = items[idx]
        assert item.status == "accurate", f"Cue {idx} unexpectedly unaligned: {item.text}"
        assert item.start is not None and item.end is not None
        start_errors_ms.append(round(abs(item.start - vad_start) * 1000.0, 3))
        end_errors_ms.append(round(abs(item.end - vad_end) * 1000.0, 3))

    median_start_err_ms = statistics.median(start_errors_ms)
    median_end_err_ms = statistics.median(end_errors_ms)
    assert median_start_err_ms <= 100.0, (
        f"Median start error too high: {median_start_err_ms:.1f} ms"
    )
    assert median_end_err_ms <= 100.0, f"Median end error too high: {median_end_err_ms:.1f} ms"

    # Trailing clauses beyond 60s trim must not fabricate bogus alignments
    assert any(it.status == "unaligned" for it in items[len(spoken_cues) :])

    # In-process memory release check (shared pytest process may have pre-warmed RSS)
    assert stats["peak_rss_mb"] <= 700.0
    assert stats["post_unload_rss_mb"] < stats["peak_rss_mb"] - 50.0
    assert stats["post_unload_rss_mb"] <= baseline_rss_mb + 100.0

    # Isolated subprocess check (matches clean engine runtime RSS without prior test imports)
    proc_res = subprocess.run(
        [sys.executable, str(SPIKE_DIR / "run_spike.py")],
        cwd=str(REPO_ROOT / "engine"),
        capture_output=True,
        text=True,
        check=True,
        creationflags=_creation_flags(),
    )
    sub_data = json.loads(proc_res.stdout)
    zh_stats = sub_data["alignment_60s_zh"]
    assert zh_stats["baseline_rss_mb"] <= 150.0
    assert zh_stats["peak_rss_mb"] <= 700.0
    assert zh_stats["post_unload_rss_mb"] <= 150.0
    assert zh_stats["post_unload_rss_mb"] < zh_stats["peak_rss_mb"] - 150.0
    assert sub_data["path_b"]["stats"]["peak_rss_mb"] <= 700.0
    assert sub_data["path_b"]["stats"]["post_unload_rss_mb"] <= 150.0


def test_waisong_cache_alignment_if_audio_present() -> None:
    pipeline = _load_spike_pipeline()
    align_narration_lines = pipeline.align_narration_lines
    parse_srt_file = pipeline.parse_srt_file
    from shorts_studio.vendor.autosub.adapter import AlignmentConfig
    from shorts_studio.vendor.autosub.txt_parser import parse_txt_file

    waisong_dir = REPO_ROOT / "dataset" / "cache" / "01 腳本" / "第5期" / "1215-外送鬼訂單AI"
    txt_path = waisong_dir / "外送鬼訂單AI-shorts-01.txt"
    srt_path = waisong_dir / "外送鬼訂單AI-shorts-01-1214(1)_sub.srt"
    if not txt_path.is_file() or not srt_path.is_file():
        pytest.skip("外送鬼訂單 cached txt/srt not present locally")

    parsed = parse_txt_file(txt_path)
    srt_items = parse_srt_file(srt_path)
    assert len(parsed.cues) >= 20
    assert len(srt_items) >= 20

    mp3_candidates = list(waisong_dir.glob("*.mp3")) + list(waisong_dir.glob("*.MP3"))
    env_mp3 = os.environ.get("SHORTS_STUDIO_WAISONG_MP3")
    if env_mp3 and Path(env_mp3).is_file():
        mp3_candidates.append(Path(env_mp3))

    if not mp3_candidates:
        pytest.skip("外送鬼訂單 MP3 not cached locally (build_dataset skipped media >5MB)")

    items, _stats = align_narration_lines(
        [c.text for c in parsed.cues if c.text != "EP01-口白"],
        mp3_candidates[0],
        config=AlignmentConfig(max_threads=4),
        cleanup_onnx=True,
    )
    aligned = [it for it in items if it.start is not None and it.end is not None]
    assert len(aligned) >= len(srt_items) - 2
    n = min(len(aligned), len(srt_items))
    med_start = statistics.median(
        abs(aligned[i].start - srt_items[i].start) * 1000.0  # type: ignore[operator]
        for i in range(n)
    )
    med_end = statistics.median(
        abs(aligned[i].end - srt_items[i].end) * 1000.0  # type: ignore[operator]
        for i in range(n)
    )
    assert med_start <= 100.0
    assert med_end <= 100.0


def test_dual_path_longform_lines(tmp_path: Path) -> None:
    pipeline = _load_spike_pipeline()
    detect_subtitle_strip_transitions = pipeline.detect_subtitle_strip_transitions
    extract_longform_lines_path_a = pipeline.extract_longform_lines_path_a
    extract_longform_lines_path_b = pipeline.extract_longform_lines_path_b
    from shorts_studio.vendor.autosub.asr_engine import _RECOGNIZER_CACHE

    master_mp4 = FIXTURES_DIR / "master_16x9.mp4"
    expected_sub = json.loads((FIXTURES_DIR / "expected.json").read_text(encoding="utf-8"))[
        "master_16x9"
    ]["burned_sub_box"]

    # Path A: Instant SRT load + ~10 frame sample bottom-box localization in < 2s
    srt_path = tmp_path / "master.srt"
    srt_path.write_text(
        "1\n00:00:00,200 --> 00:00:02,800\n第一段旁白台詞\n\n"
        "2\n00:00:03,200 --> 00:00:05,800\n第二段旁白台詞\n\n"
        "3\n00:00:06,200 --> 00:00:08,800\n第三段旁白台詞\n",
        encoding="utf-8",
    )
    t0 = time.perf_counter()
    res_a = extract_longform_lines_path_a(master_mp4, srt_path, num_samples=10)
    elapsed_a = time.perf_counter() - t0

    assert elapsed_a < 2.0, f"Path A took too long: {elapsed_a:.2f}s"
    assert res_a["source"] == "srt"
    assert len(res_a["lines"]) == 3
    box_a = res_a["burned_sub_box"]
    assert 0.75 <= box_a["y"] <= 0.85
    assert 0.06 <= box_a["h"] <= 0.20
    # Must overlap expected y=0.80..0.92
    exp_top = expected_sub["y"]
    exp_bot = expected_sub["y"] + expected_sub["h"]
    box_top = box_a["y"]
    box_bot = box_a["y"] + box_a["h"]
    overlap = max(0.0, min(exp_bot, box_bot) - max(exp_top, box_top))
    assert overlap >= 0.06, f"Path A burned_sub_box {box_a} did not overlap {expected_sub}"

    # Path B: Create synthetic 15s 16:9 video with changing subtitle strip + Chinese speech
    synth_video = tmp_path / "synth_longform.mp4"
    zh_wav = FIXTURES_DIR / "voiceover_60s_zh.wav"
    filter_complex = (
        "color=c=0x1e293b:s=1280x720:r=15:d=15,"
        "drawbox=x=0:y=576:w=1280:h=86:color=black@0.8:t=fill,"
        "drawbox=x=240:y=600:w=780:h=22:color=white@0.95:t=fill:enable='between(t,0.2,4.3)',"
        "drawbox=x=200:y=600:w=880:h=22:color=white@0.95:t=fill:enable='between(t,5.0,8.7)',"
        "drawbox=x=300:y=600:w=680:h=22:color=white@0.95:t=fill:enable='between(t,8.8,11.8)',"
        "drawbox=x=260:y=600:w=740:h=22:color=white@0.95:t=fill:enable='between(t,12.5,14.9)',"
        "format=yuv420p[vout]"
    )
    subprocess.run(
        [
            str(FFMPEG_EXE),
            "-y",
            "-loglevel",
            "error",
            "-threads",
            "2",
            "-filter_complex",
            filter_complex,
            "-t",
            "15",
            "-i",
            str(zh_wav),
            "-map",
            "[vout]",
            "-map",
            "0:a",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-c:a",
            "aac",
            "-shortest",
            str(synth_video),
        ],
        check=True,
        creationflags=_creation_flags(),
    )

    transitions = detect_subtitle_strip_transitions(synth_video, sample_fps=2.0)
    assert len(transitions) >= 3

    script_lines = [
        "[場記：深夜舊驛站]",
        "如果有一天，你在深夜的舊驛站等最後一班車。",
        "月台上的時鐘明明停在十一點四十五分，",
        "遠方的鐵軌卻傳來輕微的震動聲。",
        "你以為是末班車終於進站，",
    ]
    res_b = extract_longform_lines_path_b(
        synth_video,
        script_lines,
        sample_fps=2.0,
        num_threads=4,
    )
    assert res_b["source"] == "asr"
    assert res_b["threads_used"] <= 4
    assert len(res_b["transitions"]) >= 3
    assert len(_RECOGNIZER_CACHE) == 0

    aligned_spoken = [ln for ln in res_b["lines"] if ln["status"] == "accurate"]
    assert len(aligned_spoken) >= 4
    # First spoken cue starts around 0.23s; stage direction must remain unaligned
    assert res_b["lines"][0]["status"] == "unaligned"
    assert abs(aligned_spoken[0]["start_ms"] - 230) <= 250
