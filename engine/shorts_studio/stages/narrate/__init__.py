"""Dual-mode narration extraction, duration estimation, TTS export, and proposals (P1-07)."""

from __future__ import annotations

import copy
import re
from collections.abc import Sequence
from typing import Any, Literal

from shorts_studio.core.schemas import (
    BeatProposal,
    LineProposal,
    NarrationBeat,
    NarrationLine,
    NarrationV1,
    ScriptV1,
    SourceSpan,
    SplitSuggestion,
)

_PUNCT_ANY = set("，。！？；：、…,.!?;:")
_PUNCT_TERMINAL = set("。！？…!?.")
_PUNCT_SOFT_TRAIL = set("，、；：,;")
_CLOSING_BRACKETS = set("」』》）”’\"')]】")
_SPLIT_RE = re.compile(r"([。！？；，、：…!?.;,:]+[」』》）”’\"')\]]*)")
_ENDING_SPOILER_HINTS = ("真相終於", "平安回家", "多年後", "大結局", "一切只是誤會")
_DEFAULT_ROLES: tuple[Literal["hook", "setup", "rising", "twist", "cliffhanger"], ...] = (
    "hook",
    "setup",
    "rising",
    "twist",
    "cliffhanger",
)


def _line_display_text(line: NarrationLine) -> str:
    return (line.caption_text if line.caption_text is not None else line.text).strip()


def estimate_narration_duration(
    narration: NarrationV1 | Sequence[NarrationBeat],
    chars_per_sec: float = 4.6,
) -> int:
    """Deterministically estimate total Short duration in ms from source_span or char count."""
    beats = narration.beats if isinstance(narration, NarrationV1) else list(narration)
    cps = max(1.5, float(chars_per_sec))
    total_ms = 0
    for beat in beats:
        for line in beat.lines:
            if line.source_span is not None:
                total_ms += max(1, line.source_span.end_ms - line.source_span.start_ms)
            else:
                clean = re.sub(r"[\s，。！？、；：「」『』（）()…,.!?;:\-]+", "", line.text)
                char_count = max(1, len(clean))
                total_ms += max(800, int(round((char_count / cps) * 1000.0)) + 250)
        if beat.hold_ms:
            total_ms += int(beat.hold_ms)
    return total_ms


def export_narration_text(
    narration: NarrationV1,
    mode: Literal["subtitle_lines", "tts_paragraphs"] = "subtitle_lines",
) -> str:
    """Export narration as one-line-per-subtitle or MiniMax TTS natural-punctuation paragraphs."""
    if mode == "subtitle_lines":
        lines = [_line_display_text(ln) for b in narration.beats for ln in b.lines]
        return "\n".join(ln for ln in lines if ln)

    if mode != "tts_paragraphs":
        raise ValueError(f"Unsupported export mode: {mode!r}")

    paragraphs: list[str] = []
    for beat in narration.beats:
        pieces = [_line_display_text(ln) for ln in beat.lines if _line_display_text(ln)]
        if not pieces:
            continue
        buf = ""
        for idx, piece in enumerate(pieces):
            is_last = idx == len(pieces) - 1
            if not buf:
                buf = piece
            else:
                if buf[-1] not in _PUNCT_ANY:
                    buf += "，"
                buf += piece
            if is_last and buf and buf[-1] not in _PUNCT_TERMINAL:
                if buf[-1] in ("，", "、", "：", ",", ";", "；"):
                    buf = buf[:-1] + "。"
                else:
                    buf += "。"
        paragraphs.append(buf)
    return "\n".join(paragraphs)


def _norm_text(s: str) -> str:
    return re.sub(r"[\s，。！？、；：「」『』（）()…,.!?;:\-]+", "", s).lower()


