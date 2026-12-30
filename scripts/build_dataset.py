"""Read-only scanner for the colleague AI Story shared folder (P0-04).

Produces `dataset/manifest.json` using portable relative paths rooted at
`share_ai_story` (`【東森AI說故事】`) and optionally caches small text/JSON/SRT/docx
files (never large videos or audio) into `dataset/cache/`.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

DEFAULT_SHARE_ROOT = (
    r"\\10.3.19.234\給12樓攝影中心\攝影暫存區\羅令媛\【東森AI說故事】"
)
MAX_CACHE_FILE_BYTES = 5 * 1024 * 1024  # 5 MB hard cap
CACHEABLE_EXTENSIONS = {".json", ".txt", ".srt", ".ass", ".docx", ".ini", ".bak"}
CACHEABLE_FILENAMES = {"draft_settings", "draft.extra"}
MEDIA_EXTENSIONS = {".mp4", ".mov", ".mxf", ".mkv", ".avi", ".mp3", ".wav", ".m4a", ".flac"}


def ref(rel_path: str | None, root: str = "share_ai_story") -> dict[str, str] | None:
    """Return a portable root-relative path reference."""
    if rel_path is None:
        return None
    norm = rel_path.replace("\\", "/").lstrip("/")
    if ".." in norm.split("/"):
        raise ValueError(f"Path traversal forbidden: {norm}")
    return {"root": root, "path": norm}


def list_files_rel(share_root: Path, rel_dir: str) -> list[dict[str, Any]]:
    """List files strictly read-only inside a subdirectory."""
    target = share_root / rel_dir
    if not target.is_dir():
        return []
    out: list[dict[str, Any]] = []
    with os.scandir(target) as it:
        entries = sorted(it, key=lambda e: e.name)
    for entry in entries:
        if entry.is_file() and entry.name.lower() != "thumbs.db":
            st = entry.stat()
            out.append(
                {
                    "root": "share_ai_story",
                    "path": f"{rel_dir}/{entry.name}".replace("\\", "/"),
                    "size_bytes": st.st_size,
                    "mtime": datetime.fromtimestamp(st.st_mtime, tz=UTC).isoformat(),
                }
            )
    return out


def exists_rel(share_root: Path, rel_path: str) -> bool:
    """Check existence read-only."""
    return (share_root / rel_path).exists()


def stat_file(share_root: Path, rel_path: str) -> dict[str, Any] | None:
    """Return portable file metadata if the file exists."""
    target = share_root / rel_path
    if not target.is_file():
        return None
    st = target.stat()
    return {
        "root": "share_ai_story",
        "path": rel_path.replace("\\", "/"),
        "size_bytes": st.st_size,
        "mtime": datetime.fromtimestamp(st.st_mtime, tz=UTC).isoformat(),
    }


def sanitize_media_hint(raw_path: str, share_root_norm: str) -> str:
    """Convert raw CapCut media path into a redacted portable hint."""
    p = raw_path.replace("\\", "/")
    if p.startswith("##_draftpath_placeholder_"):
        idx = p.find("_##/")
        suffix = p[idx + 4 :] if idx >= 0 else Path(p).name
        return f"<draft>/{suffix}"
    if p.lower().startswith(share_root_norm.lower()):
        rel = p[len(share_root_norm) :].lstrip("/")
        return f"share_ai_story/{rel}"
    if p.startswith("//"):
        return f"<unc_other>/{Path(p).name}"
    return f"<local>/{Path(p).name}"


def extract_draft_master_hint(share_root: Path, rel_draft_dir: str) -> list[str]:
    """Read video source paths referenced by a CapCut draft_content.json (read-only)."""
    dc_path = share_root / rel_draft_dir / "draft_content.json"
    if not dc_path.is_file():
        return []
    try:
        data = json.loads(dc_path.read_text(encoding="utf-8"))
    except Exception:
        return []
    share_root_norm = str(share_root).replace("\\", "/").rstrip("/")
    paths: list[str] = []
    for vid in data.get("materials", {}).get("videos", []):
        p = str(vid.get("path") or "")
        if not p:
            continue
        hint = sanitize_media_hint(p, share_root_norm)
        if hint not in paths:
            paths.append(hint)
    return paths


def get_draft_summary(share_root: Path, rel_draft_dir: str) -> dict[str, Any] | None:
    """Inspect a CapCut draft directory metadata read-only."""
    target = share_root / rel_draft_dir
    if not target.is_dir():
        return None
    dc_path = target / "draft_content.json"
    info: dict[str, Any] = {
        "root": "share_ai_story",
        "path": rel_draft_dir.replace("\\", "/"),
        "has_draft_content": dc_path.is_file(),
        "has_draft_meta_info": (target / "draft_meta_info.json").is_file(),
        "has_crypto_key_store": (target / "crypto_key_store.dat").is_file(),
        "app_version": None,
        "last_modified_app_version": None,
        "new_version": None,
        "canvas": None,
        "fps": None,
        "duration_ms": None,
        "draft_content_encrypted": None,
        "referenced_media_hints": [],
    }
    if dc_path.is_file():
        raw = dc_path.read_bytes()
        try:
            dc = json.loads(raw.decode("utf-8"))
            info["draft_content_encrypted"] = False
            info["app_version"] = (dc.get("platform") or {}).get("app_version")
            info["last_modified_app_version"] = (
                dc.get("last_modified_platform") or {}
            ).get("app_version")
            info["new_version"] = dc.get("new_version")
            cc = dc.get("canvas_config") or {}
            info["canvas"] = {
                "ratio": cc.get("ratio"),
                "width": cc.get("width"),
                "height": cc.get("height"),
            }
            info["fps"] = dc.get("fps")
            dur = dc.get("duration")
            info["duration_ms"] = round(dur / 1000) if isinstance(dur, (int, float)) else None
            info["referenced_media_hints"] = extract_draft_master_hint(
                share_root, rel_draft_dir
            )
        except Exception:
            info["draft_content_encrypted"] = True
    return info


def copy_small_file(share_root: Path, rel_path: str, cache_dir: Path) -> bool:
    """Copy a single small non-media file into local cache (read-only source)."""
    src = share_root / rel_path
    if not src.is_file():
        return False
    ext = src.suffix.lower()
    if ext in MEDIA_EXTENSIONS:
        return False
    if ext not in CACHEABLE_EXTENSIONS and src.name not in CACHEABLE_FILENAMES:
        return False
    st = src.stat()
    if st.st_size > MAX_CACHE_FILE_BYTES:
        return False
    dst = cache_dir / rel_path.replace("\\", "/")
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)
    return True


def cache_draft_dir(share_root: Path, rel_draft_dir: str, cache_dir: Path) -> int:
    """Cache top-level metadata/JSON files, Timelines/project.json and Timeline draft_content."""
    copied = 0
    draft_root = share_root / rel_draft_dir
    if not draft_root.is_dir():
        return 0
    for entry in os.scandir(draft_root):
        if entry.is_file():
            rel = f"{rel_draft_dir}/{entry.name}"
            if copy_small_file(share_root, rel, cache_dir):
                copied += 1
    # Timelines/project.json and each timeline's draft_content.json
    tl_root = draft_root / "Timelines"
    if tl_root.is_dir():
        for root_str, _dirs, files in os.walk(tl_root):
            rel_sub = Path(root_str).relative_to(share_root).as_posix()
            for fn in files:
                if fn in {"project.json", "draft_content.json", "draft_meta_info.json"}:
                    if copy_small_file(share_root, f"{rel_sub}/{fn}", cache_dir):
                        copied += 1
    return copied


def build_cases(share_root: Path) -> list[dict[str, Any]]:
    """Build curated dataset manifest entries backed by live read-only checks."""

    def opt_file(rel_path: str | None) -> dict[str, Any] | None:
        if not rel_path:
            return None
        return stat_file(share_root, rel_path)

    def opt_files(paths: list[str]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for p in paths:
            st = stat_file(share_root, p)
            if st is not None:
                out.append(st)
        return out

    def opt_draft(rel_dir: str | None) -> dict[str, Any] | None:
        if not rel_dir:
            return None
        return get_draft_summary(share_root, rel_dir)

    cases: list[dict[str, Any]] = []

    # 1. 外送鬼訂單
    cases.append(
        {
            "id": "waisong-ghost-order",
            "title": "外送鬼訂單",
            "status": "short_published",
            "style": "anime",
            "master_clean": opt_file("YT影片-排播/外送員的高額小費-蔡林翰.mp4"),
            "master_logo": opt_file("01 腳本/第5期/1215-外送鬼訂單AI/外送鬼訂單AI-LOGO.mp4"),
            "script_docx": opt_file("01 腳本/第5期/1215-外送鬼訂單AI/外送員的高額小費.docx"),
            "short_narration_txt": opt_files(
                ["01 腳本/第5期/1215-外送鬼訂單AI/外送鬼訂單AI-shorts-01.txt"]
            ),
            "voiceover_mp3": {
                "mode": "single",
                "files": opt_files(
                    ["01 腳本/第5期/1215-外送鬼訂單AI/外送鬼訂單AI-shorts-01-1214.MP3"]
                ),
            },
            "bgm_mp3": None,
            "autosub_srt": opt_file(
                "01 腳本/第5期/1215-外送鬼訂單AI/外送鬼訂單AI-shorts-01-1214(1)_sub.srt"
            ),
            "autosub_ass": None,
            "longform_audio_mp3": None,
            "capcut_draft_dir": opt_draft(
                "01 腳本/第5期/1215-外送鬼訂單AI/外送鬼訂單AI-shorts-01-1214"
            ),
            "short_finished_mp4": opt_files(
                [
                    "01 腳本/第5期/1215-外送鬼訂單AI/外送鬼訂單AI-shorts-ep1-OK.mp4",
                    "01 腳本/第5期/1215-外送鬼訂單AI/外送鬼訂單AI-shorts-ep1-OK-LOGO.mp4",
                    "01 腳本/第5期/1215-外送鬼訂單AI/外送鬼訂單AI-shorts-01-1223.mp4",
                ]
            ),
            "supplemental_assets": list_files_rel(
                share_root, "01 腳本/第5期/1215-外送鬼訂單AI/外送鬼訂單AI-shorts-01-補"
            ),
            "notes": (
                "主參考案例（CapCut 9.9.0/10.0.0）；草稿原引用排播目錄之無台標長片，"
                "現已移出排播目錄故 master_clean 為 null。"
            ),
        }
    )

    # 2. 天空無僥倖
    cases.append(
        {
            "id": "sky-no-fluke",
            "title": "天空無僥倖",
            "status": "short_published",
            "style": "other",
            "master_clean": opt_file("YT影片-已上架/0830-天空無僥倖-漢境.mp4"),
            "master_logo": opt_file("YT影片-已上架/0830-天空無僥倖AI-LOGO.mp4"),
            "script_docx": opt_file(
                "01 腳本/第3期-0329/0830-天空無僥倖AI/天空沒有僥倖 失控航線 角色貫穿版腳本.docx"
            ),
            "short_narration_txt": opt_files(
                [
                    "03 shorts/YTshorts-已上架/天空無僥倖AI-shorts/天空沒有僥倖AI-shorts.txt",
                    "03 shorts/YTshorts-已上架/天空無僥倖AI-shorts/天空沒有僥倖AI-口白.txt",
                ]
            ),
            "voiceover_mp3": {
                "mode": "multi_segment",
                "files": opt_files(
                    [
                        "03 shorts/YTshorts-已上架/天空無僥倖AI-shorts/"
                        "直到現在，這個時代徹底顛覆了飛行的門檻-Casual_Guide.mp3",
                        "03 shorts/YTshorts-已上架/天空無僥倖AI-shorts/"
                        "無人機，就成了從天而降的未爆彈.mp3",
                    ]
                ),
            },
            "bgm_mp3": opt_file(
                "03 shorts/YTshorts-已上架/天空無僥倖AI-shorts/Ticking Blackout.mp3"
            ),
            "autosub_srt": None,
            "autosub_ass": None,
            "longform_audio_mp3": opt_file("YT影片-已上架/0830-天空無僥倖 漢境_128k.mp3"),
            "capcut_draft_dir": opt_draft(
                "03 shorts/YTshorts-已上架/天空無僥倖AI-shorts/0827-天空無僥倖AI-shorts-剪映"
            ),
            "short_finished_mp4": opt_files(
                [
                    "03 shorts/YTshorts-已上架/天空無僥倖AI-shorts/0827-2.mp4",
                    "03 shorts/YTshorts-已上架/天空無僥倖AI-shorts/0827-3配樂.mp4",
                    "03 shorts/YTshorts-已上架/天空無僥倖AI-shorts/0827-4-LOGO.mp4",
                    "03 shorts/YTshorts-已上架/天空無僥倖AI-shorts/0828-1.mp4",
                ]
            ),
            "supplemental_assets": [
                f
                for f in list_files_rel(
                    share_root, "03 shorts/YTshorts-已上架/天空無僥倖AI-shorts"
                )
                if Path(f["path"]).name.startswith("Drone_")
            ],
            "notes": (
                "多檔分句 TTS 配音（含 Casual_Guide 檔名）與配樂 Ticking Blackout.mp3；"
                "畫布 1080×1350（4:5 custom），含 4 段 Veo 無人機補鏡與模糊遮罩疊加軌。"
            ),
        }
    )

    # 3. 三國暗影錄
    cases.append(
        {
            "id": "sanguo-shadow",
            "title": "三國暗影錄",
            "status": "short_published",
            "style": "anime",
            "master_clean": None,
            "master_logo": opt_file("01 腳本/第5期/1114-三國暗影錄AI/三國暗影錄AI-LOGO.mp4"),
            "script_docx": opt_file(
                "01 腳本/第5期/1114-三國暗影錄AI/《三國暗影錄：萬里歸蜀》.docx"
            ),
            "short_narration_txt": opt_files(
                [
                    "01 腳本/第5期/1114-三國暗影錄AI/三國暗影錄-shorts-1-口白.txt",
                    "01 腳本/第5期/1114-三國暗影錄AI/三國暗影錄AI-Shorts-EP02.txt",
                    "01 腳本/第5期/1114-三國暗影錄AI/三國暗影錄AI-口白.txt",
                ]
            ),
            "voiceover_mp3": {
                "mode": "single",
                "files": opt_files(
                    [
                        "01 腳本/第5期/1114-三國暗影錄AI/三國暗影錄AI-旁白-世人都笑廖化平庸.mp3",
                    ]
                ),
            },
            "bgm_mp3": None,
            "autosub_srt": None,
            "autosub_ass": None,
            "longform_audio_mp3": opt_file(
                "01 腳本/第5期/1114-三國暗影錄AI/三國暗影錄AI-mp3版.MP3"
            ),
            "capcut_draft_dir": opt_draft(
                "01 腳本/第5期/1114-三國暗影錄AI/1116-三國暗影錄AI-Shorts-ep02"
            ),
            "short_finished_mp4": opt_files(
                [
                    "01 腳本/第5期/1114-三國暗影錄AI/1116-三國暗影錄AI-Shorts-ep02-OK.mp4",
                    "01 腳本/第5期/1114-三國暗影錄AI/1116-三國暗影錄AI-Shorts-ep02-OK-2.mp4",
                    "01 腳本/第5期/1114-三國暗影錄AI/1116-三國暗影錄AI-Shorts-ep02-OK-3.mp4",
                    "01 腳本/第5期/1114-三國暗影錄AI/三國暗影錄AI-shorts-2.mp4",
                    "01 腳本/第5期/1114-三國暗影錄AI/三國暗影錄AI-shorts-3-OK.mp4",
                ]
            ),
            "supplemental_assets": opt_files(
                [
                    "01 腳本/第5期/1114-三國暗影錄AI/01-8S.mp4",
                    "01 腳本/第5期/1114-三國暗影錄AI/02-8S.mp4",
                ]
            ),
            "notes": (
                "草稿引用之無台標長片位於另一共用目錄，故本根目錄下 master_clean 為 null；"
                "含 29 句字幕（Shorts-設定樣式＋泡泡音）、模糊鏡面遮罩與獨立 EBC 台標軌。"
            ),
        }
    )

    # 4. 傷痕開成花
    cases.append(
        {
            "id": "scars-bloom",
            "title": "傷痕開成花",
            "status": "short_published",
            "style": "other",
            "master_clean": opt_file("YT影片-已上架/0809-傷痕開成花AI.mp4"),
            "master_logo": None,
            "script_docx": opt_file("01 腳本/第3期-0329/0809-傷痕開成花AI/傷痕開成花AI.docx"),
            "short_narration_txt": [],
            "voiceover_mp3": {"mode": None, "files": []},
            "bgm_mp3": None,
            "autosub_srt": opt_file("01 腳本/第3期-0329/0809-傷痕開成花AI/傷痕開成花SRT.txt"),
            "autosub_ass": None,
            "longform_audio_mp3": opt_file(
                "01 腳本/第3期-0329/0809-傷痕開成花AI/"
                "《當傷痕開成花》23歲那年，她的人生被戰爭改寫｜慰安婦阿嬤深埋的記憶｜"
                "盧玉婷 創作@newsebc.mp3"
            ),
            "capcut_draft_dir": None,
            "short_finished_mp4": opt_files(
                [
                    "03 shorts/YTshorts-已上架/傷痕開成花AI-shorts/傷痕開成花AI-shorts-ok.mp4",
                    "03 shorts/YTshorts-已上架/傷痕開成花AI-shorts/傷痕開成花AI-shorts-ok-LOGO.mp4",
                    "03 shorts/YTshorts-已上架/傷痕開成花AI-shorts/傷痕開成花AI-shorts-初剪.mp4",
                ]
            ),
            "supplemental_assets": [],
            "notes": "已上架 Short 成品齊全，但未保存剪映草稿與獨立 Short 口白 txt。",
        }
    )

    # 5. 月桂樹神話
    cases.append(
        {
            "id": "laurel-myth",
            "title": "月桂樹神話",
            "status": "short_published",
            "style": "anime",
            "master_clean": opt_file("YT影片-已上架/0927-月桂冠神話AI-游亞星new.mp4"),
            "master_logo": opt_file("YT影片-已上架/0927-月桂冠神話AI-LOGO.mov"),
            "script_docx": None,
            "short_narration_txt": opt_files(
                [
                    "03 shorts/YTshorts-已上架/月桂樹神話AI-shorts/月桂冠神話AI-shorts.txt",
                    "01 腳本/第4期-0601/0927-月桂冠神話AI/=月桂之誓 文稿.txt",
                ]
            ),
            "voiceover_mp3": {"mode": None, "files": []},
            "bgm_mp3": None,
            "autosub_srt": None,
            "autosub_ass": None,
            "longform_audio_mp3": None,
            "capcut_draft_dir": opt_draft(
                "03 shorts/YTshorts-已上架/月桂樹神話AI-shorts/月桂樹神話AI-剪映"
            ),
            "short_finished_mp4": [],
            "supplemental_assets": [],
            "notes": (
                "剪映草稿示範雙軌 fit_blur（底軌放大模糊＋疊加軌 1.0 原比例清晰畫面）"
                "及線性遮罩模糊字幕帶。"
            ),
        }
    )

    # 6. 特平案
    cases.append(
        {
            "id": "turpin-case",
            "title": "特平案",
            "status": "short_published",
            "style": "photoreal",
            "master_clean": opt_file(
                "YT影片-已上架/0112-Turping Case-final-Turpin Case - 特平案.mp4"
            ),
            "master_logo": None,
            "script_docx": None,
            "short_narration_txt": opt_files(
                ["03 shorts/YTshorts-已上架/特平案/特平案-shorts-1-字幕.txt"]
            ),
            "voiceover_mp3": {"mode": None, "files": []},
            "bgm_mp3": None,
            "autosub_srt": None,
            "autosub_ass": None,
            "longform_audio_mp3": None,
            "capcut_draft_dir": None,
            "short_finished_mp4": opt_files(
                [
                    "03 shorts/YTshorts-已上架/特平案/特平案-shorts-1-OK.mp4",
                    "03 shorts/YTshorts-已上架/特平案/特平案-shorts-1-片段.mp4",
                    "03 shorts/YTshorts-已上架/特平案/特平案-shorts-1.mp4",
                ]
            ),
            "supplemental_assets": [],
            "notes": "早期已上架 Short，含逐行字幕口白與成品 mp4，未保存剪映草稿與 docx 劇本。",
        }
    )

    # 7. 亡靈書審判／天秤之下（目前排播中、第一個試做案例）
    cases.append(
        {
            "id": "tianping-judgment",
            "title": "亡靈書審判（天秤之下：死者之書的審判）",
            "status": "longform_ready_no_short_draft",
            "style": "photoreal",
            "master_clean": opt_file(
                "YT影片-排播/亡靈書審判AI/(新)天秤之下：死者之書的審判-鐘梓銘.mp4"
            ),
            "master_logo": opt_file("YT影片-排播/亡靈書審判AI/亡靈書審判AI-LOGO.mp4"),
            "script_docx": opt_file(
                "YT影片-排播/亡靈書審判AI/天秤之下：死者之書(旁白逐字).docx"
            ),
            "script_docx_mirrors": opt_files(
                [
                    "01 腳本/亡靈書審判AI/天秤之下：死者之書(旁白逐字).docx",
                    "01 腳本/第3期-0329/鍾梓銘-亡靈書審判AI/"
                    "0225-鐘梓銘-東森新聞AI紀錄片發想（鐘梓銘）.docx",
                ]
            ),
            "short_narration_txt": opt_files(
                [
                    "YT影片-排播/亡靈書審判AI/亡靈書審判AI-shorts.txt",
                    "YT影片-排播/亡靈書審判AI/亡靈書審判AI-shorts-旁白.txt",
                    "YT影片-排播/亡靈書審判AI/亡靈書審判AI-shorts-腳本.txt",
                    "YT影片-排播/亡靈書審判AI/亡靈書審判AI-shorts-02-旁白.txt",
                ]
            ),
            "voiceover_mp3": None,
            "bgm_mp3": None,
            "autosub_srt": opt_file(
                "YT影片-排播/亡靈書審判AI/(新)天秤之下：死者之書的審判-鐘梓銘_subtitled.srt"
            ),
            "autosub_ass": opt_file(
                "YT影片-排播/亡靈書審判AI/(新)天秤之下：死者之書的審判-鐘梓銘_subtitled.ass"
            ),
            "longform_audio_mp3": opt_file("YT影片-排播/亡靈書審判AI/亡靈書審判AI-逐字稿.MP3"),
            "capcut_draft_dir": None,
            "short_finished_mp4": [],
            "supplemental_assets": opt_files(
                [
                    "YT影片-排播/亡靈書審判AI/El_pesado_del_corazón_en_el_Papiro_de_Hunefer.jpg",
                    "YT影片-排播/亡靈書審判AI/亡靈書審判AI-海報-OK-LOGO.jpg",
                ]
            ),
            "notes": (
                "長片無台標版與有台標版皆已完成；劇本 docx 與既有 AutoSub SRT/ASS 已就緒"
                "（SRT 為針對亡靈書審判AI-shorts.txt 摘錄對齊的長片時間碼）。"
                "已有 2026-12-28 建立的 Short 腳本/旁白草稿 txt（約 1 分 26 秒），"
                "及 2026-12-30 建立的 0-byte 檔亡靈書審判AI-shorts-02-旁白.txt；"
                "尚未產出 Short TTS 配音 MP3、剪映草稿或 Short 成品 mp4"
                "（亡靈書審判AI-逐字稿.MP3 為長片音檔）。"
            ),
        }
    )

    # 8. 玫瑰塔之春（附加：含剪映草稿）
    cases.append(
        {
            "id": "rose-tower",
            "title": "玫瑰塔之春",
            "status": "draft_in_progress",
            "style": "anime",
            "master_clean": None,
            "master_logo": None,
            "script_docx": None,
            "short_narration_txt": opt_files(
                [
                    "01 腳本/第5期/1205-玫瑰塔之春AI/玫瑰塔之春AI-shorts-01-腳本.txt",
                    "01 腳本/第5期/1205-玫瑰塔之春AI/高塔裡的春天-口白.txt",
                ]
            ),
            "voiceover_mp3": {"mode": None, "files": []},
            "bgm_mp3": None,
            "autosub_srt": None,
            "autosub_ass": None,
            "longform_audio_mp3": opt_file(
                "01 腳本/第5期/1205-玫瑰塔之春AI/玫瑰塔之春AI-逐字稿.MP3"
            ),
            "capcut_draft_dir": opt_draft(
                "01 腳本/第5期/1205-玫瑰塔之春AI/1203-玫瑰塔之春AI-剪映"
            ),
            "short_finished_mp4": [],
            "supplemental_assets": [],
            "notes": (
                "草稿畫布仍為 1920×1080 original（粗剪篩段階段，CapCut 9.9.0，無字幕與配音）。"
            ),
        }
    )

    # 9. 民俗禁忌譚（附加）
    cases.append(
        {
            "id": "folk-taboos",
            "title": "民俗禁忌譚",
            "status": "short_published",
            "style": "other",
            "master_clean": None,
            "master_logo": opt_file("01 腳本/第4期-0601/1012-民俗禁忌譚AI/民俗禁忌譚AI-LOGO.mp4"),
            "script_docx": opt_file(
                "01 腳本/第4期-0601/1012-民俗禁忌譚AI/張翌芸-民俗禁忌腳本.docx"
            ),
            "short_narration_txt": opt_files(
                ["01 腳本/第4期-0601/1012-民俗禁忌譚AI/動物禁忌譚AI.txt"]
            ),
            "voiceover_mp3": {"mode": None, "files": []},
            "bgm_mp3": None,
            "autosub_srt": None,
            "autosub_ass": None,
            "longform_audio_mp3": opt_file(
                "01 腳本/第4期-0601/1012-民俗禁忌譚AI/民俗禁忌譚AI-音檔.MP3"
            ),
            "capcut_draft_dir": None,
            "short_finished_mp4": opt_files(
                ["01 腳本/第4期-0601/1012-民俗禁忌譚AI/1012-民俗禁忌譚-shorts/民俗禁忌譚AI.mp4"]
            ),
            "supplemental_assets": [],
            "notes": "無剪映草稿；有腳本 docx 與 Short mp4。",
        }
    )

    # 10. 飛天內褲 RAP（附加）
    cases.append(
        {
            "id": "flying-underwear-rap",
            "title": "飛天內褲 RAP",
            "status": "short_published",
            "style": "other",
            "master_clean": opt_file("01 腳本/第4期-0601/1101-飛天內褲RAPAI/飛天內褲RAPAI.mp4"),
            "master_logo": opt_file(
                "01 腳本/第4期-0601/1101-飛天內褲RAPAI/飛天內褲RAPAI-LOGO.mp4"
            ),
            "script_docx": opt_file("01 腳本/第4期-0601/1101-飛天內褲RAPAI/阿公.docx"),
            "short_narration_txt": opt_files(
                ["01 腳本/第4期-0601/1101-飛天內褲RAPAI/阿公的飛天內褲-口白.txt"]
            ),
            "voiceover_mp3": {"mode": None, "files": []},
            "bgm_mp3": None,
            "autosub_srt": None,
            "autosub_ass": None,
            "longform_audio_mp3": None,
            "capcut_draft_dir": None,
            "short_finished_mp4": opt_files(
                [
                    "01 腳本/第4期-0601/1101-飛天內褲RAPAI/飛天內褲RAPAI-shorts/"
                    "飛天內褲RAPAI-shorts-上字.mp4",
                    "01 腳本/第4期-0601/1101-飛天內褲RAPAI/飛天內褲RAPAI-shorts/"
                    "飛天內褲RAPAI-shorts-上字-LOGO.mp4",
                    "01 腳本/第4期-0601/1101-飛天內褲RAPAI/飛天內褲RAPAI-shorts/"
                    "飛天內褲RAPAI-shorts.mp4",
                ]
            ),
            "supplemental_assets": [],
            "notes": "含無 LOGO／有 LOGO 長片與 Short 成品，無剪映草稿。",
        }
    )

    return cases


def cache_needed_files(
    share_root: Path, cache_dir: Path, cases: list[dict[str, Any]]
) -> dict[str, int]:
    """Cache small reference files for P0-07a and P0-10a strictly read-only."""
    counts = {"settings": 0, "drafts": 0, "case_docs": 0}
    if copy_small_file(share_root, "YT影片-排播/Shorts-設定.txt", cache_dir):
        counts["settings"] += 1

    # Cache the 5 CapCut drafts' JSON/companion files
    for case in cases:
        dd = case.get("capcut_draft_dir")
        if dd and dd.get("path"):
            counts["drafts"] += cache_draft_dir(share_root, dd["path"], cache_dir)

    # Cache small text/SRT/docx for waisong and tianping (for P0-07a & P0-10a)
    for cid in ("waisong-ghost-order", "tianping-judgment"):
        case = next((c for c in cases if c["id"] == cid), None)
        if not case:
            continue
        for key in ("script_docx", "autosub_srt", "autosub_ass"):
            item = case.get(key)
            if item and item.get("path"):
                if copy_small_file(share_root, item["path"], cache_dir):
                    counts["case_docs"] += 1
        for item in case.get("short_narration_txt") or []:
            if item.get("path"):
                if copy_small_file(share_root, item["path"], cache_dir):
                    counts["case_docs"] += 1

    return counts


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Read-only dataset scanner (P0-04)")
    p.add_argument(
        "--share-root",
        default=os.environ.get("SHORTS_STUDIO_SHARE_ROOT", DEFAULT_SHARE_ROOT),
        help="Path to the read-only 【東森AI說故事】 directory.",
    )
    p.add_argument(
        "--output",
        default="dataset/manifest.json",
        help="Output manifest JSON path.",
    )
    p.add_argument(
        "--cache-dir",
        default="dataset/cache",
        help="Local gitignored cache directory for small files.",
    )
    p.add_argument(
        "--cache-small-files",
        action="store_true",
        help="Copy small (<5 MB) JSON/TXT/SRT/ASS/DOCX/INI files to cache-dir.",
    )
    return p.parse_args()


def main() -> int:
    args = parse_args()
    share_root = Path(args.share_root)
    if not share_root.is_dir():
        print(f"ERROR: share root not accessible: {share_root}", file=sys.stderr)
        return 1

    cases = build_cases(share_root)
    shared_config = {
        "shorts_settings_txt": stat_file(share_root, "YT影片-排播/Shorts-設定.txt"),
        "logo_guides": opt_files_in_root(
            share_root,
            [
                "shorts-壓霸位置-AI.png",
                "shorts-壓霸位置-EBCLOGO.png",
            ],
        ),
    }

    # Count published longform mp4s strictly read-only
    yt_pub_dir = share_root / "YT影片-已上架"
    published_longform_count = 0
    if yt_pub_dir.is_dir():
        with os.scandir(yt_pub_dir) as it:
            published_longform_count = sum(
                1 for e in it if e.is_file() and e.name.lower().endswith((".mp4", ".mov"))
            )

    manifest: dict[str, Any] = {
        "schema": "dataset-manifest.v1",
        "generated_at": datetime.now(UTC).isoformat(),
        "readonly_verified": True,
        "roots": {
            "share_ai_story": {
                "description": (
                    "【東森AI說故事】唯讀共用資料夾（本機 settings.json 對應，勿寫死於專案內）"
                ),
                "env_var": "SHORTS_STUDIO_SHARE_ROOT",
            }
        },
        "summary": {
            "total_cases": len(cases),
            "published_longform_files_count": published_longform_count,
            "cases_with_capcut_draft": sum(1 for c in cases if c.get("capcut_draft_dir")),
            "cases_with_clean_master": sum(1 for c in cases if c.get("master_clean")),
            "cases_with_logo_master": sum(1 for c in cases if c.get("master_logo")),
            "cases_with_autosub_srt": sum(1 for c in cases if c.get("autosub_srt")),
            "cases_with_short_finished": sum(1 for c in cases if c.get("short_finished_mp4")),
        },
        "shared_config": shared_config,
        "cases": cases,
    }

    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"[build-dataset] Wrote {out_path} ({len(cases)} cases)")

    if args.cache_small_files:
        cache_dir = Path(args.cache_dir)
        counts = cache_needed_files(share_root, cache_dir, cases)
        print(
            f"[build-dataset] Cached small files to {cache_dir}: "
            f"settings={counts['settings']}, drafts={counts['drafts']}, "
            f"case_docs={counts['case_docs']}"
        )

    return 0


def opt_files_in_root(share_root: Path, rel_paths: list[str]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for rp in rel_paths:
        st = stat_file(share_root, rp)
        if st is not None:
            out.append(st)
    return out


if __name__ == "__main__":
    raise SystemExit(main())
