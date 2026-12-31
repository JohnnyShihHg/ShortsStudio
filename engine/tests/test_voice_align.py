"""TDD tests for P1-08: Voiceover import, multi-MP3 concat, ONNX alignment, Mode A offsets."""

from __future__ import annotations

import statistics
import subprocess
from pathlib import Path

import numpy as np
import pytest
from shorts_studio.core.schemas import (
    NarrationBeat,
    NarrationLine,
    NarrationV1,
    SourceSpan,
    VoiceoverV1,
    parse_schema,
)
from shorts_studio.vendor.autosub.asr_engine import (
    _RECOGNIZER_CACHE,
    detect_speech_segments,
    load_wav_mono_16k,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURES_DIR = REPO_ROOT / "engine" / "tests" / "fixtures" / "generated"
FFMPEG_EXE = REPO_ROOT / "vendor" / "ffmpeg" / "ffmpeg.exe"


def _creation_flags() -> int:
    return getattr(subprocess, "CREATE_NO_WINDOW", 0) | 0x00004000


def test_concat_audio_segments_single_and_multi_mp3_with_gap(tmp_path: Path) -> None:
    from shorts_studio.media.align import concat_audio_segments

    mp3_path = FIXTURES_DIR / "voiceover_short.mp3"
    if not mp3_path.is_file():
        pytest.skip("Synthetic voiceover_short.mp3 not generated")

    part1 = tmp_path / "p1.mp3"
    part2 = tmp_path / "p2.mp3"
    for ss, dur, dst in ((0.4, 2.2, part1), (2.9, 2.6, part2)):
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
                str(ss),
                "-t",
                str(dur),
                "-c:a",
                "libmp3lame",
                "-b:a",
                "64k",
                str(dst),
            ],
            check=True,
            creationflags=_creation_flags(),
        )

    out_wav = tmp_path / "merged.wav"
    res = concat_audio_segments([part1, part2], out_wav, gap_ms=180)
    assert res == out_wav
    assert out_wav.is_file()

    samples, dur_s = load_wav_mono_16k(out_wav)
    assert 4.8 <= dur_s <= 5.3
    arr = np.asarray(samples, dtype=np.float32)
    # 180ms gap around ~2.20..2.38s must be near-silent
    gap_rms = float(np.sqrt(np.mean(arr[int(2.24 * 16000) : int(2.34 * 16000)] ** 2)))
    assert gap_rms < 0.01


def test_align_narration_to_audio_and_unload_onnx(tmp_path: Path) -> None:
    from shorts_studio.media.align import align_narration_to_audio

    zh_wav = FIXTURES_DIR / "voiceover_60s_zh.wav"
    if not zh_wav.is_file():
        pytest.skip("Synthetic voiceover_60s_zh.wav not generated")

    cues = [
        "如果有一天，你在深夜的舊驛站等最後一班車。",
        "月台上的時鐘明明停在十一點四十五分，",
        "遠方的鐵軌卻傳來輕微的震動聲。",
        "你以為是末班車終於進站，",
        "可是濃霧散開之後，",
        "出現在眼前的並不是列車。",
    ]
    narration = NarrationV1(
        schema="narration.v1",
        mode="rewrite_narration",
        based_on={"script": "script/v1"},
        voice="first_person",
        beats=[
            NarrationBeat(
                beat_id="b1",
                role="hook",
                lines=[
                    NarrationLine(line_id=f"n{i + 1:02d}", text=txt)
                    for i, txt in enumerate(cues[:3])
                ],
            ),
            NarrationBeat(
                beat_id="b2",
                role="setup",
                lines=[
                    NarrationLine(line_id=f"n{i + 4:02d}", text=txt)
                    for i, txt in enumerate(cues[3:])
                ],
            ),
        ],
        estimated_ms=16000,
    )

    # Split first ~17s of zh_wav into 2 MP3 chunks to exercise multi-MP3 import + align
    mp3_a = tmp_path / "tts_01.mp3"
    mp3_b = tmp_path / "tts_02.mp3"
    for ss, dur, out_p in ((0.0, 9.0, mp3_a), (9.0, 9.0, mp3_b)):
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
                "96k",
                str(out_p),
            ],
            check=True,
            creationflags=_creation_flags(),
        )

    proj_dir = tmp_path / "proj_voice"
    proj_dir.mkdir()
    vo = align_narration_to_audio(
        narration=narration,
        audio_paths=[mp3_a, mp3_b],
        project_dir=proj_dir,
        gap_ms=180,
        based_on_narration="narration/v1",
    )

    assert isinstance(vo, VoiceoverV1)
    parse_schema(vo.model_dump(by_alias=True, exclude_none=True), "voiceover", 1)
    assert vo.mode == "rewrite_narration"
    assert vo.audio is not None
    assert (proj_dir / vo.audio.path).is_file()
    assert len(vo.segments_imported) == 2
    assert len(vo.alignment.lines) == 6
    assert len(_RECOGNIZER_CACHE) == 0

    samples, _ = load_wav_mono_16k(zh_wav)
    vad = detect_speech_segments(samples, 16000)
    # First 3 lines sit inside mp3_a (before the 180ms gap) so compare directly to VAD
    errs = [abs(vo.alignment.lines[i].start_ms - int(round(vad[i][0] * 1000))) for i in range(3)]
    assert statistics.median(errs) <= 120


def test_mode_a_prepare_original_voice_timeline_short_relative_offsets() -> None:
    from shorts_studio.stages.voice import prepare_original_voice_timeline

    narration = NarrationV1(
        schema="narration.v1",
        mode="condense_original",
        based_on={"script": "script/v1"},
        voice="narrator",
        beats=[
            NarrationBeat(
                beat_id="b1",
                role="hook",
                lines=[
                    NarrationLine(
                        line_id="n01",
                        text="如果有一天",
                        source_span=SourceSpan(asset_id="m1", start_ms=2000, end_ms=4000),
                    ),
                    NarrationLine(
                        line_id="n02",
                        text="末班車突然停下",
                        source_span=SourceSpan(asset_id="m1", start_ms=4000, end_ms=6500),
                    ),
                ],
            ),
            NarrationBeat(
                beat_id="b2",
                role="cliffhanger",
                lines=[
                    NarrationLine(
                        line_id="n03",
                        text="草叢裡站著人影",
                        source_span=SourceSpan(asset_id="m1", start_ms=32000, end_ms=35500),
                    )
                ],
            ),
        ],
        estimated_ms=8000,
    )

    vo, clip_spans = prepare_original_voice_timeline(narration, based_on_narration="narration/v1")
    assert isinstance(vo, VoiceoverV1)
    parse_schema(vo.model_dump(by_alias=True, exclude_none=True), "voiceover", 1)
    assert vo.mode == "condense_original"
    assert vo.audio is None

    # Discontinuous master spans (2000..6500 = 4500ms, 32000..35500 = 3500ms)
    # must map into Short-relative timeline offsets: [0..2000], [2000..4500], [4500..8000]
    assert len(clip_spans) == 2
    assert clip_spans[0]["target_start_ms"] == 0
    assert clip_spans[1]["target_start_ms"] == 4500

    aligned = {ln.line_id: ln for ln in vo.alignment.lines}
    assert aligned["n01"].start_ms == 0 and aligned["n01"].end_ms == 2000
    assert aligned["n02"].start_ms == 2000 and aligned["n02"].end_ms == 4500
    assert aligned["n03"].start_ms == 4500 and aligned["n03"].end_ms == 8000
