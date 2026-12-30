"""Build Candidate B: PyInstaller --onedir bundle for P0-03 packaging spike."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

SPIKE_DIR = Path(__file__).resolve().parent
DIST_ROOT = SPIKE_DIR / "dist"
BUILD_ROOT = SPIKE_DIR / "build"
OUT_DIR = DIST_ROOT / "pyinstaller_onedir"
RAW_OUT = DIST_ROOT / "asr_spike"

EXCLUDED_MODULES = (
    "torch",
    "tensorflow",
    "pytest",
    "tkinter",
    "customtkinter",
    "edge_tts",
)

FORBIDDEN_PREFIXES = (
    "torch",
    "tensorflow",
    "pytest",
    "edge_tts",
    "tkinter",
    "customtkinter",
)


def main() -> int:
    for path in (OUT_DIR, RAW_OUT, BUILD_ROOT / "asr_spike"):
        if path.exists():
            shutil.rmtree(path)

    DIST_ROOT.mkdir(parents=True, exist_ok=True)
    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--onedir",
        "--console",
        "--noconfirm",
        "--clean",
        "--name",
        "asr_spike",
        "--distpath",
        str(DIST_ROOT),
        "--workpath",
        str(BUILD_ROOT),
        "--specpath",
        str(BUILD_ROOT),
        "--collect-all",
        "sherpa_onnx",
    ]
    for mod in EXCLUDED_MODULES:
        cmd.extend(["--exclude-module", mod])
    cmd.append(str(SPIKE_DIR / "asr_spike.py"))

    print("[pyinstaller] Running:", " ".join(cmd))
    res = subprocess.run(cmd, cwd=str(SPIKE_DIR))
    if res.returncode != 0:
        raise RuntimeError(f"PyInstaller failed with exit code {res.returncode}")

    if not (RAW_OUT / "asr_spike.exe").is_file():
        raise FileNotFoundError(f"Missing exe under {RAW_OUT}")

    shutil.move(str(RAW_OUT), str(OUT_DIR))
    internal = OUT_DIR / "_internal"
    if not internal.is_dir():
        raise FileNotFoundError(f"Missing _internal dir under {OUT_DIR}")

    internal_names = {p.name.lower() for p in internal.rglob("*")}
    for required in ("onnxruntime.dll", "sherpa-onnx-c-api.dll", "sherpa-onnx-cxx-api.dll"):
        if required not in internal_names:
            raise RuntimeError(f"Missing native DLL in _internal: {required}")
    if not any(n.startswith("_sherpa_onnx") and n.endswith(".pyd") for n in internal_names):
        raise RuntimeError("Missing _sherpa_onnx*.pyd extension in _internal")

    violations = [
        str(p.relative_to(OUT_DIR))
        for p in internal.rglob("*")
        if any(
            p.name.lower() == pref
            or p.name.lower().startswith(f"{pref}_")
            or p.name.lower().startswith(f"{pref}-")
            for pref in FORBIDDEN_PREFIXES
        )
    ]
    if violations:
        raise RuntimeError(f"Forbidden modules leaked into _internal: {violations[:10]}")

    total_bytes = sum(p.stat().st_size for p in OUT_DIR.rglob("*") if p.is_file())
    print(f"[pyinstaller] Ready: {OUT_DIR} ({total_bytes / (1024 * 1024):.2f} MB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
