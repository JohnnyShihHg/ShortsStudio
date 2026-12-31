"""Vendored AutoSub alignment & ASR modules (read-only copy from D:\\AutoSub\\core)."""

from __future__ import annotations

from . import adapter, aligner, asr_engine, txt_parser
from .adapter import AlignmentConfig, ASRResult, CharTimestamp, SubtitleItem, resolve_resource
from .aligner import align_script, fix_overlaps, transcribe_asr_to_items
from .asr_engine import (
    ASRCancelledError,
    clear_recognizer_cache,
    detect_speech_segments,
    extract_audio_wav,
    load_wav_mono_16k,
    run_asr,
    transcribe_wav,
)
from .txt_parser import parse_txt_file, parse_txt_text

__all__ = [
    "ASRResult",
    "ASRCancelledError",
    "AlignmentConfig",
    "CharTimestamp",
    "SubtitleItem",
    "adapter",
    "align_script",
    "aligner",
    "asr_engine",
    "clear_recognizer_cache",
    "detect_speech_segments",
    "extract_audio_wav",
    "fix_overlaps",
    "load_wav_mono_16k",
    "parse_txt_file",
    "parse_txt_text",
    "resolve_resource",
    "run_asr",
    "transcribe_asr_to_items",
    "transcribe_wav",
    "txt_parser",
]
