"""CLI entrypoint for shorts-studio-engine."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

from shorts_studio import __version__


def _find_repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _resolve_ffmpeg_dir() -> Path:
    env_dir = os.environ.get("SHORTS_STUDIO_FFMPEG_DIR")
    if env_dir:
        return Path(env_dir)
    return _find_repo_root() / "vendor" / "ffmpeg"


def collect_doctor_report() -> dict[str, Any]:
    """Collect environment diagnostics without assuming tools exist on system PATH."""
    ffmpeg_dir = _resolve_ffmpeg_dir()
    ffmpeg_exe = ffmpeg_dir / "ffmpeg.exe"
    ffprobe_exe = ffmpeg_dir / "ffprobe.exe"
    models_dir = _find_repo_root() / "vendor" / "models"

    return {
        "engine_version": __version__,
        "python": {
            "executable": sys.executable,
            "version": sys.version.split()[0],
        },
        "ffmpeg": {
            "dir": str(ffmpeg_dir),
            "ffmpeg_exists": ffmpeg_exe.is_file(),
            "ffprobe_exists": ffprobe_exe.is_file(),
        },
        "models": {
            "dir": str(models_dir),
            "silero_vad_exists": (models_dir / "silero_vad.onnx").is_file(),
            "paraformer_exists": (models_dir / "paraformer-zh-int8" / "model.int8.onnx").is_file(),
        },
    }


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="shorts-studio-engine",
        description="Shorts Studio core engine CLI.",
    )
    parser.add_argument(
        "--version",
        action="store_true",
        help="Print engine version and exit.",
    )
    subparsers = parser.add_subparsers(dest="command")

    doctor_parser = subparsers.add_parser(
        "doctor",
        help="Inspect local engine environment and bundled dependencies.",
    )
    doctor_parser.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="Emit report as JSON.",
    )

    subparsers.add_parser("mcp", help="Run MCP server (placeholder, implemented in P1).")
    subparsers.add_parser("ingest", help="Run media ingest pipeline (placeholder).")
    subparsers.add_parser("render", help="Render fallback output video (placeholder).")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.version:
        print(f"shorts-studio-engine {__version__}")
        return 0

    if args.command == "doctor":
        report = collect_doctor_report()
        if args.as_json:
            print(json.dumps(report, ensure_ascii=False, indent=2))
        else:
            print(f"shorts-studio-engine {report['engine_version']}")
            print(f"Python: {report['python']['version']} ({report['python']['executable']})")
            print(
                f"FFmpeg: {'OK' if report['ffmpeg']['ffmpeg_exists'] else 'MISSING'} "
                f"({report['ffmpeg']['dir']})"
            )
            print(
                f"FFprobe: {'OK' if report['ffmpeg']['ffprobe_exists'] else 'MISSING'} "
                f"({report['ffmpeg']['dir']})"
            )
            vad_status = "OK" if report["models"]["silero_vad_exists"] else "MISSING"
            asr_status = "OK" if report["models"]["paraformer_exists"] else "MISSING"
            print(f"Models: silero_vad={vad_status}, paraformer={asr_status}")
        return 0

    if args.command in ("mcp", "ingest", "render"):
        print(
            f"Subcommand '{args.command}' is a placeholder and will be implemented in P1.",
            file=sys.stderr,
        )
        return 0

    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
