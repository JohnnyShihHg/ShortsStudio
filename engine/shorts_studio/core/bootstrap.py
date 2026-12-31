"""In-app runtime package bootstrapper (FFmpeg, ONNX models, CJK fonts)."""

from __future__ import annotations

import os
import shutil
import tarfile
import tempfile
import threading
import time
import urllib.request
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any
from urllib.parse import urlparse

from shorts_studio import __version__
from shorts_studio.core.settings import (
    get_app_root,
    resolve_ffmpeg_dir,
    resolve_fonts_dirs,
    resolve_models_dir,
)

DEFAULT_PACKAGE_SOURCES: dict[str, dict[str, Any]] = {
    "ffmpeg": {
        "url": "https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-gpl.zip",
        "local_paths": [],
    },
    "silero_vad": {
        "url": "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/silero_vad.onnx",
        "local_paths": [Path(r"D:\AutoSub\resources\models\silero_vad.onnx")],
    },
    "paraformer_zh": {
        "url": "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/sherpa-onnx-paraformer-zh-2023-09-14.tar.bz2",
        "local_paths": [Path(r"D:\AutoSub\resources\models\paraformer-zh-int8")],
    },
    "cjk_fonts": {
        "sans_url": "https://raw.githubusercontent.com/notofonts/noto-cjk/main/Sans/OTF/TraditionalChinese/NotoSansCJKtc-Bold.otf",
        "serif_url": "https://raw.githubusercontent.com/notofonts/noto-cjk/main/Serif/OTF/TraditionalChinese/NotoSerifCJKtc-Black.otf",
        "local_sans_paths": [Path(r"D:\AutoSub\resources\fonts\NotoSansTC-Bold.otf")],
        "local_serif_paths": [Path(r"D:\AutoSub\resources\fonts\NotoSerifTC-Heavy.otf")],
    },
}

_SILERO_MIN_BYTES = 100 * 1024
_CHUNK_SIZE = 256 * 1024
_PROGRESS_THROTTLE_S = 0.12


@dataclass(frozen=True)
class PackageSpec:
    id: str
    label: str
    required: bool
    approx_mb: float


PACKAGE_SPECS: tuple[PackageSpec, ...] = (
    PackageSpec(
        id="ffmpeg",
        label="FFmpeg / FFprobe 影音核心",
        required=True,
        approx_mb=130.0,
    ),
    PackageSpec(
        id="silero_vad",
        label="Silero VAD 語音端點模型",
        required=True,
        approx_mb=2.0,
    ),
    PackageSpec(
        id="paraformer_zh",
        label="Paraformer 中文語音對齊模型",
        required=True,
        approx_mb=230.0,
    ),
    PackageSpec(
        id="cjk_fonts",
        label="思源黑體／思源宋體字型",
        required=True,
        approx_mb=32.0,
    ),
)

_SPEC_BY_ID: dict[str, PackageSpec] = {spec.id: spec for spec in PACKAGE_SPECS}


def _file_non_empty(path: Path, min_bytes: int = 1) -> bool:
    try:
        return path.is_file() and path.stat().st_size >= min_bytes
    except OSError:
        return False


def _validate_tar_member_name(name: str) -> None:
    if not name or name.startswith("/") or name.startswith("\\"):
        raise ValueError(f"封存檔包含不安全的絕對路徑：{name!r}")
    norm = name.replace("\\", "/")
    pure = PurePosixPath(norm)
    if pure.is_absolute() or ".." in pure.parts:
        raise ValueError(f"封存檔包含不安全的目錄穿越路徑：{name!r}")
    if len(norm) >= 2 and norm[1] == ":" and norm[0].isalpha():
        raise ValueError(f"封存檔包含不安全的磁碟代號路徑：{name!r}")


