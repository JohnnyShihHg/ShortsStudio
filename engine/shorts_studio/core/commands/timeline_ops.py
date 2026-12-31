"""Timeline command operations executed inside CommandBus."""

from __future__ import annotations

import copy
import uuid
from typing import Any

from shorts_studio.core.schemas import parse_schema

TIMELINE_OPS = frozenset(
    {
        "insert",
        "remove",
        "move",
        "trim",
        "slip",
        "split_clip",
        "replace_src",
        "set_layout",
        "set_crop",
        "set_fx",
        "set_music",
        "set_pacing",
        "pick_candidate",
        "propose_clip",
        "accept_proposal",
        "reject_proposal",
        "set_lock",
        "link",
        "unlink",
        "set_selection",
    }
)


class TimelineCommandError(Exception):
    """Base error for timeline command execution."""


class TimelineLockedError(TimelineCommandError):
    def __init__(self, target_id: str, message: str | None = None) -> None:
        self.target_id = target_id
        super().__init__(message or f"片段 {target_id} 已鎖定，AI 不可直接修改")


class TimelineNotFoundError(TimelineCommandError):
    pass


class TimelinePreconditionError(TimelineCommandError):
    pass


def compute_timeline_total_ms(tl: dict[str, Any]) -> int:
    total = 0
    for clip in tl.get("tracks", {}).get("V1", []):
        src = clip["src"]
        speed = float(clip.get("speed", 1.0))
        total += int(round((src["out_ms"] - src["in_ms"]) / speed))
    for clip in tl.get("tracks", {}).get("V2", []):
        at_ms = int(clip.get("at_ms") or 0)
        src = clip["src"]
        speed = float(clip.get("speed", 1.0))
        end_ms = at_ms + int(round((src["out_ms"] - src["in_ms"]) / speed))
        if end_ms > total:
            total = end_ms
    return total


def _find_video_clip(tl: dict[str, Any], clip_id: str) -> tuple[str, int, dict[str, Any]]:
    tracks = tl["tracks"]
    for track_name in ("V1", "V2"):
        for idx, clip in enumerate(tracks[track_name]):
            if clip["clip_id"] == clip_id:
                return track_name, idx, clip
    raise TimelineNotFoundError(f"找不到視訊片段：{clip_id}")


def _find_audio_clip(tl: dict[str, Any], clip_id: str) -> tuple[str, int, dict[str, Any]]:
    tracks = tl["tracks"]
    for track_name in ("A1", "A2", "A3"):
        for idx, clip in enumerate(tracks[track_name]):
            if clip["clip_id"] == clip_id:
                return track_name, idx, clip
    raise TimelineNotFoundError(f"找不到音訊片段：{clip_id}")


def _check_unlocked(clip: dict[str, Any], actor: str) -> None:
    if actor == "ai" and bool(clip.get("locked", False)):
        raise TimelineLockedError(clip["clip_id"])


def _slice_shots_to_range(
    shots: list[dict[str, Any]],
    new_in: int,
    new_out: int,
) -> list[dict[str, Any]]:
    if new_out <= new_in:
        raise ValueError(f"out_ms ({new_out}) 必須大於 in_ms ({new_in})")
    if not shots:
        return [
            {
                "shot_id": f"sh_{uuid.uuid4().hex[:6]}",
                "in_ms": new_in,
                "out_ms": new_out,
                "layout": "fill",
                "cx": 0.5,
                "cy": 0.5,
                "zoom": 1.0,
            }
        ]

    overlapping: list[dict[str, Any]] = []
    for shot in shots:
        s_in = int(shot["in_ms"])
        s_out = int(shot["out_ms"])
        if s_out <= new_in or s_in >= new_out:
            continue
        cloned = copy.deepcopy(shot)
        cloned["in_ms"] = max(s_in, new_in)
        cloned["out_ms"] = min(s_out, new_out)
        if cloned["out_ms"] > cloned["in_ms"]:
            overlapping.append(cloned)

    if not overlapping:
        template = copy.deepcopy(shots[0])
        template["in_ms"] = new_in
        template["out_ms"] = new_out
        return [template]

    overlapping[0]["in_ms"] = new_in
    overlapping[-1]["out_ms"] = new_out
    for i in range(1, len(overlapping)):
        overlapping[i]["in_ms"] = overlapping[i - 1]["out_ms"]
    return [s for s in overlapping if s["out_ms"] > s["in_ms"]]


