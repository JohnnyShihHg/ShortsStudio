"""Dual-path longform dialogue/OS timeline extraction (P1-06)."""

from __future__ import annotations

import gc
import json
import re
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any

from shorts_studio.core.schemas import ScriptV1
from shorts_studio.media._proc import SUBPROCESS_FLAGS, probe_media, resolve_ffmpeg_exe
from shorts_studio.media.ocr import detect_burned_sub_box, detect_subtitle_strip_transitions
from shorts_studio.vendor.autosub.adapter import (
    AlignmentConfig,
    get_default_threads,
)
from shorts_studio.vendor.autosub.aligner import align_script
from shorts_studio.vendor.autosub.asr_engine import clear_recognizer_cache, run_asr
from shorts_studio.vendor.autosub.txt_parser import decode_txt_bytes

_SRT_TIME_RE = re.compile(
    r"(\d{1,2}):(\d{2}):(\d{2})[,.](\d{3})\s*-->\s*(\d{1,2}):(\d{2}):(\d{2})[,.](\d{3})"
)
_ASS_TIME_RE = re.compile(r"(\d+):(\d{2}):(\d{2})\.(\d{2,3})")
_ASS_TAG_RE = re.compile(r"\{[^}]*\}")


def _parse_hms_ms(h: str, m: str, s: str, ms_str: str) -> int:
    ms = int(ms_str) * 10 if len(ms_str) == 2 else int(ms_str)
    return (int(h) * 3600 + int(m) * 60 + int(s)) * 1000 + ms


def parse_subtitle_file(sub_path: str | Path) -> list[dict[str, Any]]:
    """Parse .srt or .ass subtitle files into normalized line dicts."""
    path = Path(sub_path)
    if not path.is_file():
        raise FileNotFoundError(f"Subtitle file not found: {path}")

    raw = path.read_bytes()
    text, _ = decode_txt_bytes(raw)
    text = text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")

    if path.suffix.lower() == ".ass":
        return _parse_ass_text(text)
    return _parse_srt_text(text)


def _parse_srt_text(text: str) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for block in re.split(r"\n\s*\n", text.strip()):
        lines = [ln.strip() for ln in block.split("\n") if ln.strip()]
        if not lines:
            continue
        ts_idx = -1
        ts_match = None
        for idx, ln in enumerate(lines):
            m = _SRT_TIME_RE.search(ln)
            if m:
                ts_idx = idx
                ts_match = m
                break
        if ts_match is None:
            continue
        start_ms = _parse_hms_ms(*ts_match.groups()[:4])
        end_ms = _parse_hms_ms(*ts_match.groups()[4:])
        cue_text = " ".join(lines[ts_idx + 1 :]).strip()
        if not cue_text:
            continue
        items.append(
            {
                "line_id": f"L{len(items) + 1:04d}",
                "start_ms": start_ms,
                "end_ms": max(start_ms, end_ms),
                "text": cue_text,
                "status": "accurate",
                "confidence": 1.0,
            }
        )
    return items


def _parse_ass_text(text: str) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for raw_ln in text.splitlines():
        ln = raw_ln.strip()
        if not ln.startswith("Dialogue:"):
            continue
        parts = ln.split(",", 9)
        if len(parts) < 10:
            continue
        m_start = _ASS_TIME_RE.search(parts[1].strip())
        m_end = _ASS_TIME_RE.search(parts[2].strip())
        if not m_start or not m_end:
            continue
        start_ms = _parse_hms_ms(*m_start.groups())
        end_ms = _parse_hms_ms(*m_end.groups())
        cue_text = _ASS_TAG_RE.sub("", parts[9]).replace("\\N", " ").replace("\\n", " ").strip()
        if not cue_text:
            continue
        items.append(
            {
                "line_id": f"L{len(items) + 1:04d}",
                "start_ms": start_ms,
                "end_ms": max(start_ms, end_ms),
                "text": cue_text,
                "status": "accurate",
                "confidence": 1.0,
            }
        )
    return items


def find_sibling_subtitle(master_path: str | Path) -> Path | None:
    """Locate an existing .srt or .ass subtitle alongside the master video."""
    master = Path(master_path)
    if not master.parent.is_dir():
        return None
    stem_clean = re.sub(r"[-_]?logo$", "", master.stem, flags=re.IGNORECASE)
    for ext in (".srt", ".ass"):
        for cand in (
            master.with_suffix(ext),
            master.parent / f"{master.stem}_sub{ext}",
            master.parent / f"{stem_clean}{ext}",
            master.parent / f"{stem_clean}_sub{ext}",
        ):
            if cand.is_file():
                return cand
    srts = sorted(master.parent.glob("*.srt")) + sorted(master.parent.glob("*.ass"))
    return srts[0] if srts else None


def filter_spoken_script_lines(script: ScriptV1) -> list[dict[str, Any]]:
    """Extract only spoken items (dialogue + os) from ScriptV1, excluding visual/sfx/text."""
    spoken: list[dict[str, Any]] = []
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
                if clean:
                    spoken.append(
                        {
                            "item_id": item.item_id,
                            "type": item.type,
                            "speaker": item.speaker,
                            "text": clean,
                        }
                    )
    return spoken


