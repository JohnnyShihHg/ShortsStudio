"""TDD tests for P1-01: portable settings, project store, artifacts, lock, and relocation."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
from shorts_studio.core.artifacts import ArtifactStore
from shorts_studio.core.project import (
    ProjectLockedError,
    ProjectStore,
    compute_fingerprint,
    find_candidate_script_docx,
    prefer_clean_master,
)
from shorts_studio.core.settings import (
    AppSettings,
    PathTraversalError,
    load_settings,
    resolve_data_dir,
    resolve_projects_dir,
    safe_join,
    save_settings,
    validate_relative_path,
)


def _make_fake_media(path: Path, size: int = 160_000, seed: bytes = b"A") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    head = seed * 65536
    mid = b"\x00" * max(0, size - 131072)
    tail = b"Z" * 65536
    content = (head + mid + tail)[:size]
    path.write_bytes(content)
    return path


def _make_minimal_docx(path: Path, text: str = "【第一幕】\n主角：你好") -> Path:
    import zipfile

    path.parent.mkdir(parents=True, exist_ok=True)
    doc_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:body><w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:body>"
        "</w:document>"
    )
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("word/document.xml", doc_xml)
    return path


def test_portable_data_dir_resolution_priority(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app_root = tmp_path / "portable_app"
    app_root.mkdir()

    # 1. Explicit SHORTS_STUDIO_DATA_DIR overrides everything
    custom_data = tmp_path / "custom_data"
    monkeypatch.setenv("SHORTS_STUDIO_DATA_DIR", str(custom_data))
    monkeypatch.setenv("SHORTS_STUDIO_PORTABLE", "1")
    assert resolve_data_dir(app_root=app_root) == custom_data

    # 2. Portable mode via SHORTS_STUDIO_PORTABLE=1 or existing <app_root>/data
    monkeypatch.delenv("SHORTS_STUDIO_DATA_DIR", raising=False)
    assert resolve_data_dir(app_root=app_root) == app_root / "data"

    monkeypatch.delenv("SHORTS_STUDIO_PORTABLE", raising=False)
    (app_root / "data").mkdir()
    assert resolve_data_dir(app_root=app_root) == app_root / "data"

    # 3. Non-portable fallback to %APPDATA%\ShortsStudio
    (app_root / "data").rmdir()
    appdata = tmp_path / "appdata"
    monkeypatch.setenv("APPDATA", str(appdata))
    assert resolve_data_dir(app_root=app_root) == appdata / "ShortsStudio"

    # Settings roundtrip & portable projects dir
    monkeypatch.setenv("SHORTS_STUDIO_PORTABLE", "1")
    data_dir = resolve_data_dir(app_root=app_root)
    settings = AppSettings(
        media_roots={"share": str(tmp_path / "share")},
        portable_mode=True,
    )
    save_settings(settings, data_dir=data_dir)
    loaded = load_settings(data_dir=data_dir)
    assert loaded.media_roots["share"] == str(tmp_path / "share")
    assert resolve_projects_dir(loaded, app_root=app_root) == data_dir / "projects"


@pytest.mark.parametrize(
    "bad_rel",
    [
        "../secret.mp4",
        "a/../b.mp4",
        r"a\..\b.mp4",
        "..",
        r"C:\abs\file.mp4",
        "/etc/passwd",
        r"\\server\share\file.mp4",
        "",
    ],
)
def test_path_traversal_strictly_blocked(tmp_path: Path, bad_rel: str) -> None:
    with pytest.raises((PathTraversalError, ValueError)):
        validate_relative_path(bad_rel)
    with pytest.raises((PathTraversalError, ValueError)):
        safe_join(tmp_path, bad_rel)


def test_fingerprint_ignores_mtime_and_detects_content(tmp_path: Path) -> None:
    media = _make_fake_media(tmp_path / "ep01.mp4", size=200_000, seed=b"X")
    fp1 = compute_fingerprint(media)
    assert fp1.startswith("size:200000+head64k:")
    assert "+tail64k:" in fp1

    # Changing mtime MUST NOT change fingerprint
    os.utime(media, (1_700_000_000, 1_700_000_000))
    assert compute_fingerprint(media) == fp1

    # Changing tail byte MUST change fingerprint
    raw = bytearray(media.read_bytes())
    raw[-10] = ord("Q")
    media.write_bytes(bytes(raw))
    assert compute_fingerprint(media) != fp1


def test_prefer_clean_master_and_auto_find_script_docx(tmp_path: Path) -> None:
    root = tmp_path / "share_root"
    video_dir = root / "YT影片-排播"
    logo_mp4 = _make_fake_media(video_dir / "外送鬼訂單-LOGO.mp4", size=80_000)
    clean_mp4 = _make_fake_media(video_dir / "外送鬼訂單.mp4", size=80_000)

    assert prefer_clean_master(logo_mp4) == clean_mp4
    assert prefer_clean_master(clean_mp4) == clean_mp4

    docx_path = _make_minimal_docx(
        root / "01 腳本" / "第5期" / "1215-外送鬼訂單AI" / "外送鬼訂單.docx"
    )
    found = find_candidate_script_docx(clean_mp4, media_roots={"share": str(root)})
    assert found == docx_path


def test_project_create_portable_move_relocate_and_lock(tmp_path: Path) -> None:
    share_root = tmp_path / "share"
    master_dir = share_root / "YT影片-排播"
    master_logo = _make_fake_media(master_dir / "三國暗影錄-LOGO.mp4", size=140_000, seed=b"S")
    master_clean = _make_fake_media(master_dir / "三國暗影錄.mp4", size=140_000, seed=b"C")
    _make_minimal_docx(share_root / "01 腳本" / "第5期" / "三國暗影錄AI" / "三國暗影錄.docx")

    data_dir = tmp_path / "data"
    settings = AppSettings(
        media_roots={"share_ai_story": str(share_root)},
        projects_dir=str(data_dir / "projects"),
        portable_mode=True,
    )
    save_settings(settings, data_dir=data_dir)
    store = ProjectStore(data_dir=data_dir)

    # Create using -LOGO path -> auto-prefers clean sibling and auto-discovers docx
    ctx = store.create_project(
        master_path=master_logo,
        title="三國暗影錄 Short",
    )
    try:
        assert ctx.project.media[0].path == "YT影片-排播/三國暗影錄.mp4"
        assert ctx.resolve_media_path("m1") == master_clean.resolve()
        assert ctx.project.sources is not None
        assert "script_docx" in ctx.project.sources

        # Advisory lock prevents second live writer
        with pytest.raises(ProjectLockedError):
            store.open_project(ctx.project_dir)

        orig_dir = ctx.project_dir
    finally:
        ctx.close()

    # Stale lock (dead PID) is recovered automatically
    lock_file = orig_dir / ".lock"
    lock_file.write_text(json.dumps({"pid": 999999, "lock_id": "dead"}), encoding="utf-8")

    # Move project folder to another location (portable move) AND archive master video
    moved_proj_dir = tmp_path / "usb_drive" / "三國暗影錄_portable_copy"
    moved_proj_dir.parent.mkdir(parents=True, exist_ok=True)
    orig_dir.rename(moved_proj_dir)

    archived_dir = share_root / "YT影片-已上架"
    archived_dir.mkdir(parents=True, exist_ok=True)
    archived_master = archived_dir / "三國暗影錄.mp4"
    master_clean.rename(archived_master)

    ctx2 = store.open_project(moved_proj_dir)
    try:
        assert ctx2.project.media[0].path == "YT影片-已上架/三國暗影錄.mp4"
        assert ctx2.resolve_media_path("m1") == archived_master.resolve()
    finally:
        ctx2.close()


def test_artifact_store_versioning_and_validation(tmp_path: Path) -> None:
    proj_dir = tmp_path / "proj"
    proj_dir.mkdir()
    artifacts = ArtifactStore(proj_dir)

    narration_v1 = {
        "schema": "narration.v1",
        "mode": "rewrite_narration",
        "episode_part": 1,
        "based_on": {"script": "script/v1"},
        "target_ms": 55000,
        "max_ms": 180000,
        "voice": "first_person",
        "beats": [
            {
                "beat_id": "b1",
                "role": "hook",
                "lines": [{"line_id": "n01", "text": "那晚我看到燈籠"}],
                "locked": False,
            }
        ],
        "estimated_ms": 2000,
    }
    ref1, path1 = artifacts.save_artifact("narration", narration_v1)
    assert ref1 == "narration/v1"
    assert path1.name == "v1.json"

    narration_v2 = dict(narration_v1)
    narration_v2["estimated_ms"] = 2500
    ref2, _ = artifacts.save_artifact("narration", narration_v2)
    assert ref2 == "narration/v2"
    assert artifacts.latest_version("narration") == 2
    loaded = artifacts.load_artifact("narration")
    assert loaded is not None
    assert loaded["estimated_ms"] == 2500