def _atomic_copy_file(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{dst.name}.", suffix=".tmp", dir=str(dst.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as out_f, src.open("rb") as in_f:
            shutil.copyfileobj(in_f, out_f, length=_CHUNK_SIZE)
        os.replace(tmp_path, dst)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def _atomic_write_stream(stream: Any, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{dst.name}.", suffix=".tmp", dir=str(dst.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as out_f:
            shutil.copyfileobj(stream, out_f, length=_CHUNK_SIZE)
        os.replace(tmp_path, dst)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def _download_url_to_file(
    url: str,
    dst: Path,
    *,
    progress_cb: Callable[[int, int | None], None] | None = None,
    timeout_s: int = 120,
) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{dst.name}.", suffix=".tmp", dir=str(dst.parent))
    tmp_path = Path(tmp_name)

    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    req = urllib.request.Request(
        url,
        headers={"User-Agent": f"ShortsStudio/{__version__}"},
        method="GET",
    )
    opener = (
        urllib.request.build_opener(urllib.request.ProxyHandler({}))
        if host in ("127.0.0.1", "localhost", "::1")
        else urllib.request.build_opener()
    )

    try:
        with opener.open(req, timeout=timeout_s) as resp, os.fdopen(fd, "wb") as out_f:
            raw_len = resp.headers.get("Content-Length")
            total = int(raw_len) if raw_len and raw_len.isdigit() else None
            downloaded = 0
            last_emit = 0.0
            while True:
                chunk = resp.read(_CHUNK_SIZE)
                if not chunk:
                    break
                out_f.write(chunk)
                downloaded += len(chunk)
                if progress_cb is not None:
                    now = time.monotonic()
                    if now - last_emit >= _PROGRESS_THROTTLE_S or (
                        total is not None and downloaded >= total
                    ):
                        progress_cb(downloaded, total)
                        last_emit = now
        if progress_cb is not None:
            size = tmp_path.stat().st_size
            progress_cb(size, size)
        os.replace(tmp_path, dst)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def _first_existing_file(candidates: list[Any], min_bytes: int = 1) -> Path | None:
    for item in candidates:
        p = Path(item)
        if _file_non_empty(p, min_bytes=min_bytes):
            return p
    return None


class BootstrapManager:
    """Inspect and install required runtime packages into app_root."""

    def __init__(
        self,
        *,
        app_root: Path | None = None,
        package_sources: dict[str, dict[str, Any]] | None = None,
        on_update: Callable[[dict[str, Any]], None] | None = None,
    ) -> None:
        self.app_root = app_root.resolve() if app_root is not None else get_app_root()
        self._sources: dict[str, dict[str, Any]] = {}
        for pid, default_cfg in DEFAULT_PACKAGE_SOURCES.items():
            override = package_sources.get(pid) if package_sources else None
            if override is not None:
                merged = dict(default_cfg)
                merged.update(override)
                self._sources[pid] = merged
            else:
                self._sources[pid] = dict(default_cfg)
        self._on_update = on_update

        self._lock = threading.Lock()
        self._installing = False
        self._worker: threading.Thread | None = None
        self._runtime_state: dict[str, dict[str, Any]] = {}
        self._last_error: str | None = None

    def _ffmpeg_dir(self) -> Path:
        return resolve_ffmpeg_dir(self.app_root)

    def _models_dir(self) -> Path:
        return resolve_models_dir(self.app_root)

    def _fonts_target_dir(self) -> Path:
        if (self.app_root / "ui").is_dir() and not (self.app_root / "ui" / "src").is_dir():
            return self.app_root / "ui" / "fonts"
        return self.app_root / "vendor" / "fonts"

    def _is_package_installed(self, pkg_id: str) -> bool:
        if pkg_id == "ffmpeg":
            ff_dir = self._ffmpeg_dir()
            return _file_non_empty(ff_dir / "ffmpeg.exe") and _file_non_empty(
                ff_dir / "ffprobe.exe"
            )
        if pkg_id == "silero_vad":
            return _file_non_empty(
                self._models_dir() / "silero_vad.onnx", min_bytes=_SILERO_MIN_BYTES
            )
        if pkg_id == "paraformer_zh":
            pf_dir = self._models_dir() / "paraformer-zh-int8"
            return _file_non_empty(pf_dir / "model.int8.onnx") and _file_non_empty(
                pf_dir / "tokens.txt"
            )
        if pkg_id == "cjk_fonts":
            font_dirs = resolve_fonts_dirs(self.app_root)
            has_sans = any(_file_non_empty(d / "NotoSansTC-Bold.otf") for d in font_dirs)
            has_serif = any(_file_non_empty(d / "NotoSerifTC-Heavy.otf") for d in font_dirs)
            return has_sans and has_serif
        return False

    def _target_path_str(self, pkg_id: str) -> str:
        if pkg_id == "ffmpeg":
            return str(self._ffmpeg_dir())
        if pkg_id == "silero_vad":
            return str(self._models_dir() / "silero_vad.onnx")
        if pkg_id == "paraformer_zh":
            return str(self._models_dir() / "paraformer-zh-int8")
        if pkg_id == "cjk_fonts":
            return str(self._fonts_target_dir())
        return str(self.app_root)

    def _build_status_locked(self) -> dict[str, Any]:
        packages: list[dict[str, Any]] = []
        missing_required: list[str] = []
        progress_sum = 0.0

        for spec in PACKAGE_SPECS:
            installed = self._is_package_installed(spec.id)
            rt = self._runtime_state.get(spec.id, {})
            rt_status = str(rt.get("status") or "")

            if installed and rt_status not in ("downloading", "extracting"):
                status = "ready"
                progress = 100
                message = "已就緒"
                error = None
            elif rt_status in ("downloading", "extracting", "error", "queued"):
                status = rt_status
                progress = int(rt.get("progress", 0))
                message = str(rt.get("message") or "")
                error = rt.get("error")
            else:
                status = "missing"
                progress = 0
                message = "待安裝"
                error = None

            if not installed and spec.required:
                missing_required.append(spec.id)

            progress_sum += 100.0 if status == "ready" else float(max(0, min(100, progress)))
            packages.append(
                {
                    "id": spec.id,
                    "label": spec.label,
                    "required": spec.required,
                    "approx_mb": spec.approx_mb,
                    "status": status,
                    "progress": progress,
                    "message": message,
                    "error": error,
                    "target_path": self._target_path_str(spec.id),
                }
            )

        ready = len(missing_required) == 0
        overall = (
            100
            if (ready and not self._installing)
            else int(round(progress_sum / len(PACKAGE_SPECS)))
        )
        return {
            "ready": ready,
            "installing": self._installing,
            "overall_progress": overall,
            "missing_required": missing_required,
            "packages": packages,
            "last_error": self._last_error,
        }

    def inspect_status(self) -> dict[str, Any]:
        with self._lock:
            return self._build_status_locked()

    def _emit_status(self) -> dict[str, Any]:
        with self._lock:
            snapshot = self._build_status_locked()
        if self._on_update is not None:
            try:
                self._on_update(snapshot)
            except Exception:
                pass
        return snapshot

    def _update_pkg(
        self,
        pkg_id: str,
        *,
        status: str,
        progress: int,
        message: str,
        error: str | None = None,
    ) -> None:
        with self._lock:
            self._runtime_state[pkg_id] = {
                "status": status,
                "progress": max(0, min(100, int(progress))),
                "message": message,
                "error": error,
            }
            if error:
                self._last_error = error
        self._emit_status()

    def _install_ffmpeg(self, tmp_dir: Path) -> None:
        cfg = self._sources["ffmpeg"]
        ff_dir = self._ffmpeg_dir()
        ff_dir.mkdir(parents=True, exist_ok=True)
        url = str(cfg["url"])
        zip_path = tmp_dir / "ffmpeg.zip"

        def _on_dl(done: int, total: int | None) -> None:
            pct = int(min(80, (done / total) * 80)) if total and total > 0 else 25
            mb = done / (1024 * 1024)
            msg = f"下載中 {pct}%（{mb:.1f} MB）" if total else f"下載中（{mb:.1f} MB）"
            self._update_pkg("ffmpeg", status="downloading", progress=pct, message=msg)

        self._update_pkg("ffmpeg", status="downloading", progress=0, message="正在下載 FFmpeg…")
        _download_url_to_file(url, zip_path, progress_cb=_on_dl)

        self._update_pkg("ffmpeg", status="extracting", progress=85, message="解壓縮 FFmpeg…")
        extracted: set[str] = set()
        with zipfile.ZipFile(zip_path, "r") as zf:
            for info in zf.infolist():
                if info.is_dir():
                    continue
                base = PurePosixPath(info.filename.replace("\\", "/")).name.lower()
                if base in ("ffmpeg.exe", "ffprobe.exe"):
                    with zf.open(info, "r") as src_stream:
                        _atomic_write_stream(src_stream, ff_dir / base)
                    extracted.add(base)

        missing = {"ffmpeg.exe", "ffprobe.exe"} - extracted
        if missing:
            raise RuntimeError(f"FFmpeg 壓縮檔缺少必要檔案：{sorted(missing)}")
        self._update_pkg("ffmpeg", status="ready", progress=100, message="已就緒")

    def _install_silero_vad(self, _tmp_dir: Path) -> None:
        cfg = self._sources["silero_vad"]
        dst = self._models_dir() / "silero_vad.onnx"
        local_src = _first_existing_file(
            list(cfg.get("local_paths") or []), min_bytes=_SILERO_MIN_BYTES
        )
        if local_src is not None:
            try:
                self._update_pkg(
                    "silero_vad", status="extracting", progress=50, message="從本機快取複製…"
                )
                _atomic_copy_file(local_src, dst)
                self._update_pkg("silero_vad", status="ready", progress=100, message="已就緒")
                return
            except OSError:
                pass

        url = str(cfg["url"])

        def _on_dl(done: int, total: int | None) -> None:
            pct = int(min(98, (done / total) * 98)) if total and total > 0 else 40
            self._update_pkg(
                "silero_vad", status="downloading", progress=pct, message=f"下載中 {pct}%"
            )

        self._update_pkg(
            "silero_vad", status="downloading", progress=0, message="正在下載語音端點模型…"
        )
        _download_url_to_file(url, dst, progress_cb=_on_dl)
        if not _file_non_empty(dst, min_bytes=_SILERO_MIN_BYTES):
            raise RuntimeError("下載的 silero_vad.onnx 檔案異常過小")
        self._update_pkg("silero_vad", status="ready", progress=100, message="已就緒")

    def _install_paraformer_zh(self, tmp_dir: Path) -> None:
        cfg = self._sources["paraformer_zh"]
        dst_dir = self._models_dir() / "paraformer-zh-int8"
        dst_dir.mkdir(parents=True, exist_ok=True)

        local_candidates = list(cfg.get("local_paths") or [])
        for cand in local_candidates:
            cand_dir = Path(cand)
            src_model = cand_dir / "model.int8.onnx"
            src_tokens = cand_dir / "tokens.txt"
            if _file_non_empty(src_model) and _file_non_empty(src_tokens):
                try:
                    self._update_pkg(
                        "paraformer_zh", status="extracting", progress=50, message="從本機快取複製…"
                    )
                    _atomic_copy_file(src_model, dst_dir / "model.int8.onnx")
                    _atomic_copy_file(src_tokens, dst_dir / "tokens.txt")
                    self._update_pkg(
                        "paraformer_zh", status="ready", progress=100, message="已就緒"
                    )
                    return
                except OSError:
                    pass

        url = str(cfg["url"])
        tar_path = tmp_dir / "paraformer-zh.tar.bz2"

        def _on_dl(done: int, total: int | None) -> None:
            pct = int(min(80, (done / total) * 80)) if total and total > 0 else 25
            mb = done / (1024 * 1024)
            msg = f"下載中 {pct}%（{mb:.1f} MB）" if total else f"下載中（{mb:.1f} MB）"
            self._update_pkg("paraformer_zh", status="downloading", progress=pct, message=msg)

        self._update_pkg(
            "paraformer_zh", status="downloading", progress=0, message="正在下載中文語音模型…"
        )
        _download_url_to_file(url, tar_path, progress_cb=_on_dl, timeout_s=300)

        self._update_pkg(
            "paraformer_zh", status="extracting", progress=85, message="解壓縮中文語音模型…"
        )
        extracted: set[str] = set()
        with tarfile.open(tar_path, "r:bz2") as tf:
            members = tf.getmembers()
            for member in members:
                _validate_tar_member_name(member.name)
            for member in members:
                if not member.isfile():
                    continue
                base = PurePosixPath(member.name.replace("\\", "/")).name
                if base in ("model.int8.onnx", "tokens.txt"):
                    stream = tf.extractfile(member)
                    if stream is None:
                        continue
                    with stream:
                        _atomic_write_stream(stream, dst_dir / base)
                    extracted.add(base)

        missing = {"model.int8.onnx", "tokens.txt"} - extracted
        if missing:
            raise RuntimeError(f"Paraformer 封存檔缺少必要檔案：{sorted(missing)}")
        self._update_pkg("paraformer_zh", status="ready", progress=100, message="已就緒")

    def _install_cjk_fonts(self, _tmp_dir: Path) -> None:
        cfg = self._sources["cjk_fonts"]
        target_dir = self._fonts_target_dir()
        target_dir.mkdir(parents=True, exist_ok=True)
        existing_dirs = resolve_fonts_dirs(self.app_root)

        specs = [
            (
                "NotoSansTC-Bold.otf",
                str(cfg["sans_url"]),
                list(cfg.get("local_sans_paths") or []),
                0,
                50,
            ),
            (
                "NotoSerifTC-Heavy.otf",
                str(cfg["serif_url"]),
                list(cfg.get("local_serif_paths") or []),
                50,
                100,
            ),
        ]

        for filename, url, local_cands, start_pct, end_pct in specs:
            if any(_file_non_empty(d / filename) for d in existing_dirs):
                self._update_pkg(
                    "cjk_fonts",
                    status="downloading",
                    progress=end_pct,
                    message=f"{filename} 已就緒",
                )
                continue

            dst = target_dir / filename
            local_src = _first_existing_file(local_cands)
            if local_src is not None:
                try:
                    self._update_pkg(
                        "cjk_fonts",
                        status="extracting",
                        progress=end_pct - 10,
                        message=f"複製 {filename}…",
                    )
                    _atomic_copy_file(local_src, dst)
                    continue
                except OSError:
                    pass

            span = max(1, end_pct - start_pct)

            def _on_dl(
                done: int,
                total: int | None,
                *,
                _start: int = start_pct,
                _span: int = span,
                _name: str = filename,
            ) -> None:
                ratio = (done / total) if total and total > 0 else 0.5
                pct = int(min(_start + _span - 1, _start + ratio * _span))
                self._update_pkg(
                    "cjk_fonts", status="downloading", progress=pct, message=f"下載 {_name} {pct}%"
                )

            self._update_pkg(
                "cjk_fonts",
                status="downloading",
                progress=start_pct,
                message=f"正在下載 {filename}…",
            )
            _download_url_to_file(url, dst, progress_cb=_on_dl, timeout_s=180)

        self._update_pkg("cjk_fonts", status="ready", progress=100, message="已就緒")

    def _run_install_sequence(self, package_ids: list[str]) -> dict[str, Any]:
        installers: dict[str, Callable[[Path], None]] = {
            "ffmpeg": self._install_ffmpeg,
            "silero_vad": self._install_silero_vad,
            "paraformer_zh": self._install_paraformer_zh,
            "cjk_fonts": self._install_cjk_fonts,
        }

        with tempfile.TemporaryDirectory(prefix="ss_bootstrap_") as tmp:
            tmp_dir = Path(tmp)
            for pid in package_ids:
                if self._is_package_installed(pid):
                    self._update_pkg(pid, status="ready", progress=100, message="已就緒")
                    continue
                installer = installers.get(pid)
                if installer is None:
                    continue
                try:
                    installer(tmp_dir)
                except Exception as exc:
                    self._update_pkg(
                        pid,
                        status="error",
                        progress=0,
                        message="安裝失敗",
                        error=str(exc),
                    )

        with self._lock:
            self._installing = False
        return self._emit_status()

    def install_packages(self, package_ids: list[str] | None = None) -> dict[str, Any]:
        """Synchronously install missing (or selected) runtime packages."""
        targets = (
            [pid for pid in package_ids if pid in _SPEC_BY_ID]
            if package_ids
            else [spec.id for spec in PACKAGE_SPECS]
        )
        with self._lock:
            self._installing = True
            self._last_error = None
            for pid in targets:
                if not self._is_package_installed(pid):
                    self._runtime_state[pid] = {
                        "status": "queued",
                        "progress": 0,
                        "message": "等待安裝",
                        "error": None,
                    }
        self._emit_status()
        return self._run_install_sequence(targets)

    def start_install(self, package_ids: list[str] | None = None) -> dict[str, Any]:
        """Start background installation if missing packages exist and no install is active."""
        targets = (
            [pid for pid in package_ids if pid in _SPEC_BY_ID]
            if package_ids
            else [spec.id for spec in PACKAGE_SPECS]
        )

        with self._lock:
            if self._installing:
                return {
                    "started": False,
                    "installing": True,
                    "status": self._build_status_locked(),
                }

            missing_targets = [pid for pid in targets if not self._is_package_installed(pid)]
            if not missing_targets:
                return {
                    "started": False,
                    "installing": False,
                    "status": self._build_status_locked(),
                }

            self._installing = True
            self._last_error = None
            for pid in missing_targets:
                self._runtime_state[pid] = {
                    "status": "queued",
                    "progress": 0,
                    "message": "等待安裝",
                    "error": None,
                }
            init_status = self._build_status_locked()

            def _bg() -> None:
                self._run_install_sequence(missing_targets)

            worker = threading.Thread(target=_bg, name="ss-bootstrap", daemon=True)
            self._worker = worker
            worker.start()

        if self._on_update is not None:
            try:
                self._on_update(init_status)
            except Exception:
                pass
        return {
            "started": True,
            "installing": True,
            "status": init_status,
        }
