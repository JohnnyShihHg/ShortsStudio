"""External 9:16 video and static image (still) importer for missing-shot fulfillment (P1-10)."""

from __future__ import annotations

import hashlib
import shutil
from collections.abc import Sequence
from pathlib import Path
from typing import Literal

from PIL import Image

from shorts_studio.core.schemas import (
    AssetProvenance,
    CropKey,
    CropSpec,
    MediaAsset,
    MediaRangeSrc,
    VideoClip,
    VideoFx,
)
from shorts_studio.media._proc import probe_media

_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}


def _fingerprint_file(path: Path) -> str:
    size = path.stat().st_size
    h = hashlib.sha1()
    with path.open("rb") as f:
        h.update(f.read(65536))
    return f"size:{size}+head64k:{h.hexdigest()[:16]}"


def import_external_assets(
    paths: Sequence[str | Path],
    project_dir: str | Path,
    origin: Literal["external", "ai_generated"] = "ai_generated",
    request_id: str | None = None,
    tool: str | None = None,
    prompt: str | None = None,
    created_by: str = "user",
    duration_ms: int = 4000,
    at_ms: int = 0,
    start_index: int = 1,
) -> tuple[list[MediaAsset], list[VideoClip]]:
    """Copy external videos/stills into project/assets/ and create V2 overlay clips."""
    proj = Path(project_dir)
    assets_dir = proj / "assets"
    assets_dir.mkdir(parents=True, exist_ok=True)

    media_assets: list[MediaAsset] = []
    v2_clips: list[VideoClip] = []
    cursor_ms = max(0, int(at_ms))

    for idx, raw_src in enumerate(paths):
        src = Path(raw_src)
        if not src.is_file():
            raise FileNotFoundError(f"External asset not found: {src}")

        seq = start_index + idx
        dst_name = src.name
        dst = assets_dir / dst_name
        if dst.exists() and dst.resolve() != src.resolve():
            dst_name = f"{src.stem}_{seq:02d}{src.suffix}"
            dst = assets_dir / dst_name
        if src.resolve() != dst.resolve():
            shutil.copy2(src, dst)

        ext = dst.suffix.lower()
        asset_id = f"ext_{seq:03d}"
        prov = AssetProvenance(
            tool=tool,
            prompt=prompt,
            created_by=created_by,
            request_id=request_id,
        )

        if ext in _IMAGE_EXTS:
            with Image.open(dst) as im:
                w, h = im.size
            clip_dur = max(500, int(duration_ms))
            media_assets.append(
                MediaAsset(
                    asset_id=asset_id,
                    root="project",
                    path=f"assets/{dst.name}",
                    kind="still",
                    origin=origin,
                    fingerprint=_fingerprint_file(dst),
                    duration_ms=clip_dur,
                    width=w,
                    height=h,
                    fps=30.0,
                    provenance=prov,
                )
            )
            v2_clips.append(
                VideoClip(
                    clip_id=f"v_ext_{seq:03d}",
                    at_ms=cursor_ms,
                    src=MediaRangeSrc(asset_id=asset_id, in_ms=0, out_ms=clip_dur),
                    layout="fill",
                    crop=CropSpec(
                        mode="keyframes",
                        keys=[
                            CropKey(t=0, cx=0.5, cy=0.5, zoom=1.0),
                            CropKey(t=clip_dur, cx=0.5, cy=0.48, zoom=1.08),
                        ],
                    ),
                    fx=VideoFx(sub_blur="off"),
                    locked=True,
                    by="user",
                    reason="匯入外部補拍靜態圖（預設緩推鏡並關閉燒入字幕遮罩）",
                )
            )
            cursor_ms += clip_dur
        else:
            meta = probe_media(dst)
            clip_dur = max(500, int(meta["duration_ms"] or duration_ms))
            media_assets.append(
                MediaAsset(
                    asset_id=asset_id,
                    root="project",
                    path=f"assets/{dst.name}",
                    kind="external_video",
                    origin=origin,
                    fingerprint=_fingerprint_file(dst),
                    duration_ms=clip_dur,
                    width=int(meta["width"] or 1080),
                    height=int(meta["height"] or 1920),
                    fps=float(meta["fps"] or 30.0),
                    provenance=prov,
                )
            )
            v2_clips.append(
                VideoClip(
                    clip_id=f"v_ext_{seq:03d}",
                    at_ms=cursor_ms,
                    src=MediaRangeSrc(asset_id=asset_id, in_ms=0, out_ms=clip_dur),
                    layout="fill",
                    crop=CropSpec(mode="center", cx=0.5, cy=0.5, zoom=1.0),
                    fx=VideoFx(sub_blur="off"),
                    locked=True,
                    by="user",
                    reason="匯入外部 9:16 補拍影片（關閉原片字幕遮罩）",
                )
            )
            cursor_ms += clip_dur

    return media_assets, v2_clips
