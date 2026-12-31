"""Windows desktop launcher toolchain probe & csc.exe prototype compiler."""

from __future__ import annotations

import shutil
import subprocess
import winreg
from pathlib import Path
from typing import Any

WEBVIEW2_GUID = "{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"


def _probe_csc() -> dict[str, Any]:
    candidates = [
        Path(r"C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe"),
        Path(r"C:\Windows\Microsoft.NET\Framework\v4.0.30319\csc.exe"),
    ]
    for path in candidates:
        if path.exists():
            return {"found": True, "path": str(path)}
    return {"found": False, "path": None}


def _probe_msedge() -> dict[str, Any]:
    candidates = [
        Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
        Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"),
    ]
    for path in candidates:
        if path.exists():
            return {"found": True, "path": str(path)}
    from_path = shutil.which("msedge")
    if from_path:
        return {"found": True, "path": from_path}
    return {"found": False, "path": None}


def _probe_webview2() -> dict[str, Any]:
    reg_locations = [
        (
            winreg.HKEY_LOCAL_MACHINE,
            rf"SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{WEBVIEW2_GUID}",
        ),
        (
            winreg.HKEY_LOCAL_MACHINE,
            rf"SOFTWARE\Microsoft\EdgeUpdate\Clients\{WEBVIEW2_GUID}",
        ),
        (
            winreg.HKEY_CURRENT_USER,
            rf"Software\Microsoft\EdgeUpdate\Clients\{WEBVIEW2_GUID}",
        ),
    ]
    for root, subkey in reg_locations:
        try:
            with winreg.OpenKey(root, subkey) as key:
                version, _ = winreg.QueryValueEx(key, "pv")
                if version:
                    return {"found": True, "version": str(version), "source": "registry"}
        except OSError:
            continue

    app_dir = Path(r"C:\Program Files (x86)\Microsoft\EdgeWebView\Application")
    if app_dir.exists():
        return {"found": True, "version": "filesystem", "source": str(app_dir)}
    return {"found": False, "version": None, "source": None}


def probe_desktop_toolchain() -> dict[str, dict[str, Any]]:
    return {
        "csc": _probe_csc(),
        "msedge": _probe_msedge(),
        "webview2": _probe_webview2(),
    }


def compile_prototype_launcher(cs_path: Path, out_exe_path: Path) -> dict[str, Any]:
    csc_info = _probe_csc()
    if not csc_info["found"]:
        return {"success": False, "error": "csc.exe not found"}

    out_exe_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        str(csc_info["path"]),
        "/nologo",
        "/target:winexe",
        "/utf8output",
        "/optimize+",
        "/r:System.dll",
        "/r:System.Web.Extensions.dll",
        f"/out:{out_exe_path}",
        str(cs_path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    return {
        "success": proc.returncode == 0 and out_exe_path.exists(),
        "returncode": proc.returncode,
        "stdout": proc.stdout,
        "stderr": proc.stderr,
        "exe_path": str(out_exe_path),
    }
