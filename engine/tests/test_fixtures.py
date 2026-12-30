"""Tests verifying synthetic test fixtures and gitignore hygiene (P0-06)."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
FFPROBE_EXE = REPO_ROOT / "vendor" / "ffmpeg" / "ffprobe.exe"
MAKE_FIXTURES_PS1 = REPO_ROOT / "scripts" / "make-fixtures.ps1"
FIXTURES_DIR = REPO_ROOT / "engine" / "tests" / "fixtures" / "generated"


def _ensure_fixtures_exist() -> Path:
    expected_path = FIXTURES_DIR / "expected.json"
    if not expected_path.is_file():
        res = subprocess.run(
            ["powershell", "-ExecutionPolicy", "Bypass", "-File", str(MAKE_FIXTURES_PS1)],
            capture_output=True,
            text=True,
            check=False,
        )
        assert res.returncode == 0, f"make-fixtures.ps1 failed:\n{res.stdout}\n{res.stderr}"
    return FIXTURES_DIR


def _probe_json(media_path: Path) -> dict[str, Any]:
    assert FFPROBE_EXE.is_file(), f"Missing ffprobe: {FFPROBE_EXE}"
    res = subprocess.run(
        [
            str(FFPROBE_EXE),
            "-v",
            "error",
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
            str(media_path),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(res.stdout)


@pytest.fixture(scope="module")
def fixtures_root() -> Path:
    return _ensure_fixtures_exist()


def test_master_16x9_matches_expected(fixtures_root: Path) -> None:
    expected = json.loads((fixtures_root / "expected.json").read_text(encoding="utf-8"))
    exp_video = expected["master_16x9"]
    media_path = fixtures_root / exp_video["file"]
    assert media_path.is_file()

    probe = _probe_json(media_path)
    video_streams = [s for s in probe["streams"] if s["codec_type"] == "video"]
    audio_streams = [s for s in probe["streams"] if s["codec_type"] == "audio"]
    assert len(video_streams) == 1
    assert bool(audio_streams) == exp_video["has_audio"]

    v = video_streams[0]
    assert v["width"] == exp_video["width"]
    assert v["height"] == exp_video["height"]
    num, den = v["avg_frame_rate"].split("/")
    fps = float(num) / float(den)
    assert abs(fps - exp_video["fps"]) < 0.05

    duration_ms = float(probe["format"]["duration"]) * 1000.0
    assert abs(duration_ms - exp_video["duration_ms"]) < 250.0


def test_voiceover_fixtures_match_expected(fixtures_root: Path) -> None:
    expected = json.loads((fixtures_root / "expected.json").read_text(encoding="utf-8"))

    # Short WAV & MP3
    exp_short = expected["voiceover_short"]
    wav_probe = _probe_json(fixtures_root / exp_short["wav_file"])
    wav_stream = wav_probe["streams"][0]
    assert int(wav_stream["sample_rate"]) == exp_short["sample_rate"]
    assert int(wav_stream["channels"]) == exp_short["channels"]
    assert abs(float(wav_probe["format"]["duration"]) * 1000.0 - exp_short["duration_ms"]) < 100.0

    mp3_probe = _probe_json(fixtures_root / exp_short["mp3_file"])
    mp3_stream = mp3_probe["streams"][0]
    assert int(mp3_stream["sample_rate"]) == exp_short["sample_rate"]
    assert int(mp3_stream["channels"]) == exp_short["channels"]
    assert abs(float(mp3_probe["format"]["duration"]) * 1000.0 - exp_short["duration_ms"]) < 200.0

    # 60s WAV
    exp_60 = expected["voiceover_60s"]
    wav60_probe = _probe_json(fixtures_root / exp_60["wav_file"])
    wav60_stream = wav60_probe["streams"][0]
    assert int(wav60_stream["sample_rate"]) == exp_60["sample_rate"]
    assert int(wav60_stream["channels"]) == exp_60["channels"]
    assert abs(float(wav60_probe["format"]["duration"]) * 1000.0 - exp_60["duration_ms"]) < 100.0


def test_narration_sample_lines(fixtures_root: Path) -> None:
    expected = json.loads((fixtures_root / "expected.json").read_text(encoding="utf-8"))
    exp_nar = expected["narration_sample"]
    lines = [
        line.strip()
        for line in (fixtures_root / exp_nar["file"]).read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    assert len(lines) == exp_nar["line_count"]


def test_generated_fixtures_not_tracked_by_git() -> None:
    res = subprocess.run(
        ["git", "ls-files", "engine/tests/fixtures/generated"],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        check=True,
    )
    assert res.stdout.strip() == "", f"Generated fixtures must not be tracked:\n{res.stdout}"
