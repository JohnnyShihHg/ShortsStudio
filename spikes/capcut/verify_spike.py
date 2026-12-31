"""End-to-end verification script for P0-07a CapCut spike.

1. Audits `templates/capcut/cc-9.9/` for any leaked personal/episode strings.
2. Parses the 3+ cached real CapCut drafts and prints a summary table.
3. Synthesizes helper test assets (30s BGM MP3 & transparent logo PNG) via
   `vendor/ffmpeg`, generates `spikes/capcut/out/ShortsStudio-Test-v1/`, and
   runs strict `--verify --require-features` round-trip verification.
"""

from __future__ import annotations

import io
import json
import subprocess
import sys
from pathlib import Path

from generator import generate_draft  # type: ignore[import-not-found]
from parser import (  # type: ignore[import-not-found]
    check_template_deidentified,
    summarize_draft,
    verify_draft,
)

if isinstance(sys.stdout, io.TextIOWrapper):
    sys.stdout.reconfigure(encoding="utf-8")
if isinstance(sys.stderr, io.TextIOWrapper):
    sys.stderr.reconfigure(encoding="utf-8")

REPO_ROOT = Path(__file__).resolve().parents[2]
FFMPEG = REPO_ROOT / "vendor" / "ffmpeg" / "ffmpeg.exe"
TEMPLATE_DIR = REPO_ROOT / "templates" / "capcut" / "cc-9.9"
CACHE_DIR = REPO_ROOT / "dataset" / "cache"
FIXTURES_DIR = REPO_ROOT / "engine" / "tests" / "fixtures" / "generated"
OUT_ROOT = REPO_ROOT / "spikes" / "capcut" / "out"
TEST_MEDIA_DIR = OUT_ROOT / "_test_media"
TEST_DRAFT_DIR = OUT_ROOT / "ShortsStudio-Test-v1"


def ensure_test_assets() -> tuple[Path, Path, Path, Path]:
    master = FIXTURES_DIR / "master_16x9.mp4"
    vo = FIXTURES_DIR / "voiceover_short.mp3"
    if not master.is_file() or not vo.is_file():
        subprocess.run(
            [
                "powershell",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                str(REPO_ROOT / "scripts" / "make-fixtures.ps1"),
            ],
            check=True,
        )
    TEST_MEDIA_DIR.mkdir(parents=True, exist_ok=True)
    bgm = TEST_MEDIA_DIR / "bgm_test_30s.mp3"
    if not bgm.is_file():
        subprocess.run(
            [
                str(FFMPEG),
                "-y",
                "-loglevel",
                "error",
                "-f",
                "lavfi",
                "-i",
                "sine=frequency=220:sample_rate=44100:duration=30",
                "-af",
                "volume=0.25",
                "-c:a",
                "libmp3lame",
                "-q:a",
                "4",
                str(bgm),
            ],
            check=True,
        )
    logo = TEST_MEDIA_DIR / "logo_test.png"
    if not logo.is_file():
        # Create a 1920x1080 transparent PNG with a subtle red corner badge for visual check
        subprocess.run(
            [
                str(FFMPEG),
                "-y",
                "-loglevel",
                "error",
                "-f",
                "lavfi",
                "-i",
                "color=c=black@0.0:s=1920x1080:d=1,format=rgba",
                "-vf",
                "drawbox=x=1540:y=40:w=340:h=90:color=0xC8281E@0.90:t=fill",
                "-frames:v",
                "1",
                str(logo),
            ],
            check=True,
        )
    return master, vo, bgm, logo