def _extract_audio_chunk_wav(
    media_path: Path,
    out_wav: Path,
    start_s: float,
    duration_s: float,
) -> Path:
    cmd = [
        str(resolve_ffmpeg_exe()),
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-threads",
        "2",
        "-ss",
        f"{start_s:.3f}",
        "-t",
        f"{duration_s:.3f}",
        "-i",
        str(media_path),
        "-vn",
        "-ac",
        "1",
        "-ar",
        "16000",
        "-c:a",
        "pcm_s16le",
        str(out_wav),
    ]
    subprocess.run(cmd, check=True, creationflags=SUBPROCESS_FLAGS)
    return out_wav


def extract_longform_lines(
    master_path: str | Path,
    project_dir: str | Path,
    srt_path: str | Path | None = None,
    script: ScriptV1 | None = None,
    chunk_max_s: int = 120,
    num_threads: int = 4,
) -> dict[str, Any]:
    """Extract longform spoken lines via Path A (SRT/ASS) or Path B (ASR + script align)."""
    t0 = time.perf_counter()
    master = Path(master_path)
    proj = Path(project_dir)
    index_dir = proj / "index"
    index_dir.mkdir(parents=True, exist_ok=True)

    resolved_sub = Path(srt_path) if srt_path else find_sibling_subtitle(master)
    box_info = detect_burned_sub_box(master, num_samples=10)

    if resolved_sub is not None and resolved_sub.is_file():
        lines = parse_subtitle_file(resolved_sub)
        payload: dict[str, Any] = {
            "source": "srt",
            "subtitle_file": resolved_sub.name,
            "burned_sub_box": box_info["burned_sub_box"],
            "threads_used": 0,
            "elapsed_s": round(time.perf_counter() - t0, 3),
            "lines": lines,
        }
        (index_dir / "lines.json").write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        return payload

    # Path B: No SRT fallback
    effective_threads = get_default_threads(min(4, max(1, int(num_threads))))
    cfg = AlignmentConfig(num_threads=effective_threads, max_threads=4)

    transitions = detect_subtitle_strip_transitions(master, sample_fps=2.0)
    spoken = filter_spoken_script_lines(script) if script is not None else []
    spoken_texts = [entry["text"] for entry in spoken]

    meta = probe_media(master)
    total_s = max(0.1, float(meta["duration_ms"]) / 1000.0)
    chunk_len_s = float(max(10, min(120, int(chunk_max_s))))

    all_chars = []
    from shorts_studio.vendor.autosub.adapter import ASRResult

    try:
        with tempfile.TemporaryDirectory(prefix="ss_lines_") as tmp:
            tmp_dir = Path(tmp)
            if total_s <= chunk_len_s:
                asr_res = run_asr(master, config=cfg)
                all_chars = list(asr_res.chars)
                vad_segs = list(asr_res.vad_segments)
                raw_text = asr_res.raw_text
            else:
                vad_segs = []
                raw_parts: list[str] = []
                offset_s = 0.0
                chunk_idx = 0
                while offset_s < total_s - 0.05:
                    dur_s = min(chunk_len_s, total_s - offset_s)
                    chunk_wav = _extract_audio_chunk_wav(
                        master, tmp_dir / f"chunk_{chunk_idx:03d}.wav", offset_s, dur_s
                    )
                    chunk_res = run_asr(chunk_wav, config=cfg)
                    for ch in chunk_res.chars:
                        ch.start += offset_s
                        ch.end += offset_s
                        all_chars.append(ch)
                    for vs, ve in chunk_res.vad_segments:
                        vad_segs.append((vs + offset_s, ve + offset_s))
                    if chunk_res.raw_text:
                        raw_parts.append(chunk_res.raw_text)
                    offset_s += dur_s
                    chunk_idx += 1
                raw_text = "".join(raw_parts)

        merged_asr = ASRResult(
            chars=all_chars,
            raw_text=raw_text,
            duration=total_s,
            vad_segments=vad_segs,
        )

        lines_out: list[dict[str, Any]] = []
        if spoken_texts:
            aligned_items = align_script(spoken_texts, merged_asr, config=cfg)
            for idx, item in enumerate(aligned_items):
                sp = spoken[idx]
                lines_out.append(
                    {
                        "line_id": f"L{idx + 1:04d}",
                        "item_id": sp["item_id"],
                        "speaker": sp["speaker"],
                        "type": sp["type"],
                        "start_ms": (
                            int(round(item.start * 1000.0)) if item.start is not None else None
                        ),
                        "end_ms": int(round(item.end * 1000.0)) if item.end is not None else None,
                        "text": sp["text"],
                        "status": item.status,
                        "confidence": round(float(item.confidence), 4),
                    }
                )
        else:
            from shorts_studio.vendor.autosub.aligner import transcribe_asr_to_items

            trans_items = transcribe_asr_to_items(merged_asr)
            for idx, item in enumerate(trans_items):
                lines_out.append(
                    {
                        "line_id": f"L{idx + 1:04d}",
                        "item_id": None,
                        "speaker": None,
                        "type": "os",
                        "start_ms": (
                            int(round(item.start * 1000.0)) if item.start is not None else None
                        ),
                        "end_ms": int(round(item.end * 1000.0)) if item.end is not None else None,
                        "text": item.text,
                        "status": item.status,
                        "confidence": round(float(item.confidence), 4),
                    }
                )
    finally:
        clear_recognizer_cache()
        gc.collect()

    payload = {
        "source": "asr",
        "burned_sub_box": box_info["burned_sub_box"],
        "transitions": transitions,
        "threads_used": effective_threads,
        "elapsed_s": round(time.perf_counter() - t0, 3),
        "lines": lines_out,
    }
    (index_dir / "lines.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return payload
