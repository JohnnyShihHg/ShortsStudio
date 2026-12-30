"""Build Candidate A: Portable standalone Python 3.11 + runtime site-packages for P0-03."""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

SPIKE_DIR = Path(__file__).resolve().parent
OUT_DIR = SPIKE_DIR / "dist" / "portable_python"

KEEP_SITE_PACKAGES_PREFIXES = (
    "sherpa_onnx",
    "sherpa_onnx-",
    "numpy",
    "numpy-",
    "numpy.libs",
)


def _ignore_dev_dirs(_directory: str, names: list[str]) -> set[str]:
    ignored: set[str] = set()
    for name in names:
        low = name.lower()
        if low in ("__pycache__", "idlelib", "tkinter", "turtledemo", "ensurepip", "test", "tests"):
            ignored.add(name)
    return ignored


def main() -> int:
    if OUT_DIR.exists():
        shutil.rmtree(OUT_DIR)
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    base_python = Path(sys.base_prefix)
    print(f"[portable_python] Copying base Python from: {base_python}")
    dst_python = OUT_DIR / "python"

    shutil.copytree(
        base_python,
        dst_python,
        ignore=shutil.ignore_patterns(
            "__pycache__",
            "*.pyc",
            "*.pdb",
            "idlelib",
            "tkinter",
            "turtledemo",
            "ensurepip",
            "test",
            "tests",
            "site-packages",
            "Scripts",
            "Doc",
            "tcl",
        ),
    )

    dst_sp = dst_python / "Lib" / "site-packages"
    dst_sp.mkdir(parents=True, exist_ok=True)

    # Copy only runtime packages from the spike venv site-packages
    venv_sp = Path(sys.prefix) / "Lib" / "site-packages"
    if not venv_sp.is_dir():
        raise FileNotFoundError(f"Missing venv site-packages: {venv_sp}")

    copied: list[str] = []
    for entry in venv_sp.iterdir():
        low = entry.name.lower()
        if not any(low == pref or low.startswith(pref) for pref in KEEP_SITE_PACKAGES_PREFIXES):
            continue
        dst_entry = dst_sp / entry.name
        if entry.is_dir():
            shutil.copytree(entry, dst_entry, ignore=_ignore_dev_dirs)
        else:
            shutil.copy2(entry, dst_entry)
        copied.append(entry.name)

    if not copied:
        raise RuntimeError(f"No runtime packages copied from {venv_sp}")

    # Copy spike script + launcher batch wrapper
    shutil.copy2(SPIKE_DIR / "asr_spike.py", OUT_DIR / "asr_spike.py")
    launcher = (
        "@echo off\r\n"
        'set "HERE=%~dp0"\r\n'
        'set "PYTHONNOUSERSITE=1"\r\n'
        'set "PYTHONHOME=%HERE%python"\r\n'
        '"%HERE%python\\python.exe" -s "%HERE%asr_spike.py" %*\r\n'
    )
    (OUT_DIR / "asr_spike.cmd").write_text(launcher, encoding="ascii")

    total_bytes = sum(p.stat().st_size for p in OUT_DIR.rglob("*") if p.is_file())
    print(f"[portable_python] Copied site-packages: {', '.join(sorted(copied))}")
    print(f"[portable_python] Ready: {OUT_DIR} ({total_bytes / (1024 * 1024):.2f} MB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