def main() -> int:
    # 1. Template de-identification audit
    leaks = check_template_deidentified(TEMPLATE_DIR)
    if leaks:
        print("TEMPLATE LEAK AUDIT FAILED:", file=sys.stderr)
        for leak in leaks:
            print(f"  - {leak}", file=sys.stderr)
        return 1
    print(f"[verify] Template de-id audit PASSED ({TEMPLATE_DIR})")

    # 2. Parse cached real drafts (3 required + 1 extra)
    cached_drafts = [
        ("外送鬼訂單", CACHE_DIR / r"01 腳本\第5期\1215-外送鬼訂單AI\外送鬼訂單AI-shorts-01-1214"),
        (
            "三國暗影錄",
            CACHE_DIR / r"01 腳本\第5期\1114-三國暗影錄AI\1116-三國暗影錄AI-Shorts-ep02",
        ),
        (
            "天空無僥倖",
            CACHE_DIR
            / r"03 shorts\YTshorts-已上架\天空無僥倖AI-shorts\0827-天空無僥倖AI-shorts-剪映",
        ),
        (
            "月桂樹神話",
            CACHE_DIR / r"03 shorts\YTshorts-已上架\月桂樹神話AI-shorts\月桂樹神話AI-剪映",
        ),
    ]
    print("[verify] Cached draft summaries:")
    for label, dpath in cached_drafts:
        if dpath.is_dir():
            s = summarize_draft(dpath)
            print(
                f"  - {label}: cc={s['app_version']}->{s['last_modified_app_version']} "
                f"new_ver={s['new_version']} canvas={s['canvas']['width']}x{s['canvas']['height']} "
                f"fps={s['fps']} dur={s['duration_us'] / 1e6:.2f}s "
                f"synced={s['timeline_copy_synced']} gaps={len(s['main_track_gaps'])} "
                f"blur_mask={s['has_blur_mask']} kfs={s['keyframe_segments']} "
                f"tracks={len(s['tracks'])}"
            )
        else:
            print(f"  - {label}: (not cached, skipped)")

    # 3. Generate full test draft and verify round-trip
    master, vo, bgm, logo = ensure_test_assets()
    spec = {
        "draft_name": "ShortsStudio-Test-v1",
        "fps": 30,
        "width": 1080,
        "height": 1920,
        "video_clips": [
            {
                "path": str(master),
                "src_width": 1920,
                "src_height": 1080,
                "src_duration_ms": 18000,
                "in_ms": 0,
                "out_ms": 4000,
                "layout": "fill",
                "cx": 0.50,
                "cy": 0.50,
                "zoom": 1.0,
                "sub_blur": True,
            },
            {
                "path": str(master),
                "src_width": 1920,
                "src_height": 1080,
                "src_duration_ms": 18000,
                "in_ms": 6000,
                "out_ms": 10000,
                "layout": "fit_blur",
                "fit_scale": 2.0,
                "bg_blur": 0.5,
                "sub_blur": True,
            },
            {
                "path": str(master),
                "src_width": 1920,
                "src_height": 1080,
                "src_duration_ms": 18000,
                "in_ms": 12000,
                "out_ms": 16000,
                "layout": "fill",
                "cx": 0.70,
                "cy": 0.50,
                "zoom": 1.0,
                "sub_blur": True,
            },
        ],
        "voiceover": {
            "path": str(vo),
            "src_duration_ms": 12000,
            "in_ms": 0,
            "out_ms": 12000,
            "at_ms": 0,
            "gain_db": 0.0,
        },
        "bgm": {
            "path": str(bgm),
            "src_duration_ms": 30000,
            "in_ms": 0,
            "out_ms": 30000,  # Will be auto-trimmed to 12000ms
            "at_ms": 0,
            "gain_db": -14.0,
            "fade_out_ms": 1500,
        },
        "subtitles": [
            {"start_ms": 200, "end_ms": 3800, "text": "第一段滿版置中測試"},
            {"start_ms": 4200, "end_ms": 7800, "text": "第二段半放大模糊底"},
            {"start_ms": 8200, "end_ms": 11800, "text": "第三段右偏裁切測試"},
        ],
        "logo": {
            "path": str(logo),
            "width": 1920,
            "height": 1080,
            "scale": 1.0,
            "tx": 0.0,
            "ty": 0.85,
        },
    }
    spec_path = OUT_ROOT / "test_spec.json"
    spec_path.write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")

    generate_draft(spec, TEMPLATE_DIR, TEST_DRAFT_DIR, embed_media=True)
    errors = verify_draft(TEST_DRAFT_DIR, require_features=True)
    if errors:
        print("GENERATED DRAFT VERIFY FAILED:", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        return 1

    # Also exercise parser CLI --verify --require-features directly
    subprocess.run(
        [
            sys.executable,
            str(Path(__file__).resolve().parent / "parser.py"),
            str(TEST_DRAFT_DIR),
            "--verify",
            "--require-features",
        ],
        check=True,
    )

    gen_summary = summarize_draft(TEST_DRAFT_DIR)
    print("[verify] Generated test draft PASSED:")
    print(json.dumps(gen_summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
