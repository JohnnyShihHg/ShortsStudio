"""Audio segment concatenation and sherpa-onnx forced alignment (P1-08)."""

from __future__ import annotations

import gc
import shutil
import subprocess
import tempfile
from collections.abc import Sequence
from pathlib import Path

from shorts_studio.core.schemas import (
    AlignedLine,
    AlignmentInfo,
    AlignmentMismatch,
    NarrationV1,
    VoiceoverAudio,
    VoiceoverBasedOn,
    VoiceoverSegmentImport,
    VoiceoverV1,
)
from shorts_studio.media._proc import SUBPROCESS_FLAGS, probe_media, resolve_ffmpeg_exe
from shorts_studio.vendor.autosub.adapter import AlignmentConfig, get_default_threads
from shorts_studio.vendor.autosub.aligner import align_script
from shorts_studio.vendor.autosub.asr_engine import clear_recognizer_cache, run_asr


def concat_audio_segments(
    paths: Sequence[str | Path],
    out_wav: str | Path,
    gap_ms: int = 180,
) -> Path:
    """Concatenate one or more MP3/WAV files into 16kHz mono PCM WAV with gap_ms silence."""
    src_paths = [Path(p) for p in paths]
    if not src_paths:
        raise ValueError("paths must not be empty")
    for p in src_paths:
        if not p.is_file():
            raise FileNotFoundError(f"Audio segment not found: {p}")

    dst = Path(out_wav)
    dst.parent.mkdir(parents=True, exist_ok=True)
    ffmpeg = resolve_ffmpeg_exe()

    if len(src_paths) == 1:
        cmd = [
            str(ffmpeg),
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-threads",
            "2",
            "-i",
            str(src_paths[0]),
            "-vn",
            "-ac",
            "1",
            "-ar",
            "16000",
            "-c:a",
            "pcm_s16le",
            str(dst),
        ]
        subprocess.run(cmd, check=True, creationflags=SUBPROCESS_FLAGS)
        return dst

    cmd = [str(ffmpeg), "-y", "-hide_banner", "-loglevel", "error", "-threads", "2"]
    for p in src_paths:
        cmd.extend(["-i", str(p)])

    gap_s = max(0.0, float(gap_ms) / 1000.0)
    filter_parts: list[str] = []
    concat_inputs: list[str] = []
    for idx in range(len(src_paths)):
        filter_parts.append(
            f"[{idx}:a]aresample=16000,aformat=sample_fmts=s16:channel_layouts=mono[a{idx}]"
        )
        concat_inputs.append(f"[a{idx}]")
        if idx + 1 < len(src_paths) and gap_s > 0.0:
            filter_parts.append(f"aevalsrc=0:s=16000:c=mono:d={gap_s:.4f}[g{idx}]")
            concat_inputs.append(f"[g{idx}]")

    n_inputs = len(concat_inputs)
    filter_parts.append(f"{''.join(concat_inputs)}concat=n={n_inputs}:v=0:a=1[aout]")

    cmd.extend(
        [
            "-filter_complex",
            ";".join(filter_parts),
            "-map",
            "[aout]",
            "-ac",
            "1",
            "-ar",
            "16000",
            "-c:a",
            "pcm_s16le",
            str(dst),
        ]
    )
    subprocess.run(cmd, check=True, creationflags=SUBPROCESS_FLAGS)
    return dst