def _match_spoken_items_to_lines(
    script: ScriptV1,
    lines_list: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Pair spoken ScriptV1 items with timestamped lines.json entries."""
    by_item_id: dict[str, dict[str, Any]] = {
        str(ln["item_id"]): ln
        for ln in lines_list
        if ln.get("item_id") and ln.get("start_ms") is not None and ln.get("end_ms") is not None
    }
    valid_lines = [
        ln
        for ln in lines_list
        if ln.get("start_ms") is not None
        and ln.get("end_ms") is not None
        and int(ln["end_ms"]) > int(ln["start_ms"])
    ]
    used_indices: set[int] = set()
    matched: list[dict[str, Any]] = []

    for act in script.acts:
        for scene in act.scenes:
            for item in scene.items:
                if item.type not in ("dialogue", "os"):
                    continue
                clean = re.sub(r"^[（(]?OS[）)]?[：:]\s*", "", item.text.strip())
                if item.speaker:
                    clean = re.sub(
                        rf"^{re.escape(item.speaker)}(?:\s*[（(][^）)]*[）)])?\s*[：:]\s*",
                        "",
                        clean,
                    )
                if not clean:
                    continue

                hit = by_item_id.get(item.item_id)
                if hit is None:
                    norm_item = _norm_text(clean)
                    best_idx: int | None = None
                    best_score = 0.0
                    for idx, ln in enumerate(valid_lines):
                        if idx in used_indices:
                            continue
                        norm_ln = _norm_text(str(ln.get("text") or ""))
                        if not norm_ln or not norm_item:
                            continue
                        if norm_item == norm_ln or norm_item in norm_ln or norm_ln in norm_item:
                            score = min(len(norm_item), len(norm_ln)) / float(
                                max(len(norm_item), len(norm_ln))
                            )
                            if score > best_score:
                                best_score = score
                                best_idx = idx
                    if best_idx is not None and best_score >= 0.35:
                        used_indices.add(best_idx)
                        hit = valid_lines[best_idx]

                if hit is not None:
                    start_ms = int(hit["start_ms"])
                    end_ms = int(hit["end_ms"])
                    if end_ms > start_ms:
                        matched.append(
                            {
                                "item_id": item.item_id,
                                "text": clean,
                                "start_ms": start_ms,
                                "end_ms": end_ms,
                                "scene_place": scene.place,
                            }
                        )

    if not matched and valid_lines:
        for ln in valid_lines:
            matched.append(
                {
                    "item_id": ln.get("item_id"),
                    "text": str(ln.get("text") or "").strip(),
                    "start_ms": int(ln["start_ms"]),
                    "end_ms": int(ln["end_ms"]),
                    "scene_place": None,
                }
            )
    return matched


def _hard_wrap_segment(seg: str, max_chars: int = 14) -> list[str]:
    if len(seg) <= max_chars:
        return [seg]
    n_parts = max(2, (len(seg) + max_chars - 1) // max_chars)
    base, rem = divmod(len(seg), n_parts)
    out: list[str] = []
    pos = 0
    for idx in range(n_parts):
        step = base + (1 if idx < rem else 0)
        chunk = seg[pos : pos + step].strip()
        if chunk:
            out.append(chunk)
        pos += step
    return out


def _split_text_into_short_cues(
    text: str,
    max_chars: int = 14,
    min_chars: int = 4,
) -> list[str]:
    """Split a long spoken sentence/paragraph into short single-line subtitle cues."""
    clean = re.sub(r"\s+", " ", text).strip()
    if not clean:
        return []
    if len(clean) <= max_chars:
        return [clean]

    parts = _SPLIT_RE.split(clean)
    clauses: list[str] = []
    idx = 0
    while idx < len(parts):
        body = parts[idx].strip()
        punct = parts[idx + 1].strip() if idx + 1 < len(parts) else ""
        combined = f"{body}{punct}".strip()
        if combined:
            if clauses and all(ch in _PUNCT_ANY or ch in _CLOSING_BRACKETS for ch in combined):
                clauses[-1] = f"{clauses[-1]}{combined}"
            else:
                clauses.append(combined)
        idx += 2

    # Strip soft trailing commas/colons inside non-final clauses for cleaner single-line captions
    normalized: list[str] = []
    for c_idx, clause in enumerate(clauses):
        s = clause.strip()
        if c_idx + 1 < len(clauses) and len(s) > 1 and s[-1] in _PUNCT_SOFT_TRAIL:
            s = s[:-1].strip()
        if s:
            normalized.append(s)

    # Merge tiny adjacent clauses when total remains <= max_chars
    merged: list[str] = []
    for clause in normalized:
        if merged and (len(merged[-1]) < min_chars or len(clause) < min_chars):
            if len(merged[-1]) + len(clause) <= max_chars:
                merged[-1] = f"{merged[-1]}{clause}"
                continue
        merged.append(clause)

    cues: list[str] = []
    for clause in merged:
        cues.extend(_hard_wrap_segment(clause, max_chars=max_chars))
    return cues or [clean[:max_chars]]


def _expand_entries_to_short_cues(
    entries: list[dict[str, Any]],
    max_chars: int = 14,
    min_cue_ms: int = 300,
) -> list[dict[str, Any]]:
    """Expand matched entries into short subtitle cues with proportional source_span."""
    expanded: list[dict[str, Any]] = []
    for entry in entries:
        st = int(entry["start_ms"])
        ed = int(entry["end_ms"])
        dur = max(1, ed - st)
        cues = _split_text_into_short_cues(str(entry["text"]), max_chars=max_chars)
        if not cues:
            continue

        max_cues = max(1, dur // min_cue_ms) if dur >= min_cue_ms else 1
        while len(cues) > max_cues and len(cues) > 1:
            # Merge the shortest adjacent pair to preserve minimum readable cue duration
            best_i = min(range(len(cues) - 1), key=lambda i: len(cues[i]) + len(cues[i + 1]))
            cues[best_i : best_i + 2] = [cues[best_i] + cues[best_i + 1]]

        weights = [max(1, len(c)) for c in cues]
        total_w = sum(weights)
        acc_w = 0
        prev_ms = st
        for c_idx, (cue_text, w) in enumerate(zip(cues, weights, strict=True)):
            acc_w += w
            if c_idx == len(cues) - 1:
                cue_end = ed
            else:
                remaining_cues = len(cues) - 1 - c_idx
                raw_end = st + int(round((dur * acc_w) / float(total_w)))
                cue_end = max(prev_ms + 1, min(ed - remaining_cues, raw_end))
            expanded.append(
                {
                    "item_id": entry.get("item_id"),
                    "text": cue_text,
                    "start_ms": prev_ms,
                    "end_ms": cue_end,
                    "scene_place": entry.get("scene_place"),
                }
            )
            prev_ms = cue_end
    return expanded


def _strip_ending_spoiler(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if len(entries) <= 3:
        return entries
    # Exclude tail ending resolution (~12% or at least the final line)
    cut_tail = max(1, int(round(len(entries) * 0.12)))
    trimmed = entries[: len(entries) - cut_tail]
    while len(trimmed) > 3 and any(h in trimmed[-1]["text"] for h in _ENDING_SPOILER_HINTS):
        trimmed.pop()
    return trimmed


def _pack_beats_from_entries(
    entries: list[dict[str, Any]],
    asset_id: str,
    start_line_idx: int = 1,
    start_beat_idx: int = 1,
) -> list[NarrationBeat]:
    n = len(entries)
    if n == 0:
        return []
    n_beats = min(5, max(2 if n >= 2 else 1, (n + 2) // 3))
    roles: list[Literal["hook", "setup", "rising", "twist", "cliffhanger"]]
    if n_beats == 1:
        roles = ["hook"]
    elif n_beats == 2:
        roles = ["hook", "cliffhanger"]
    elif n_beats == 3:
        roles = ["hook", "rising", "cliffhanger"]
    elif n_beats == 4:
        roles = ["hook", "setup", "twist", "cliffhanger"]
    else:
        roles = list(_DEFAULT_ROLES)

    beats: list[NarrationBeat] = []
    line_num = start_line_idx
    for b_idx in range(n_beats):
        lo = (b_idx * n) // n_beats
        hi = ((b_idx + 1) * n) // n_beats
        chunk = entries[lo:hi]
        if not chunk:
            continue
        nar_lines: list[NarrationLine] = []
        script_ids: list[str] = []
        for entry in chunk:
            nar_lines.append(
                NarrationLine(
                    line_id=f"n{line_num:02d}",
                    text=entry["text"],
                    source_span=SourceSpan(
                        asset_id=asset_id,
                        start_ms=int(entry["start_ms"]),
                        end_ms=int(entry["end_ms"]),
                    ),
                )
            )
            if entry.get("item_id"):
                script_ids.append(str(entry["item_id"]))
            line_num += 1
        beats.append(
            NarrationBeat(
                beat_id=f"b{start_beat_idx + len(beats)}",
                role=roles[b_idx],
                lines=nar_lines,
                picture_hint=chunk[0].get("scene_place"),
                script_items=script_ids or None,
                locked=False,
            )
        )
    return beats


def extract_condense_narration(
    script: ScriptV1,
    lines_data: dict[str, Any] | list[dict[str, Any]],
    asset_id: str = "m1",
    target_ms: int = 55000,
    max_ms: int = 180000,
    based_on: dict[str, Any] | None = None,
) -> NarrationV1:
    """Mode A deterministic extractor: build condense_original NarrationV1 from script + lines."""
    raw_lines = lines_data["lines"] if isinstance(lines_data, dict) else list(lines_data)
    matched = _match_spoken_items_to_lines(script, raw_lines)
    if not matched:
        raise ValueError("無法從劇本與台詞時間碼配對出任何可用原片台詞")

    dramatic_pool = _strip_ending_spoiler(matched)
    total_pool_ms = sum(int(e["end_ms"]) - int(e["start_ms"]) for e in dramatic_pool)

    effective_max = max(45000, int(max_ms))
    goal_ms = min(effective_max, max(45000, int(target_ms)))

    selected: list[dict[str, Any]] = []
    overflow: list[dict[str, Any]] = []
    acc_ms = 0

    for idx, entry in enumerate(dramatic_pool):
        dur_ms = int(entry["end_ms"]) - int(entry["start_ms"])
        # Always include hook (first item), then pack until goal_ms (never exceeding effective_max)
        if not selected or (acc_ms + dur_ms <= goal_ms and acc_ms + dur_ms <= effective_max):
            selected.append(entry)
            acc_ms += dur_ms
        elif total_pool_ms > effective_max:
            overflow.extend(dramatic_pool[idx:])
            break
        elif acc_ms < 45000 and acc_ms + dur_ms <= effective_max:
            selected.append(entry)
            acc_ms += dur_ms
        else:
            # Skip non-essential middle filler if pool fits target window; keep dramatic cadence
            continue

    cue_entries = _expand_entries_to_short_cues(selected, max_chars=14, min_cue_ms=300)
    beats = _pack_beats_from_entries(cue_entries, asset_id=asset_id)
    est_ms = sum(
        (ln.source_span.end_ms - ln.source_span.start_ms)
        for b in beats
        for ln in b.lines
        if ln.source_span is not None
    )

    split_suggestion: SplitSuggestion | None = None
    if total_pool_ms > effective_max:
        ep2_ms = sum(int(e["end_ms"]) - int(e["start_ms"]) for e in overflow)
        if ep2_ms <= 0:
            ep2_ms = max(1, total_pool_ms - est_ms)
        split_suggestion = SplitSuggestion(
            recommended=True,
            reason=(
                f"原片精華總長約 {total_pool_ms // 1000} 秒，"
                "超過 180 秒上限，建議拆分為 EP1 與 EP2。"
            ),
            ep1_end_beat_id=beats[-1].beat_id if beats else None,
            estimated_ep1_ms=est_ms,
            estimated_ep2_ms=ep2_ms,
        )

    return NarrationV1(
        schema="narration.v1",
        mode="condense_original",
        episode_part=1,
        based_on=based_on or {"script": "script/v1"},
        target_ms=int(target_ms),
        max_ms=effective_max,
        voice="narrator",
        beats=beats,
        estimated_ms=est_ms,
        split_suggestion=split_suggestion,
        ai_reason="已從原片劇本與台詞時間碼濃縮精華段落，保留開場懸念並避開結局劇透，可直接沿用原片聲音粗剪預覽。",
    )


def update_caption_text_on_narration(
    narration: NarrationV1,
    line_id: str,
    caption_text: str | None,
) -> NarrationV1:
    """Update display-only caption_text for a line without mutating spoken text."""
    updated = copy.deepcopy(narration)
    for beat in updated.beats:
        for line in beat.lines:
            if line.line_id == line_id:
                line.caption_text = caption_text
                return updated
    raise KeyError(f"找不到口白句子 {line_id}")


def apply_narration_proposal(
    narration: NarrationV1,
    target_id: str,
    proposal_text: str | None = None,
    proposal_lines: list[NarrationLine] | None = None,
    reason: str | None = None,
) -> NarrationV1:
    """Attach a red-pen proposal onto a line_id or beat_id without overwriting official text."""
    updated = copy.deepcopy(narration)
    for beat in updated.beats:
        if beat.beat_id == target_id:
            if beat.locked:
                raise PermissionError(f"段落 {target_id} 已鎖定，無法寫入紅筆提案")
            if not proposal_lines:
                raise ValueError("Beat-level proposal requires non-empty proposal_lines")
            beat.proposal = BeatProposal(lines=proposal_lines, reason=reason)
            return updated
        for line in beat.lines:
            if line.line_id == target_id:
                if beat.locked:
                    raise PermissionError(f"段落 {beat.beat_id} 已鎖定，無法修改 {target_id}")
                if not proposal_text:
                    raise ValueError("Line-level proposal requires proposal_text")
                line.proposal = LineProposal(text=proposal_text, reason=reason)
                return updated
    raise KeyError(f"找不到目標口白 {target_id}")


def resolve_narration_proposal(
    narration: NarrationV1,
    target_id: str,
    accept: bool,
) -> NarrationV1:
    """Accept or reject a red-pen proposal on a line_id or beat_id."""
    updated = copy.deepcopy(narration)
    for beat in updated.beats:
        if beat.beat_id == target_id and beat.proposal is not None:
            if accept:
                beat.lines = list(beat.proposal.lines)
            beat.proposal = None
            updated.estimated_ms = estimate_narration_duration(updated)
            return updated
        for line in beat.lines:
            if line.line_id == target_id and line.proposal is not None:
                if accept:
                    line.text = line.proposal.text
                line.proposal = None
                updated.estimated_ms = estimate_narration_duration(updated)
                return updated
    raise KeyError(f"找不到可處理的紅筆提案 {target_id}")
