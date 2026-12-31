"""CLI benchmark runner for P0-09 alignment and dual-path longform lines spike."""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import tempfile
from pathlib import Path

from pipeline import (
    align_narration_lines,
    concat_audio_segments,
    extract_longform_lines_path_a,
    extract_longform_lines_path_b,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
ENGINE_DIR = REPO_ROOT / "engine"
if str(ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(ENGINE_DIR))

from shorts_studio.vendor.autosub.adapter import AlignmentConfig  # noqa: E402
from shorts_studio.vendor.autosub.asr_engine import (  # noqa: E402
    clear_recognizer_cache,
    detect_speech_segments,
    load_wav_mono_16k,
)

FIXTURES_DIR = REPO_ROOT / "engine" / "tests" / "fixtures" / "generated"

ZH_SPOKEN_CLAUSES = [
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


def run_benchmarks() -> dict[str, object]:
    clear_recognizer_cache()
    zh_wav = FIXTURES_DIR / "voiceover_60s_zh.wav"
    samples, _ = load_wav_mono_16k(zh_wav)
    vad_segs = detect_speech_segments(samples, 16000)

    items, align_stats = align_narration_lines(
        ZH_SPOKEN_CLAUSES,
        zh_wav,
        config=AlignmentConfig(gap_fill_enabled=False, max_threads=4),
        cleanup_onnx=True,
    )
    start_errs = [
        abs((it.start or 0.0) - st) * 1000.0
        for it, (st, _en, _) in zip(items, vad_segs, strict=False)
    ]
    end_errs = [
        abs((it.end or 0.0) - en) * 1000.0
        for it, (_st, en, _) in zip(items, vad_segs, strict=False)
    ]

    with tempfile.TemporaryDirectory(prefix="p009_bench_") as tmp_dir:
        tmp = Path(tmp_dir)
        srt_path = tmp / "sample.srt"
        srt_path.write_text(
            "1\n00:00:00,200 --> 00:00:02,800\nLine 1\n\n"
            "2\n00:00:03,200 --> 00:00:05,800\nLine 2\n",
            encoding="utf-8",
        )
        path_a = extract_longform_lines_path_a(
            FIXTURES_DIR / "master_16x9.mp4",
            srt_path,
            num_samples=10,
        )

        short_mp3 = FIXTURES_DIR / "voiceover_short.mp3"
        concat_wav = tmp / "concat.wav"
        concat_audio_segments([short_mp3, short_mp3], concat_wav, gap_ms=180)
        concat_samples, concat_dur = load_wav_mono_16k(concat_wav)
        concat_vad = detect_speech_segments(concat_samples, 16000)

        path_b = extract_longform_lines_path_b(
            FIXTURES_DIR / "master_16x9.mp4",
            ["[場記]", "測試台詞一", "測試台詞二"],
            sample_fps=2.0,
            num_threads=4,
        )

    return {
        "alignment_60s_zh": {
            "cues": len(ZH_SPOKEN_CLAUSES),
            "median_start_err_ms": round(statistics.median(start_errs), 2),
            "median_end_err_ms": round(statistics.median(end_errs), 2),
            "max_start_err_ms": round(max(start_errs), 2),
            "max_end_err_ms": round(max(end_errs), 2),
            **align_stats,
        },
        "concat_test": {
            "duration_s": round(concat_dur, 3),
            "vad_segments": len(concat_vad),
        },
        "path_a": {
            "elapsed_s": path_a["elapsed_s"],
            "burned_sub_box": path_a["burned_sub_box"],
            "line_count": len(path_a["lines"]),
        },
        "path_b": {
            "threads_used": path_b["threads_used"],
            "burned_sub_box": path_b["burned_sub_box"],
            "transition_count": len(path_b["transitions"]),
            "stats": path_b["stats"],
        },
    }


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    parser = argparse.ArgumentParser(description="Run P0-09 alignment & dual-path OCR spike.")
    parser.add_argument("--out", type=Path, help="Optional path to write JSON results.")
    args = parser.parse_args()

    results = run_benchmarks()
    payload = json.dumps(results, ensure_ascii=False, indent=2)
    if args.out:
        args.out.write_text(payload + "\n", encoding="utf-8")
    print(payload)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
