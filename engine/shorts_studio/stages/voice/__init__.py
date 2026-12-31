"""Voiceover stage: Mode B import/alignment & Mode A original-audio offset mapping (P1-08)."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

from shorts_studio.core.schemas import (
    AlignedLine,
    AlignmentInfo,
    NarrationV1,
    VoiceoverBasedOn,
    VoiceoverV1,
)
from shorts_studio.media.align import align_narration_to_audio


def import_and_align_voiceover(
    narration: NarrationV1,
    audio_paths: str | Path | Sequence[str | Path],
    project_dir: str | Path,
    gap_ms: int = 180,
    based_on_narration: str = "narration/v1",
    out_rel_path: str = "audio/narration_v1.wav",
) -> VoiceoverV1:
    """Import single/multi MP3/WAV files and align them against NarrationV1."""
    return align_narration_to_audio(
        narration=narration,
        audio_paths=audio_paths,
        project_dir=project_dir,
        gap_ms=gap_ms,
        based_on_narration=based_on_narration,
        out_rel_path=out_rel_path,
    )


def prepare_original_voice_timeline(
    narration: NarrationV1,
    based_on_narration: str = "narration/v1",
    merge_gap_ms: int = 1500,
) -> tuple[VoiceoverV1, list[dict[str, Any]]]:
    """Mode A helper: build VoiceoverV1(audio=None) with Short-relative offsets.

    Returns (VoiceoverV1, clip_spans) where each entry in clip_spans describes a
    continuous master clip range {beat_id, asset_id, in_ms, out_ms, target_start_ms,
    target_end_ms, line_ids} and every AlignedLine uses Short-relative timeline offsets:
        clip_target_start_ms + (line.start_ms - clip.src.in_ms).
    """
    clip_spans: list[dict[str, Any]] = []
    aligned_lines: list[AlignedLine] = []
    cursor_ms = 0

    for beat in narration.beats:
        beat_groups: list[list[tuple[str, str, int, int]]] = []
        for line in beat.lines:
            if line.source_span is None:
                raise ValueError(
                    f"Mode A (condense_original) line '{line.line_id}' is missing source_span"
                )
            aid = line.source_span.asset_id
            st = int(line.source_span.start_ms)
            ed = int(line.source_span.end_ms)
            if (
                beat_groups
                and beat_groups[-1][-1][1] == aid
                and 0 <= (st - beat_groups[-1][-1][3]) <= merge_gap_ms
            ):
                beat_groups[-1].append((line.line_id, aid, st, ed))
            else:
                beat_groups.append([(line.line_id, aid, st, ed)])

        for group in beat_groups:
            asset_id = group[0][1]
            clip_in_ms = min(item[2] for item in group)
            clip_out_ms = max(item[3] for item in group)
            clip_dur_ms = max(1, clip_out_ms - clip_in_ms)
            target_start_ms = cursor_ms
            target_end_ms = target_start_ms + clip_dur_ms

            clip_spans.append(
                {
                    "beat_id": beat.beat_id,
                    "role": beat.role,
                    "picture_hint": beat.picture_hint,
                    "script_items": list(beat.script_items or []),
                    "locked": beat.locked,
                    "hold_ms": int(beat.hold_ms or 0),
                    "asset_id": asset_id,
                    "in_ms": clip_in_ms,
                    "out_ms": clip_out_ms,
                    "target_start_ms": target_start_ms,
                    "target_end_ms": target_end_ms,
                    "line_ids": [item[0] for item in group],
                }
            )

            for line_id, _aid, ln_in, ln_out in group:
                rel_start = target_start_ms + (ln_in - clip_in_ms)
                rel_end = target_start_ms + (ln_out - clip_in_ms)
                aligned_lines.append(
                    AlignedLine(
                        line_id=line_id,
                        start_ms=max(0, rel_start),
                        end_ms=max(rel_start, rel_end),
                        score=1.0,
                    )
                )

            cursor_ms = target_end_ms

        if beat.hold_ms and clip_spans:
            cursor_ms += int(beat.hold_ms)
            clip_spans[-1]["hold_after_ms"] = int(beat.hold_ms)

    vo = VoiceoverV1(
        schema="voiceover.v1",
        mode="condense_original",
        based_on=VoiceoverBasedOn(narration=based_on_narration),
        audio=None,
        segments_imported=[],
        alignment=AlignmentInfo(engine="original_source_span", lines=aligned_lines),
        mismatches=[],
    )
    return vo, clip_spans