def _shift_shots(shots: list[dict[str, Any]], delta_ms: int) -> list[dict[str, Any]]:
    shifted: list[dict[str, Any]] = []
    for shot in shots:
        cloned = copy.deepcopy(shot)
        cloned["in_ms"] = int(shot["in_ms"]) + delta_ms
        cloned["out_ms"] = int(shot["out_ms"]) + delta_ms
        shifted.append(cloned)
    return shifted


def _split_shots_at(
    shots: list[dict[str, Any]], split_ms: int
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    left: list[dict[str, Any]] = []
    right: list[dict[str, Any]] = []
    for shot in shots:
        s_in = int(shot["in_ms"])
        s_out = int(shot["out_ms"])
        if s_out <= split_ms:
            left.append(copy.deepcopy(shot))
        elif s_in >= split_ms:
            right.append(copy.deepcopy(shot))
        else:
            l_shot = copy.deepcopy(shot)
            l_shot["out_ms"] = split_ms
            r_shot = copy.deepcopy(shot)
            r_shot["in_ms"] = split_ms
            left.append(l_shot)
            right.append(r_shot)
    return left, right


def _beat_role_for_clip(narration: dict[str, Any] | None, beat_id: str | None) -> str | None:
    if not narration or not beat_id:
        return None
    for beat in narration.get("beats", []):
        if beat.get("beat_id") == beat_id:
            return beat.get("role")
    return None


def apply_timeline_op(
    tl: dict[str, Any],
    op: str,
    payload: dict[str, Any],
    *,
    actor: str,
    narration: dict[str, Any] | None = None,
) -> tuple[str | None, str, dict[str, Any] | None, bool]:
    """Mutate a working timeline dict in-place.

    Returns `(target_id, summary, tags_snapshot, bumps_version)`.
    """
    tracks = tl["tracks"]

    if op == "set_selection":
        ui = tl.setdefault("ui", {"selected": [], "playhead_ms": 0})
        if "selected" in payload:
            ui["selected"] = list(payload["selected"])
        if "playhead_ms" in payload:
            ui["playhead_ms"] = max(0, int(payload["playhead_ms"]))
        return None, "更新選取與播放頭位置", None, False

    if op == "insert":
        track_name = str(payload.get("track", "V1"))
        clip = copy.deepcopy(payload["clip"])
        clip_id = clip["clip_id"]
        if track_name in ("V1", "V2"):
            index = payload.get("index")
            if index is None:
                tracks[track_name].append(clip)
            else:
                tracks[track_name].insert(int(index), clip)
        elif track_name in ("A1", "A2", "A3"):
            tracks[track_name].append(clip)
        else:
            raise ValueError(f"不支援的軌道：{track_name}")
        parse_schema(tl, "timeline", version=1)
        return clip_id, f"在 {track_name} 插入片段 {clip_id}", None, True

    if op == "remove":
        clip_id = str(payload["clip_id"])
        try:
            track_name, idx, clip = _find_video_clip(tl, clip_id)
            _check_unlocked(clip, actor)
            tracks[track_name].pop(idx)
        except TimelineNotFoundError:
            track_name, idx, clip = _find_audio_clip(tl, clip_id)
            tracks[track_name].pop(idx)
        parse_schema(tl, "timeline", version=1)
        return clip_id, f"移除 {track_name} 片段 {clip_id}", None, True

    if op == "move":
        clip_id = str(payload["clip_id"])
        try:
            track_name, idx, clip = _find_video_clip(tl, clip_id)
            _check_unlocked(clip, actor)
            if track_name == "V1" and "to_index" in payload:
                moved = tracks["V1"].pop(idx)
                to_idx = max(0, min(len(tracks["V1"]), int(payload["to_index"])))
                tracks["V1"].insert(to_idx, moved)
            elif "at_ms" in payload:
                clip["at_ms"] = max(0, int(payload["at_ms"]))
        except TimelineNotFoundError:
            _, _, clip = _find_audio_clip(tl, clip_id)
            if "at_ms" in payload:
                clip["at_ms"] = max(0, int(payload["at_ms"]))
        parse_schema(tl, "timeline", version=1)
        return clip_id, f"移動片段 {clip_id}", None, True

    if op == "trim":
        clip_id = str(payload["clip_id"])
        _, _, clip = _find_video_clip(tl, clip_id)
        _check_unlocked(clip, actor)
        src = clip["src"]
        new_in = int(payload["in_ms"]) if payload.get("in_ms") is not None else int(src["in_ms"])
        new_out = (
            int(payload["out_ms"]) if payload.get("out_ms") is not None else int(src["out_ms"])
        )
        if new_in < 0 or new_out <= new_in:
            raise ValueError(f"無效的修剪區間：[{new_in}, {new_out}]")
        src["in_ms"] = new_in
        src["out_ms"] = new_out
        if clip["crop"]["mode"] == "shots":
            clip["crop"]["shots"] = _slice_shots_to_range(
                clip["crop"].get("shots") or [], new_in, new_out
            )
        parse_schema(tl, "timeline", version=1)
        return clip_id, f"{clip_id}: 修剪片段至 {new_in}–{new_out} ms", None, True

    if op == "slip":
        clip_id = str(payload["clip_id"])
        _, _, clip = _find_video_clip(tl, clip_id)
        _check_unlocked(clip, actor)
        src = clip["src"]
        old_in = int(src["in_ms"])
        old_out = int(src["out_ms"])
        dur = old_out - old_in
        if "delta_ms" in payload and payload["delta_ms"] is not None:
            delta_ms = int(payload["delta_ms"])
            new_in = old_in + delta_ms
        elif "in_ms" in payload and payload["in_ms"] is not None:
            new_in = int(payload["in_ms"])
            delta_ms = new_in - old_in
        else:
            raise ValueError("slip 需要提供 delta_ms 或 in_ms")
        new_out = new_in + dur
        if new_in < 0:
            raise ValueError(f"滑動後起始時間不可小於 0：{new_in}")
        src["in_ms"] = new_in
        src["out_ms"] = new_out
        if clip["crop"]["mode"] == "shots":
            if payload.get("shots"):
                clip["crop"]["shots"] = _slice_shots_to_range(
                    list(payload["shots"]), new_in, new_out
                )
            else:
                shifted = _shift_shots(clip["crop"].get("shots") or [], delta_ms)
                clip["crop"]["shots"] = _slice_shots_to_range(shifted, new_in, new_out)
        parse_schema(tl, "timeline", version=1)
        return clip_id, f"{clip_id}: 滑動來源區間至 {new_in}–{new_out} ms", None, True

    if op == "split_clip":
        clip_id = str(payload["clip_id"])
        track_name, idx, clip = _find_video_clip(tl, clip_id)
        _check_unlocked(clip, actor)
        src = clip["src"]
        old_in = int(src["in_ms"])
        old_out = int(src["out_ms"])
        if payload.get("split_ms") is not None:
            split_ms = int(payload["split_ms"])
        elif payload.get("offset_ms") is not None:
            split_ms = old_in + int(payload["offset_ms"])
        else:
            split_ms = (old_in + old_out) // 2
        if not (old_in < split_ms < old_out):
            raise ValueError(f"分割點 {split_ms} 必須落在 ({old_in}, {old_out}) 之間")

        right_clip = copy.deepcopy(clip)
        existing_ids = {c["clip_id"] for t in ("V1", "V2") for c in tracks[t]}
        base_new_id = f"{clip_id}_b"
        while base_new_id in existing_ids:
            base_new_id = f"{clip_id}_{uuid.uuid4().hex[:4]}"
        right_clip["clip_id"] = base_new_id

        clip["src"]["out_ms"] = split_ms
        right_clip["src"]["in_ms"] = split_ms
        if track_name == "V2" and right_clip.get("at_ms") is not None:
            speed = float(clip.get("speed", 1.0))
            right_clip["at_ms"] = int(clip["at_ms"]) + int(round((split_ms - old_in) / speed))

        if clip["crop"]["mode"] == "shots":
            l_shots, r_shots = _split_shots_at(clip["crop"].get("shots") or [], split_ms)
            clip["crop"]["shots"] = l_shots
            right_clip["crop"]["shots"] = r_shots
        elif clip["crop"]["mode"] == "keyframes":
            rel_split = split_ms - old_in
            keys = clip["crop"].get("keys") or []
            l_keys = [copy.deepcopy(k) for k in keys if int(k["t"]) <= rel_split]
            r_keys = []
            for k in keys:
                kt = int(k["t"])
                if kt >= rel_split:
                    nk = copy.deepcopy(k)
                    nk["t"] = kt - rel_split
                    r_keys.append(nk)
            if not l_keys:
                l_keys = [{"t": 0, "cx": 0.5, "cy": 0.5, "zoom": 1.0}]
            if not r_keys:
                r_keys = [{"t": 0, "cx": 0.5, "cy": 0.5, "zoom": 1.0}]
            clip["crop"]["keys"] = l_keys
            right_clip["crop"]["keys"] = r_keys

        tracks[track_name].insert(idx + 1, right_clip)
        parse_schema(tl, "timeline", version=1)
        return clip_id, f"{clip_id}: 於 {split_ms} ms 分割為兩段", None, True

    if op == "replace_src":
        clip_id = str(payload["clip_id"])
        _, _, clip = _find_video_clip(tl, clip_id)
        _check_unlocked(clip, actor)
        new_src = copy.deepcopy(payload["src"])
        clip["src"] = new_src
        if payload.get("layout"):
            clip["layout"] = payload["layout"]
        if "fit_zoom" in payload:
            clip["fit_zoom"] = payload["fit_zoom"]
        if payload.get("crop"):
            clip["crop"] = copy.deepcopy(payload["crop"])
        elif clip["crop"]["mode"] == "shots":
            clip["crop"]["shots"] = _slice_shots_to_range(
                clip["crop"].get("shots") or [],
                int(new_src["in_ms"]),
                int(new_src["out_ms"]),
            )
        if "reason" in payload:
            clip["reason"] = payload["reason"]
        clip["by"] = actor  # type: ignore[assignment]
        parse_schema(tl, "timeline", version=1)
        return clip_id, f"{clip_id}: 替換素材來源", None, True

    if op == "set_layout":
        clip_id = str(payload["clip_id"])
        _, _, clip = _find_video_clip(tl, clip_id)
        _check_unlocked(clip, actor)
        layout = str(payload["layout"])
        shot_id = payload.get("shot_id")
        if shot_id and clip["crop"]["mode"] == "shots":
            matched = False
            for shot in clip["crop"].get("shots") or []:
                if shot["shot_id"] == shot_id:
                    shot["layout"] = layout
                    if "fit_zoom" in payload:
                        shot["fit_zoom"] = payload["fit_zoom"]
                    matched = True
            if not matched:
                raise TimelineNotFoundError(f"找不到子鏡頭：{shot_id}")
        else:
            clip["layout"] = layout
            if "fit_zoom" in payload:
                clip["fit_zoom"] = payload["fit_zoom"]
        parse_schema(tl, "timeline", version=1)
        return clip_id, f"{clip_id}: 版面改為 {layout}", None, True

    if op == "set_crop":
        clip_id = str(payload["clip_id"])
        _, _, clip = _find_video_clip(tl, clip_id)
        _check_unlocked(clip, actor)
        shot_id = payload.get("shot_id")
        if shot_id and clip["crop"]["mode"] == "shots":
            matched = False
            for shot in clip["crop"].get("shots") or []:
                if shot["shot_id"] == shot_id:
                    for key in ("cx", "cy", "zoom", "fit_zoom", "layout"):
                        if key in payload and payload[key] is not None:
                            shot[key] = payload[key]
                    matched = True
            if not matched:
                raise TimelineNotFoundError(f"找不到子鏡頭：{shot_id}")
        elif "crop" in payload and isinstance(payload["crop"], dict):
            clip["crop"] = copy.deepcopy(payload["crop"])
        else:
            clip["crop"] = {
                "mode": "manual",
                "cx": float(payload.get("cx", 0.5)),
                "cy": float(payload.get("cy", 0.5)),
                "zoom": float(payload.get("zoom", 1.0)),
            }
        parse_schema(tl, "timeline", version=1)
        return clip_id, f"{clip_id}: 更新畫面裁切參數", None, True

    if op == "set_fx":
        clip_id = str(payload["clip_id"])
        _, _, clip = _find_video_clip(tl, clip_id)
        _check_unlocked(clip, actor)
        fx = dict(clip.get("fx") or {})
        if "sub_blur" in payload and payload["sub_blur"] is not None:
            fx["sub_blur"] = payload["sub_blur"]
        if "blur_box" in payload:
            fx["blur_box"] = copy.deepcopy(payload["blur_box"])
        clip["fx"] = fx
        parse_schema(tl, "timeline", version=1)
        return clip_id, f"{clip_id}: 更新字幕遮罩設定", None, True

    if op == "set_music":
        a2 = tracks["A2"]
        if payload.get("clear"):
            tracks["A2"] = []
        elif a2 and "src" not in payload:
            bgm = a2[0]
            for key in ("gain_db", "duck_under", "fade_in_ms", "fade_out_ms", "at_ms"):
                if key in payload and payload[key] is not None:
                    bgm[key] = payload[key]
        else:
            src = payload.get("src")
            if src is None:
                raise TimelinePreconditionError("set_music 需要既有配樂或提供 src")
            bgm_clip = {
                "clip_id": str(payload.get("clip_id", "m01")),
                "src": copy.deepcopy(src),
                "at_ms": int(payload.get("at_ms", 0)),
                "gain_db": payload.get("gain_db", -12.0),
                "duck_under": payload.get("duck_under", "A1"),
                "fade_in_ms": int(payload.get("fade_in_ms", 0)),
                "fade_out_ms": int(payload.get("fade_out_ms", 1500)),
            }
            tracks["A2"] = [bgm_clip]
        parse_schema(tl, "timeline", version=1)
        return "A2", "更新背景配樂設定", None, True

    if op == "set_pacing":
        pacing = str(payload.get("pacing", "standard"))
        if "clips" in payload and isinstance(payload["clips"], list):
            locked_by_id = {c["clip_id"]: c for c in tracks["V1"] if bool(c.get("locked", False))}
            new_v1: list[dict[str, Any]] = []
            for item in payload["clips"]:
                cid = item["clip_id"]
                if cid in locked_by_id:
                    new_v1.append(locked_by_id[cid])
                else:
                    new_v1.append(copy.deepcopy(item))
            tracks["V1"] = new_v1
        parse_schema(tl, "timeline", version=1)
        return "V1", f"切換節奏模式為 {pacing}", None, True

    if op == "pick_candidate":
        clip_id = str(payload["clip_id"])
        _, _, clip = _find_video_clip(tl, clip_id)
        _check_unlocked(clip, actor)
        candidates = clip.get("candidates") or []
        if not candidates:
            raise TimelinePreconditionError(f"片段 {clip_id} 目前沒有候選畫面")
        idx = int(payload.get("candidate_index", 0))
        if idx < 0 or idx >= len(candidates):
            raise TimelineNotFoundError(f"候選索引超出範圍：{idx}")
        chosen = candidates[idx]
        rejected = [
            dict(c.get("tags") or {})
            for i, c in enumerate(candidates)
            if i != idx and c.get("tags")
        ]
        tags_snapshot = {
            "role": _beat_role_for_clip(narration, clip.get("beat_id")),
            "chosen": dict(chosen.get("tags") or {}),
            "rejected": rejected,
        }
        new_src = {
            "asset_id": chosen["asset_id"],
            "in_ms": int(chosen["in_ms"]),
            "out_ms": int(chosen["out_ms"]),
        }
        clip["src"] = new_src
        if clip["crop"]["mode"] == "shots":
            clip["crop"]["shots"] = _slice_shots_to_range(
                clip["crop"].get("shots") or [],
                new_src["in_ms"],
                new_src["out_ms"],
            )
        clip["by"] = actor
        parse_schema(tl, "timeline", version=1)
        return clip_id, f"{clip_id}: 選用第 {idx + 1} 個候選畫面", tags_snapshot, True

    if op == "propose_clip":
        clip_id = str(payload["clip_id"])
        _, _, clip = _find_video_clip(tl, clip_id)
        _check_unlocked(clip, actor)
        clip["proposal"] = {
            "src": copy.deepcopy(payload["src"]),
            "layout": payload.get("layout"),
            "reason": payload.get("reason", ""),
        }
        parse_schema(tl, "timeline", version=1)
        return clip_id, f"{clip_id}: 已寫入副導紅筆換鏡建議", None, True

    if op == "accept_proposal":
        clip_id = str(payload["clip_id"])
        _, _, clip = _find_video_clip(tl, clip_id)
        _check_unlocked(clip, actor)
        prop = clip.get("proposal")
        if not prop:
            raise TimelinePreconditionError(f"片段 {clip_id} 目前沒有待處理提案")
        new_src = copy.deepcopy(prop["src"])
        clip["src"] = new_src
        if prop.get("layout"):
            clip["layout"] = prop["layout"]
        if clip["crop"]["mode"] == "shots":
            clip["crop"]["shots"] = _slice_shots_to_range(
                clip["crop"].get("shots") or [],
                int(new_src["in_ms"]),
                int(new_src["out_ms"]),
            )
        clip["proposal"] = None
        parse_schema(tl, "timeline", version=1)
        return clip_id, f"{clip_id}: 已採用紅筆換鏡建議", None, True

    if op == "reject_proposal":
        clip_id = str(payload["clip_id"])
        _, _, clip = _find_video_clip(tl, clip_id)
        _check_unlocked(clip, actor)
        clip["proposal"] = None
        parse_schema(tl, "timeline", version=1)
        return clip_id, f"{clip_id}: 已拒絕紅筆換鏡建議", None, True

    if op == "set_lock":
        clip_id = str(payload["clip_id"])
        locked = bool(payload["locked"])
        _, _, clip = _find_video_clip(tl, clip_id)
        if actor == "ai" and bool(clip.get("locked", False)) and not locked:
            raise TimelineLockedError(clip_id, f"片段 {clip_id} 已鎖定，AI 不可解除鎖定")
        clip["locked"] = locked
        parse_schema(tl, "timeline", version=1)
        state_lbl = "鎖定" if locked else "解除鎖定"
        return clip_id, f"{clip_id}: 已{state_lbl}", None, True

    if op == "link":
        clip_ids = [str(c) for c in payload["clip_ids"]]
        link_id = str(payload.get("link_id") or f"lnk_{uuid.uuid4().hex[:6]}")
        links = tl.setdefault("links", [])
        if links is None:
            links = []
            tl["links"] = links
        links.append({"link_id": link_id, "clip_ids": clip_ids})
        parse_schema(tl, "timeline", version=1)
        return link_id, f"連結片段 {clip_ids}", None, True

    if op == "unlink":
        link_id = str(payload["link_id"])
        links = tl.get("links") or []
        tl["links"] = [lnk for lnk in links if lnk.get("link_id") != link_id]
        parse_schema(tl, "timeline", version=1)
        return link_id, f"解除連結 {link_id}", None, True

    raise ValueError(f"未知的時間軸操作：{op}")