def align_narration_to_audio(
    narration: NarrationV1,
    audio_paths: str | Path | Sequence[str | Path],
    project_dir: str | Path,
    gap_ms: int = 180,
    based_on_narration: str = "narration/v1",
    out_rel_path: str = "audio/narration_v1.wav",
    num_threads: int = 4,
    source_kind: str = "import",
) -> VoiceoverV1:
    """Concatenate imported audio segments, align narration lines via sherpa-onnx, and unload."""
    if isinstance(audio_paths, (str, Path)):
        src_list = [Path(audio_paths)]
    else:
        src_list = [Path(p) for p in audio_paths]

    if not src_list:
        raise ValueError("audio_paths must not be empty")
    for p in src_list:
        if not p.is_file():
            raise FileNotFoundError(f"Audio file not found: {p}")

    proj = Path(project_dir)
    out_audio_abs = proj / out_rel_path
    out_audio_abs.parent.mkdir(parents=True, exist_ok=True)
    imports_dir = proj / "audio" / "segments"
    imports_dir.mkdir(parents=True, exist_ok=True)

    segments_imported: list[VoiceoverSegmentImport] = []
    for idx, src in enumerate(src_list):
        dst_seg = imports_dir / f"seg_{idx:03d}{src.suffix.lower() or '.mp3'}"
        if src.resolve() != dst_seg.resolve():
            shutil.copy2(src, dst_seg)
        seg_meta = probe_media(dst_seg)
        segments_imported.append(
            VoiceoverSegmentImport(
                path=f"audio/segments/{dst_seg.name}",
                duration_ms=max(1, int(seg_meta["duration_ms"])),
                order=idx,
            )
        )

    concat_audio_segments(src_list, out_audio_abs, gap_ms=gap_ms)
    merged_meta = probe_media(out_audio_abs)
    total_duration_ms = max(1, int(merged_meta["duration_ms"]))

    flat_lines = [(ln.line_id, ln.text) for beat in narration.beats for ln in beat.lines]
    line_texts = [t for _, t in flat_lines]

    effective_threads = get_default_threads(min(4, max(1, int(num_threads))))
    cfg = AlignmentConfig(num_threads=effective_threads, max_threads=4)

    aligned_lines: list[AlignedLine] = []
    mismatches: list[AlignmentMismatch] = []

    try:
        # Chunk audio if longer than 120s to bound peak RSS on 8 GB machines
        total_s = float(total_duration_ms) / 1000.0
        if total_s <= 120.0:
            asr_res = run_asr(out_audio_abs, config=cfg)
        else:
            from shorts_studio.vendor.autosub.adapter import ASRResult

            all_chars = []
            vad_segs = []
            raw_parts: list[str] = []
            with tempfile.TemporaryDirectory(prefix="ss_vo_align_") as tmp:
                tmp_dir = Path(tmp)
                offset_s = 0.0
                c_idx = 0
                ffmpeg = resolve_ffmpeg_exe()
                while offset_s < total_s - 0.05:
                    dur_s = min(120.0, total_s - offset_s)
                    chunk_wav = tmp_dir / f"c_{c_idx:03d}.wav"
                    subprocess.run(
                        [
                            str(ffmpeg),
                            "-y",
                            "-hide_banner",
                            "-loglevel",
                            "error",
                            "-threads",
                            "2",
                            "-ss",
                            f"{offset_s:.3f}",
                            "-t",
                            f"{dur_s:.3f}",
                            "-i",
                            str(out_audio_abs),
                            "-ac",
                            "1",
                            "-ar",
                            "16000",
                            "-c:a",
                            "pcm_s16le",
                            str(chunk_wav),
                        ],
                        check=True,
                        creationflags=SUBPROCESS_FLAGS,
                    )
                    c_res = run_asr(chunk_wav, config=cfg)
                    for ch in c_res.chars:
                        ch.start += offset_s
                        ch.end += offset_s
                        all_chars.append(ch)
                    for vs, ve in c_res.vad_segments:
                        vad_segs.append((vs + offset_s, ve + offset_s))
                    if c_res.raw_text:
                        raw_parts.append(c_res.raw_text)
                    offset_s += dur_s
                    c_idx += 1
            asr_res = ASRResult(
                chars=all_chars,
                raw_text="".join(raw_parts),
                duration=total_s,
                vad_segments=vad_segs,
            )

        items = align_script(line_texts, asr_res, config=cfg)
        del asr_res

        cursor_ms = 0
        for (line_id, txt), item in zip(flat_lines, items, strict=True):
            if item.start is not None and item.end is not None and item.status == "accurate":
                st = max(0, int(round(item.start * 1000.0)))
                ed = max(st, int(round(item.end * 1000.0)))
                score = min(1.0, max(0.0, float(item.confidence)))
                cursor_ms = max(cursor_ms, ed)
                if score < 0.45:
                    mismatches.append(
                        AlignmentMismatch(
                            line_id=line_id,
                            kind="low_confidence",
                            detail=f"句「{txt}」信心度偏低 ({score:.2f})",
                        )
                    )
            else:
                st = min(total_duration_ms, cursor_ms)
                ed = st
                score = 0.0
                mismatches.append(
                    AlignmentMismatch(
                        line_id=line_id,
                        kind="missing",
                        detail=f"音檔中未對齊到句「{txt}」",
                    )
                )
            aligned_lines.append(
                AlignedLine(line_id=line_id, start_ms=st, end_ms=ed, score=round(score, 4))
            )
    finally:
        clear_recognizer_cache()
        gc.collect()

    vo_source = "tts" if source_kind == "tts" else "import"
    return VoiceoverV1(
        schema="voiceover.v1",
        mode="rewrite_narration",
        based_on=VoiceoverBasedOn(narration=based_on_narration),
        audio=VoiceoverAudio(
            root="project",
            path=out_rel_path.replace("\\", "/"),
            duration_ms=total_duration_ms,
            source=vo_source,  # type: ignore[arg-type]
        ),
        segments_imported=segments_imported,
        alignment=AlignmentInfo(engine="sherpa-onnx/paraformer-zh", lines=aligned_lines),
        mismatches=mismatches,
    )
