"""Verify both P0-03 packaging candidates in an isolated temp dir with stripped PATH."""

from __future__ import annotations

import json
import os
import shutil
import statistics
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
SPIKE_DIR = Path(__file__).resolve().parent
MODELS_SRC = REPO_ROOT / "vendor" / "models"
AUDIO_SRC = REPO_ROOT / "engine" / "tests" / "fixtures" / "generated" / "voiceover_60s_zh.wav"
OUT_JSON = SPIKE_DIR / "results.json"


def _dir_size_bytes(root: Path) -> int:
    return sum(p.stat().st_size for p in root.rglob("*") if p.is_file())


def _stripped_env() -> dict[str, str]:
    keep_keys = (
        "SYSTEMROOT",
        "WINDIR",
        "COMSPEC",
        "TEMP",
        "TMP",
        "USERPROFILE",
        "LOCALAPPDATA",
        "APPDATA",
        "SYSTEMDRIVE",
        "NUMBER_OF_PROCESSORS",
    )
    env = {k: os.environ[k] for k in keep_keys if k in os.environ}
    env["PATH"] = r"C:\Windows\System32;C:\Windows"
    env["PYTHONUTF8"] = "1"
    return env


def _run_cmd(cmd: list[str], cwd: Path, env: dict[str, str], timeout_s: float = 180.0):
    t0 = time.perf_counter()
    proc = subprocess.run(
        cmd,
        cwd=str(cwd),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout_s,
    )
    elapsed = time.perf_counter() - t0
    return proc, elapsed


def _test_candidate(
    name: str,
    src_dir: Path,
    exe_rel: str,
    temp_root: Path,
    models_dst: Path,
    audio_dst: Path,
    env: dict[str, str],
) -> dict[str, Any]:
    if not src_dir.is_dir():
        raise FileNotFoundError(f"Candidate bundle missing: {src_dir}")

    dst_dir = temp_root / name
    shutil.copytree(src_dir, dst_dir)
    exe_path = dst_dir / exe_rel
    if not exe_path.is_file():
        raise FileNotFoundError(f"Missing entrypoint: {exe_path}")

    cmd_prefix = ["cmd.exe", "/c", str(exe_path)] if exe_path.suffix.lower() == ".cmd" else [str(exe_path)]

    # Cold + 3 warm smoke-test runs
    smoke_runs: list[float] = []
    smoke_payload: dict[str, Any] = {}
    for i in range(4):
        proc, elapsed = _run_cmd([*cmd_prefix, "--smoke-test"], dst_dir, env, timeout_s=60.0)
        if proc.returncode != 0:
            raise RuntimeError(
                f"{name} smoke-test #{i} failed (exit {proc.returncode}):\n"
                f"stdout={proc.stdout}\nstderr={proc.stderr}"
            )
        smoke_runs.append(round(elapsed, 3))
        if i == 0:
            smoke_payload = json.loads(proc.stdout.strip().splitlines()[-1])

    # 1-minute Mandarin WAV ASR run
    proc_asr, wall_asr_s = _run_cmd(
        [*cmd_prefix, "--audio", str(audio_dst), "--models-dir", str(models_dst), "--threads", "4"],
        dst_dir,
        env,
        timeout_s=180.0,
    )
    if proc_asr.returncode != 0:
        raise RuntimeError(
            f"{name} ASR failed (exit {proc_asr.returncode}):\n"
            f"stdout={proc_asr.stdout}\nstderr={proc_asr.stderr}"
        )
    asr_payload = json.loads(proc_asr.stdout.strip().splitlines()[-1])
    if asr_payload.get("char_count", 0) < 50:
        raise RuntimeError(f"{name} recognized too few characters: {asr_payload}")

    runtime_bytes = _dir_size_bytes(dst_dir)
    return {
        "name": name,
        "runtime_mb": round(runtime_bytes / (1024 * 1024), 2),
        "smoke_cold_s": smoke_runs[0],
        "smoke_warm_runs_s": smoke_runs[1:],
        "smoke_warm_median_s": round(statistics.median(smoke_runs[1:]), 3),
        "smoke_info": smoke_payload,
        "asr_wall_s": round(wall_asr_s, 3),
        "asr": asr_payload,
    }


def main() -> int:
    if not MODELS_SRC.is_dir():
        raise FileNotFoundError(f"Missing models dir: {MODELS_SRC}")
    if not AUDIO_SRC.is_file():
        raise FileNotFoundError(f"Missing 60s Mandarin WAV: {AUDIO_SRC}")

    models_mb = round(_dir_size_bytes(MODELS_SRC) / (1024 * 1024), 2)
    env = _stripped_env()

    temp_root = Path(tempfile.gettempdir()) / "shorts_studio_p003_test"
    if temp_root.exists():
        shutil.rmtree(temp_root)
    temp_root.mkdir(parents=True, exist_ok=True)

    try:
        models_dst = temp_root / "models"
        shutil.copytree(MODELS_SRC, models_dst)
        audio_dst = temp_root / "voiceover_60s_zh.wav"
        shutil.copy2(AUDIO_SRC, audio_dst)

        results: dict[str, Any] = {
            "models_mb": models_mb,
            "audio_file": AUDIO_SRC.name,
            "candidates": {},
        }

        results["candidates"]["portable_python"] = _test_candidate(
            name="portable_python",
            src_dir=SPIKE_DIR / "dist" / "portable_python",
            exe_rel="asr_spike.cmd",
            temp_root=temp_root,
            models_dst=models_dst,
            audio_dst=audio_dst,
            env=env,
        )

        results["candidates"]["pyinstaller_onedir"] = _test_candidate(
            name="pyinstaller_onedir",
            src_dir=SPIKE_DIR / "dist" / "pyinstaller_onedir",
            exe_rel="asr_spike.exe",
            temp_root=temp_root,
            models_dst=models_dst,
            audio_dst=audio_dst,
            env=env,
        )

        OUT_JSON.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(results, ensure_ascii=False, indent=2))
        return 0
    finally:
        if temp_root.exists():
            shutil.rmtree(temp_root, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
