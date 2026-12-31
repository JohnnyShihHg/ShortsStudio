# Vendored read-only from D:\AutoSub\core\aligner.py
"""Two-layer forced alignment (global SequenceMatcher + bounded pypinyin homophone recovery)."""

from __future__ import annotations

import copy
import difflib
import math
import re
import statistics
from collections.abc import Sequence
from typing import Any

from .adapter import AlignmentConfig, ASRResult, CharTimestamp, SubtitleItem
from .txt_parser import (
    ParsedScript,
    build_parsed_script_from_lines,
    normalize_for_alignment,
    to_subtitle_items,
)

# Common non-narration script markers (headers, sound cues, stage directions)
_NON_NARRATION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"^\[.*\]$"),
    re.compile(r"^【.*】$"),
    re.compile(r"^（.*）$"),
    re.compile(r"^\(.*\)$"),
    re.compile(r"^(?:EP\d+|S\d+E\d+|第\s*\d+\s*[集幕場场章回])(?:[-_:：\s].*)?$", re.IGNORECASE),
    re.compile(
        r"^(?:場記|场记|標題|标题|片頭|片头|片尾|轉場|转场|音效|音樂|音乐|BGM|SFX|OST)(?:[-_:：\s].*)?$",
        re.IGNORECASE,
    ),
    re.compile(r"^(?:口白|旁白)(?:[-_:：\s]*\d*)?$"),
)

_CJK_CHAR_RE = re.compile(r"[\u4e00-\u9fff]")
_NORM_CHUNK_RE = re.compile(r"[A-Za-z0-9.,%]+年?")


def _is_non_narration_pattern(text: str) -> bool:
    stripped = text.strip()
    if not stripped:
        return True
    return any(pat.match(stripped) for pat in _NON_NARRATION_PATTERNS)


_is_non_narration_line = _is_non_narration_pattern


def _to_1to1_pinyin(chars: Sequence[str]) -> list[str]:
    """Convert a sequence of single characters into a strictly 1-to-1 toneless pinyin list.

    ASCII characters remain untouched; '二'/'两' map to a shared token so numeral variants
    ('2000' -> '二千' vs ASR '两千') align seamlessly without false homophone drift.
    """
    from pypinyin import Style, lazy_pinyin  # Lazy import (< 3.0s app startup invariant)

    out: list[str] = []
    for ch in chars:
        if ch in ("二", "两", "兩"):
            out.append("__num_2__")
        elif _CJK_CHAR_RE.match(ch):
            py = lazy_pinyin(ch, style=Style.NORMAL)
            out.append(py[0] if py else ch)
        else:
            out.append(ch.lower())
    return out


def _compute_cue_hit_stats(
    s_to_a: list[int | None],
    c_start: int,
    c_end: int,
) -> tuple[int, float, int]:
    """Return (matched_count, match_ratio, max_contiguous_hit) for S[c_s:c_e]."""
    cue_len = max(0, c_end - c_start)
    if cue_len == 0:
        return 0, 0.0, 0

    matched_count = 0
    max_run = 0
    curr_run = 0
    prev_a: int | None = None

    for s_idx in range(c_start, c_end):
        a_idx = s_to_a[s_idx]
        if a_idx is None:
            curr_run = 0
            prev_a = None
            continue
        matched_count += 1
        if prev_a is not None and 0 < (a_idx - prev_a) <= 3:
            curr_run += 1
        else:
            curr_run = 1
        prev_a = a_idx
        if curr_run > max_run:
            max_run = curr_run

    return matched_count, float(matched_count) / float(cue_len), max_run


def _should_mark_unaligned(
    cue_text: str,
    cue_len: int,
    matched_count: int,
    match_ratio: float,
    max_contiguous_hit: int,
    config: AlignmentConfig,
) -> bool:
    if cue_len == 0 or matched_count == 0:
        return True
    if match_ratio < config.min_match_ratio and max_contiguous_hit < config.min_contiguous_hits:
        return True
    if _is_non_narration_pattern(cue_text) and (
        match_ratio < 0.75 or max_contiguous_hit < config.min_contiguous_hits
    ):
        return True
    return False


def _compute_median_char_duration(
    s_to_a: list[int | None],
    asr_result: ASRResult,
    a_norm_to_orig_range: Sequence[tuple[int, int]] | None = None,
) -> float:
    """Estimate typical character duration from consecutive matched ASR tokens."""
    durations: list[float] = []
    asr_chars = asr_result.chars
    for i in range(len(s_to_a) - 1):
        a0 = s_to_a[i]
        a1 = s_to_a[i + 1]
        if a0 is not None and a1 is not None and a1 == a0 + 1:
            idx0 = a_norm_to_orig_range[a0][0] if a_norm_to_orig_range is not None else a0
            idx1 = a_norm_to_orig_range[a1][0] if a_norm_to_orig_range is not None else a1
            dt = asr_chars[idx1].start - asr_chars[idx0].start
            if 0.04 <= dt <= 0.45:
                durations.append(dt)
    if not durations:
        return 0.18
    med = float(statistics.median(durations))
    return max(0.08, min(0.25, med))


def _normalize_asr_chars(
    asr_chars: Sequence[CharTimestamp],
    vad_segments: Sequence[tuple[float, float]],
) -> tuple[list[str], list[tuple[int, int]]]:
    """Merge contiguous ASR tokens into utterance runs before normalizing for alignment.

    Returns (norm_chars, norm_to_orig_range) where each norm_chars[j] maps to
    (first_orig_idx, last_orig_idx) in asr_chars.
    """
    if not asr_chars:
        return [], []

    runs: list[list[tuple[int, str]]] = []
    cur_run: list[tuple[int, str]] = []
    prev_vad = -1
    for orig_idx, tok in enumerate(asr_chars):
        piece = (tok.display_char or tok.char).strip()
        if not piece:
            continue
        tok_vad = _find_vad_index((tok.start + tok.end) * 0.5, vad_segments) if vad_segments else -1
        if cur_run:
            prev_orig_idx = cur_run[-1][0]
            gap = tok.start - asr_chars[prev_orig_idx].end
            vad_changed = bool(
                vad_segments and prev_vad != -1 and tok_vad != -1 and tok_vad != prev_vad
            )
            if (not tok.continuing and gap > 0.45) or vad_changed:
                runs.append(cur_run)
                cur_run = []
        cur_run.append((orig_idx, piece))
        if tok_vad != -1:
            prev_vad = tok_vad
    if cur_run:
        runs.append(cur_run)

    norm_chars: list[str] = []
    norm_to_orig_range: list[tuple[int, int]] = []

    def _emit_normalized_span(raw_sub: str, span_orig: list[int]) -> None:
        if not raw_sub or not span_orig:
            return
        norm_sub = normalize_for_alignment(raw_sub)
        if not norm_sub:
            return
        l_in = len(span_orig)
        l_out = len(norm_sub)
        if l_out == 1:
            norm_chars.append(norm_sub)
            norm_to_orig_range.append((span_orig[0], span_orig[-1]))
            return
        for k, ch in enumerate(norm_sub):
            lo = (k * l_in) // l_out
            hi = max(lo, ((k + 1) * l_in - 1) // l_out)
            norm_chars.append(ch)
            norm_to_orig_range.append((span_orig[lo], span_orig[hi]))

    for run in runs:
        raw_chars_list: list[str] = []
        raw_orig_indices: list[int] = []
        for orig_idx, piece in run:
            for ch in piece:
                raw_chars_list.append(ch)
                raw_orig_indices.append(orig_idx)
        run_str = "".join(raw_chars_list)
        pos = 0
        for m in _NORM_CHUNK_RE.finditer(run_str):
            m_start, m_end = m.span()
            while pos < m_start:
                _emit_normalized_span(run_str[pos], [raw_orig_indices[pos]])
                pos += 1
            _emit_normalized_span(run_str[m_start:m_end], raw_orig_indices[m_start:m_end])
            pos = m_end
        while pos < len(run_str):
            _emit_normalized_span(run_str[pos], [raw_orig_indices[pos]])
            pos += 1

    return norm_chars, norm_to_orig_range


def _cue_match_span(
    s_to_a: Sequence[int | None],
    c_s: int,
    c_e: int,
) -> tuple[int, int] | None:
    matched_a = [a_val for p in range(c_s, c_e) if (a_val := s_to_a[p]) is not None]
    if not matched_a:
        return None
    return min(matched_a), max(matched_a)


def _prune_cue_outliers(
    s_to_a: list[int | None],
    c_s: int,
    c_e: int,
    asr_chars: Sequence[CharTimestamp],
    a_norm_to_orig_range: Sequence[tuple[int, int]],
) -> None:
    """Discard distant isolated hit clusters (e.g., stray single-char match 20s earlier)."""
    matched: list[tuple[int, int]] = [
        (pos, s_to_a[pos])  # type: ignore[misc]
        for pos in range(c_s, c_e)
        if s_to_a[pos] is not None
    ]
    if len(matched) <= 1:
        return

    cue_len = max(1, c_e - c_s)
    clusters: list[list[tuple[int, int]]] = [[matched[0]]]
    for s_pos, a_idx in matched[1:]:
        prev_s, prev_a = clusters[-1][-1]
        prev_orig_e = a_norm_to_orig_range[prev_a][1]
        curr_orig_s = a_norm_to_orig_range[a_idx][0]
        idx_gap = a_idx - prev_a
        time_gap = asr_chars[curr_orig_s].start - asr_chars[prev_orig_e].end
        max_local_idx_gap = max(5, (s_pos - prev_s) * 3 + 2)
        if idx_gap <= max_local_idx_gap and time_gap <= 2.5:
            clusters[-1].append((s_pos, a_idx))
        else:
            clusters.append([(s_pos, a_idx)])

    if len(clusters) <= 1:
        return

    def _cluster_key(cl: list[tuple[int, int]]) -> tuple[int, float, int]:
        first_orig = a_norm_to_orig_range[cl[0][1]][0]
        last_orig = a_norm_to_orig_range[cl[-1][1]][1]
        span_t = max(0.01, asr_chars[last_orig].end - asr_chars[first_orig].start)
        return (len(cl), -span_t, cl[0][0])

    primary = max(clusters, key=_cluster_key)
    p_first_a = primary[0][1]
    p_last_a = primary[-1][1]
    p_start_t = asr_chars[a_norm_to_orig_range[p_first_a][0]].start
    p_end_t = asr_chars[a_norm_to_orig_range[p_last_a][1]].end

    max_keep_idx_gap = max(6, cue_len * 2)
    for cl in clusters:
        if cl is primary:
            continue
        cl_first_a = cl[0][1]
        cl_last_a = cl[-1][1]
        cl_start_t = asr_chars[a_norm_to_orig_range[cl_first_a][0]].start
        cl_end_t = asr_chars[a_norm_to_orig_range[cl_last_a][1]].end
        if cl_last_a < p_first_a:
            idx_gap = p_first_a - cl_last_a
            t_gap = p_start_t - cl_end_t
        else:
            idx_gap = cl_first_a - p_last_a
            t_gap = cl_start_t - p_end_t
        if idx_gap > max_keep_idx_gap or t_gap > 3.0:
            for s_pos, _ in cl:
                s_to_a[s_pos] = None


def _coerce_script(
    cues: ParsedScript | Sequence[SubtitleItem] | Sequence[str],
) -> tuple[ParsedScript, list[int | None], list[dict[str, Any]]]:
    if isinstance(cues, ParsedScript):
        return (
            cues,
            [c.original_line_idx for c in cues.cues],
            [{} for _ in cues.cues],
        )

    items_list = list(cues)
    if not items_list:
        return build_parsed_script_from_lines([]), [], []

    if any(isinstance(x, SubtitleItem) for x in items_list):
        texts: list[str] = []
        non_blank_meta: list[tuple[int | None, dict[str, Any]]] = []
        for x in items_list:
            if isinstance(x, SubtitleItem):
                texts.append(x.text)
                if x.text.strip():
                    eff = copy.deepcopy(x.effects) if isinstance(x.effects, dict) else {}
                    non_blank_meta.append((x.original_line_idx, eff))
            else:
                s = str(x)
                texts.append(s)
                if s.strip():
                    non_blank_meta.append((None, {}))
        parsed = build_parsed_script_from_lines(texts)
        orig_indices: list[int | None] = []
        item_effects: list[dict[str, Any]] = []
        for idx, parsed_cue in enumerate(parsed.cues):
            if idx < len(non_blank_meta):
                orig_idx, eff = non_blank_meta[idx]
                orig_indices.append(
                    orig_idx if orig_idx is not None else parsed_cue.original_line_idx
                )
                item_effects.append(eff)
            else:
                orig_indices.append(parsed_cue.original_line_idx)
                item_effects.append({})
        return parsed, orig_indices, item_effects

    str_lines: list[str] = [str(x) for x in items_list]
    parsed = build_parsed_script_from_lines(str_lines)
    return (
        parsed,
        [c.original_line_idx for c in parsed.cues],
        [{} for _ in parsed.cues],
    )


def fix_overlaps(
    items: list[SubtitleItem],
    min_duration: float = 0.10,
) -> list[SubtitleItem]:
    """Resolve overlapping timestamps and enforce minimum cue duration across enabled items."""
    active = [it for it in items if it.enabled and it.start is not None and it.end is not None]
    if not active:
        return items

    for it in active:
        assert it.start is not None and it.end is not None
        if it.end - it.start < min_duration - 1e-6:
            it.end = round(it.start + min_duration, 4)

    for idx in range(1, len(active)):
        prev = active[idx - 1]
        curr = active[idx]
        assert prev.start is not None and prev.end is not None
        assert curr.start is not None and curr.end is not None

        if prev.end > curr.start:
            midpoint = (prev.end + curr.start) * 0.5
            low = prev.start + min_duration
            high = curr.end - min_duration
            if low <= high:
                midpoint = round(max(low, min(high, midpoint)), 4)
                prev.end = midpoint
                curr.start = midpoint
            else:
                prev_min_end = round(prev.start + min_duration, 4)
                if prev.end < prev_min_end:
                    prev.end = prev_min_end
                curr.start = prev.end

        if curr.end - curr.start < min_duration - 1e-6:
            curr.end = round(curr.start + min_duration, 4)

    # Final forward sweep: guarantee curr.start >= prev.end and duration >= min_duration
    for idx in range(len(active)):
        curr = active[idx]
        assert curr.start is not None and curr.end is not None
        if curr.start < 0.0:
            curr.start = 0.0
        if idx > 0:
            prev = active[idx - 1]
            assert prev.end is not None
            if curr.start < prev.end:
                curr.start = prev.end
        if curr.end - curr.start < min_duration - 1e-6:
            curr.end = round(curr.start + min_duration, 4)

    return items


def apply_short_gap_fill(
    items: list[SubtitleItem],
    threshold: float = 0.35,
) -> list[SubtitleItem]:
    """Extend previous enabled cue's end to next enabled cue's start when 0 < gap < threshold."""
    if threshold <= 0.0:
        return items

    active = [it for it in items if it.enabled and it.start is not None and it.end is not None]
    for idx in range(1, len(active)):
        prev = active[idx - 1]
        curr = active[idx]
        assert prev.end is not None and curr.start is not None
        gap = curr.start - prev.end
        if 0.0 < gap < threshold:
            prev.end = round(curr.start, 4)
    return items


def apply_global_offset(
    items: list[SubtitleItem],
    delta_s: float,
    max_duration: float | None = None,
) -> list[SubtitleItem]:
    """Shift all valid (start, end) timestamps by delta_s, clamped to [0.0, max_duration],
    while maintaining non-overlap and safe minimum duration across enabled items.
    """
    if delta_s == 0.0:
        return items

    has_max = max_duration is not None and max_duration > 0.0
    active = [it for it in items if it.enabled and it.start is not None and it.end is not None]
    count = len(active)
    min_dur = 0.10
    if has_max and count > 0 and max_duration < count * min_dur:  # type: ignore[operator]
        min_dur = max(1e-4, math.floor((float(max_duration) / float(count)) * 10000.0) / 10000.0)  # type: ignore[arg-type]

    for it in items:
        if it.start is None or it.end is None:
            continue
        item_min = min_dur if it.enabled else 0.05
        new_start = it.start + delta_s
        new_end = it.end + delta_s
        if new_end - new_start < item_min:
            new_end = new_start + item_min
        if new_start < 0.0:
            new_start = 0.0
            new_end = max(new_start + item_min, new_end)
        if has_max and new_end > max_duration:  # type: ignore[operator]
            new_end = float(max_duration)  # type: ignore[arg-type]
            new_start = min(new_start, max(0.0, new_end - item_min))
        it.start = round(new_start, 4)
        it.end = round(new_end, 4)

    if not active:
        return items

    # Forward sweep: push overlapping items forward (e.g. after clamping at 0.0)
    for idx in range(count):
        cur = active[idx]
        assert cur.start is not None and cur.end is not None
        cur_s = max(0.0, float(cur.start))
        cur_e = float(cur.end)
        if idx > 0:
            prev_e = float(active[idx - 1].end)  # type: ignore[arg-type]
            if cur_s < prev_e:
                cur_s = prev_e
        if cur_e - cur_s < min_dur - 1e-6:
            cur_e = round(cur_s + min_dur, 4)
        cur.start = round(cur_s, 4)
        cur.end = round(cur_e, 4)

    # Backward sweep if any item exceeded max_duration:
    # push earlier items back within [0.0, max_duration]
    if has_max and active[-1].end is not None and active[-1].end > float(max_duration):  # type: ignore[arg-type]
        max_d = round(float(max_duration), 4)  # type: ignore[arg-type]
        for idx in range(count - 1, -1, -1):
            cur = active[idx]
            assert cur.start is not None and cur.end is not None
            limit_e = max_d if idx == count - 1 else float(active[idx + 1].start)  # type: ignore[arg-type]
            cur_s = float(cur.start)
            cur_e = float(cur.end)
            if cur_e > limit_e:
                cur_e = limit_e
                if cur_e - cur_s < min_dur - 1e-6:
                    cur_s = max(0.0, round(cur_e - min_dur, 4))
            if cur_e - cur_s < min_dur - 1e-6:
                cur_s = max(0.0, round(cur_e - min_dur, 4))
            cur.start = round(cur_s, 4)
            cur.end = round(cur_e, 4)

        # Final safety forward clamp in case cur_s hit 0.0
        for idx in range(count):
            cur = active[idx]
            assert cur.start is not None and cur.end is not None
            if cur.start < 0.0:
                cur.start = 0.0
            if idx > 0:
                prev_e = float(active[idx - 1].end)  # type: ignore[arg-type]
                if cur.start < prev_e:
                    cur.start = prev_e
            if cur.end - cur.start < min_dur - 1e-6:
                cur.end = min(max_d, round(cur.start + min_dur, 4))
            cur.start = round(cur.start, 4)
            cur.end = round(cur.end, 4)

    return items


def align_script(
    cues: ParsedScript | Sequence[SubtitleItem] | Sequence[str],
    asr_result: ASRResult,
    config: AlignmentConfig | None = None,
) -> list[SubtitleItem]:
    """Align parsed TXT cues against ASRResult using Layer-1 global + Layer-2 pinyin recovery."""
    cfg = config or AlignmentConfig()
    parsed, orig_line_indices, item_effects = _coerce_script(cues)
    items = to_subtitle_items(parsed)
    for idx, it in enumerate(items):
        if idx < len(orig_line_indices):
            it.original_line_idx = orig_line_indices[idx]
        if idx < len(item_effects) and item_effects[idx]:
            it.effects = item_effects[idx]

    if not parsed.cues:
        return items

    S = parsed.norm_chars
    A, a_norm_to_orig_range = _normalize_asr_chars(asr_result.chars, asr_result.vad_segments)
    M = len(S)
    N = len(A)

    if M == 0 or N == 0:
        for it in items:
            it.status = "unaligned"
            it.enabled = False
            it.start = None
            it.end = None
            it.confidence = 0.0
            if isinstance(it.effects, dict):
                it.effects.pop("char_timings", None)
        return items

    # ------------------------------------------------------------------
    # Layer 1: Global exact character alignment
    # ------------------------------------------------------------------
    sm_l1 = difflib.SequenceMatcher(None, S, A, autojunk=False)
    s_to_a: list[int | None] = [None] * M
    l1_block_size: list[int] = [0] * M
    for i_s, i_a, size in sm_l1.get_matching_blocks():
        if size <= 0:
            continue
        for off in range(size):
            s_to_a[i_s + off] = i_a + off
            l1_block_size[i_s + off] = size

    # Determine provisionally aligned cues after Layer 1 so unaligned / non-narration cues
    # never act as reliable anchors or steal ASR tokens in Layer 2.
    num_cues = len(parsed.cues)
    l1_cue_aligned = [False] * num_cues
    l1_cue_non_narration_blocked = [False] * num_cues

    def _refresh_l1_cue_flags(c_lo: int = 0, c_hi: int | None = None) -> None:
        end_k = num_cues if c_hi is None else c_hi
        for ck in range(c_lo, end_k):
            cs, ce = parsed.cue_char_ranges[ck]
            matched_cnt, ratio, max_hit = _compute_cue_hit_stats(s_to_a, cs, ce)
            unaligned = _should_mark_unaligned(
                parsed.cues[ck].text,
                ce - cs,
                matched_cnt,
                ratio,
                max_hit,
                cfg,
            )
            l1_cue_aligned[ck] = not unaligned
            l1_cue_non_narration_blocked[ck] = (
                _is_non_narration_pattern(parsed.cues[ck].text) and unaligned
            )

    _refresh_l1_cue_flags()

    # Repair skewed Layer-1 greedy anchors (e.g., repeated cue whose first occurrence was
    # omitted in ASR stealing a later occurrence and starving intervening cues).
    s_pinyin_cache: list[str] | None = None
    a_pinyin_cache: list[str] | None = None
    skipped_skewed_cues: set[int] = set()

    def _get_pinyins() -> tuple[list[str], list[str]]:
        nonlocal s_pinyin_cache, a_pinyin_cache
        if s_pinyin_cache is None or a_pinyin_cache is None:
            s_pinyin_cache = _to_1to1_pinyin(S)
            a_pinyin_cache = _to_1to1_pinyin(A)
        return s_pinyin_cache, a_pinyin_cache

    def _score_window_with_l2(
        base_s_to_a: Sequence[int | None],
        eligible_indices: Sequence[int],
        w_a_lo: int,
        w_a_hi: int,
        s_py: Sequence[str],
        a_py: Sequence[str],
    ) -> int:
        if not eligible_indices or w_a_lo >= w_a_hi:
            return 0
        # Count already-matched + bounded L2 matches
        temp = {idx: base_s_to_a[idx] for idx in eligible_indices}
        anchors = [(idx, temp[idx]) for idx in eligible_indices if temp[idx] is not None]
        bounds: list[tuple[int, int]] = (
            [(-1, w_a_lo - 1)]
            + [(pos, a_val) for pos, a_val in anchors if a_val is not None]
            + [(M, w_a_hi)]
        )
        for bi in range(len(bounds) - 1):
            sp, ap = bounds[bi]
            sn, an = bounds[bi + 1]
            sub_s = [idx for idx in eligible_indices if sp < idx < sn and temp[idx] is None]
            al, ah = ap + 1, an
            if not sub_s or al >= ah:
                continue
            sm = difflib.SequenceMatcher(
                None, [s_py[idx] for idx in sub_s], a_py[al:ah], autojunk=False
            )
            for is_, ia_, sz_ in sm.get_matching_blocks():
                if sz_ <= 0:
                    continue
                for off in range(sz_):
                    temp[sub_s[is_ + off]] = al + ia_ + off
        return sum(1 for v in temp.values() if v is not None)

    for _ in range(min(num_cues, 8)):
        aligned_l1_cues = [k for k in range(num_cues) if l1_cue_aligned[k]]
        swapped = False
        for pos_idx, k in enumerate(aligned_l1_cues):
            c_s, c_e = parsed.cue_char_ranges[k]
            span_k = _cue_match_span(s_to_a, c_s, c_e)
            if span_k is None:
                continue
            a_min, a_max = span_k

            prev_k = aligned_l1_cues[pos_idx - 1] if pos_idx > 0 else None
            next_k = aligned_l1_cues[pos_idx + 1] if pos_idx + 1 < len(aligned_l1_cues) else None
            w_s_lo = parsed.cue_char_ranges[prev_k][1] if prev_k is not None else 0
            if prev_k is not None:
                prev_span = _cue_match_span(s_to_a, *parsed.cue_char_ranges[prev_k])
                w_a_lo = (prev_span[1] + 1) if prev_span is not None else 0
            else:
                w_a_lo = 0

            w_s_hi = parsed.cue_char_ranges[next_k][0] if next_k is not None else M
            if next_k is not None:
                next_span = _cue_match_span(s_to_a, *parsed.cue_char_ranges[next_k])
                w_a_hi = next_span[0] if next_span is not None else N
            else:
                w_a_hi = N

            s_before = sum(
                1
                for p in range(w_s_lo, c_s)
                if not _is_non_narration_pattern(parsed.cues[parsed.char_to_cue_idx[p]].text)
            )
            s_after = sum(
                1
                for p in range(c_e, w_s_hi)
                if not _is_non_narration_pattern(parsed.cues[parsed.char_to_cue_idx[p]].text)
            )
            a_before = a_min - w_a_lo
            a_after = w_a_hi - (a_max + 1)

            forward_skew = (
                s_after >= 3 and a_after < 0.4 * s_after and a_before >= max(4, s_before + 3)
            )
            backward_skew = (
                s_before >= 3 and a_before < 0.4 * s_before and a_after >= max(4, s_after + 3)
            )
            if not (forward_skew or backward_skew):
                continue

            s_py, a_py = _get_pinyins()
            cur_eligible = [
                p
                for p in range(w_s_lo, w_s_hi)
                if not _is_non_narration_pattern(parsed.cues[parsed.char_to_cue_idx[p]].text)
                and parsed.char_to_cue_idx[p] not in skipped_skewed_cues
            ]
            cur_score = _score_window_with_l2(s_to_a, cur_eligible, w_a_lo, w_a_hi, s_py, a_py)

            alt_eligible = [p for p in cur_eligible if parsed.char_to_cue_idx[p] != k]
            if not alt_eligible:
                continue
            alt_s_to_a: list[int | None] = [None] * M
            alt_block_size: list[int] = [0] * M
            sm_alt_l1 = difflib.SequenceMatcher(
                None, [S[p] for p in alt_eligible], A[w_a_lo:w_a_hi], autojunk=False
            )
            for i_s, i_a, size in sm_alt_l1.get_matching_blocks():
                if size <= 0:
                    continue
                for off in range(size):
                    orig_p = alt_eligible[i_s + off]
                    alt_s_to_a[orig_p] = w_a_lo + i_a + off
                    alt_block_size[orig_p] = size
            alt_score = _score_window_with_l2(alt_s_to_a, alt_eligible, w_a_lo, w_a_hi, s_py, a_py)

            if alt_score >= cur_score + max(3, int(0.3 * (c_e - c_s))):
                for p in range(w_s_lo, w_s_hi):
                    s_to_a[p] = alt_s_to_a[p]
                    l1_block_size[p] = alt_block_size[p]
                skipped_skewed_cues.add(k)
                c_lo_idx = parsed.char_to_cue_idx[w_s_lo] if w_s_lo < M else num_cues
                c_hi_idx = (parsed.char_to_cue_idx[w_s_hi - 1] + 1) if w_s_hi > w_s_lo else c_lo_idx
                _refresh_l1_cue_flags(c_lo_idx, c_hi_idx)
                swapped = True
                break
        if not swapped:
            break

    # Collect strictly monotonic reliable multi-char Layer-1 anchors (size >= 2 on aligned cues).
    reliable_anchors: list[tuple[int, int]] = []
    for s_idx in range(M):
        a_idx = s_to_a[s_idx]
        if a_idx is None:
            continue
        cue_k = parsed.char_to_cue_idx[s_idx]
        if l1_block_size[s_idx] >= 2 and l1_cue_aligned[cue_k]:
            reliable_anchors.append((s_idx, a_idx))

    # ------------------------------------------------------------------
    # Layer 2: Bounded local pypinyin toneless homophone alignment
    # ------------------------------------------------------------------
    # Only compute pinyin if at least one non-blocked cue has incomplete coverage (< 1.0).
    needs_l2 = False
    for k, (c_s, c_e) in enumerate(parsed.cue_char_ranges):
        if l1_cue_non_narration_blocked[k] or k in skipped_skewed_cues or c_e <= c_s:
            continue
        matched_cnt, _, _ = _compute_cue_hit_stats(s_to_a, c_s, c_e)
        if matched_cnt < (c_e - c_s):
            needs_l2 = True
            break

    if needs_l2:
        s_pinyin, a_pinyin = _get_pinyins()

        # Build bounded (s_lo..s_hi, a_lo..a_hi) windows between consecutive reliable anchors.
        boundaries: list[tuple[int, int]] = [(-1, -1)] + reliable_anchors + [(M, N)]
        for b_idx in range(len(boundaries) - 1):
            s_prev, a_prev = boundaries[b_idx]
            s_next, a_next = boundaries[b_idx + 1]
            s_lo = s_prev + 1
            s_hi = s_next
            a_lo = a_prev + 1
            a_hi = a_next
            if s_lo >= s_hi or a_lo >= a_hi:
                continue

            # Filter out positions belonging to blocked non-narration cues so they cannot
            # steal ASR homophones from adjacent spoken cues.
            eligible_s_indices = [
                idx
                for idx in range(s_lo, s_hi)
                if not l1_cue_non_narration_blocked[parsed.char_to_cue_idx[idx]]
                and parsed.char_to_cue_idx[idx] not in skipped_skewed_cues
            ]
            if not eligible_s_indices:
                continue

            # Check if every eligible position is already matched in Layer 1.
            if all(s_to_a[idx] is not None for idx in eligible_s_indices):
                continue

            sub_s_py = [s_pinyin[idx] for idx in eligible_s_indices]
            sub_a_py = a_pinyin[a_lo:a_hi]

            sm_l2 = difflib.SequenceMatcher(None, sub_s_py, sub_a_py, autojunk=False)
            for i_s, i_a, size in sm_l2.get_matching_blocks():
                if size <= 0:
                    continue
                for off in range(size):
                    orig_s_idx = eligible_s_indices[i_s + off]
                    orig_a_idx = a_lo + i_a + off
                    if s_to_a[orig_s_idx] is None:
                        s_to_a[orig_s_idx] = orig_a_idx

    # ------------------------------------------------------------------
    # Cue classification, outlier pruning, raw spans, and edge interpolation
    # ------------------------------------------------------------------
    for c_s, c_e in parsed.cue_char_ranges:
        _prune_cue_outliers(s_to_a, c_s, c_e, asr_result.chars, a_norm_to_orig_range)

    median_char_dur = _compute_median_char_duration(s_to_a, asr_result, a_norm_to_orig_range)
    max_edge_step = min(0.25, max(0.10, median_char_dur))

    cue_is_aligned: list[bool] = [False] * num_cues
    raw_matched_bounds: list[tuple[float, float] | None] = [None] * num_cues
    missing_edges: list[tuple[int, int]] = [(0, 0)] * num_cues

    for k, (c_s, c_e) in enumerate(parsed.cue_char_ranges):
        cue_len = c_e - c_s
        matched_cnt, ratio, max_hit = _compute_cue_hit_stats(s_to_a, c_s, c_e)
        unaligned = _should_mark_unaligned(
            parsed.cues[k].text,
            cue_len,
            matched_cnt,
            ratio,
            max_hit,
            cfg,
        )
        items[k].confidence = round(ratio, 4)

        if unaligned:
            cue_is_aligned[k] = False
            items[k].status = "unaligned"
            items[k].enabled = False
            items[k].start = None
            items[k].end = None
            continue

        matched_rel: list[tuple[int, int]] = [
            (pos - c_s, s_to_a[pos])  # type: ignore[misc]
            for pos in range(c_s, c_e)
            if s_to_a[pos] is not None
        ]
        first_rel, first_a = matched_rel[0]
        last_rel, last_a = matched_rel[-1]

        first_orig = a_norm_to_orig_range[first_a][0]
        last_orig = a_norm_to_orig_range[last_a][1]
        m_start = asr_result.chars[first_orig].start
        m_end = asr_result.chars[last_orig].end
        if m_end <= m_start:
            m_end = m_start + 0.05

        cue_is_aligned[k] = True
        raw_matched_bounds[k] = (m_start, m_end)
        missing_edges[k] = (first_rel, (cue_len - 1) - last_rel)

    # Extrapolate missing leading/trailing chars bounded by [prev_valid_end, next_valid_start].
    aligned_indices = [k for k in range(num_cues) if cue_is_aligned[k]]
    for pos, k in enumerate(aligned_indices):
        m_start, m_end = raw_matched_bounds[k]  # type: ignore[misc]
        miss_head, miss_tail = missing_edges[k]

        prev_valid_end = 0.0
        if pos > 0:
            prev_k = aligned_indices[pos - 1]
            prev_end = items[prev_k].end
            if prev_end is not None:
                prev_valid_end = prev_end

        next_valid_start = asr_result.duration if asr_result.duration > 0 else m_end + 1.0
        if pos + 1 < len(aligned_indices):
            next_k = aligned_indices[pos + 1]
            next_bounds = raw_matched_bounds[next_k]
            if next_bounds is not None:
                next_valid_start = next_bounds[0]

        est_start = m_start
        if miss_head > 0:
            extrap = min(miss_head * max_edge_step, miss_head * 0.25)
            est_start = max(prev_valid_end, 0.0, m_start - extrap)
            est_start = min(est_start, m_start)

        est_end = m_end
        if miss_tail > 0:
            extrap = min(miss_tail * max_edge_step, miss_tail * 0.25)
            max_allowed_end = (
                min(next_valid_start, asr_result.duration)
                if asr_result.duration > 0
                else next_valid_start
            )
            est_end = min(max_allowed_end, m_end + extrap)
            est_end = max(est_end, m_end)

        if est_end - est_start < 0.10:
            est_end = est_start + 0.10

        items[k].status = "accurate"
        items[k].enabled = True
        items[k].start = round(est_start, 4)
        items[k].end = round(est_end, 4)

    # ------------------------------------------------------------------
    # Post-processing: overlap repair, short gap fill, global offset
    # ------------------------------------------------------------------
    fix_overlaps(items)
    if cfg.gap_fill_enabled:
        apply_short_gap_fill(items, threshold=cfg.gap_threshold)
    if cfg.global_offset != 0.0:
        max_dur = asr_result.duration if asr_result.duration > 0 else None
        apply_global_offset(items, cfg.global_offset, max_duration=max_dur)

    # ------------------------------------------------------------------
    # Populate normalized per-character timing fractions for karaoke / 走字
    # ------------------------------------------------------------------
    _populate_char_timings(
        items,
        parsed.cue_char_ranges,
        s_to_a,
        asr_result,
        cfg.global_offset,
        a_norm_to_orig_range=a_norm_to_orig_range,
    )

    return items


def _enforce_monotonic_fracs(raw_fracs: Sequence[tuple[float, float]]) -> list[list[float]]:
    """Enforce strict monotonic non-overlapping [f0, f1] spans across [0.0, 1.0]."""
    n = len(raw_fracs)
    if n == 0:
        return []
    if n == 1:
        return [[0.0, 1.0]]

    total_ticks = 10000
    if n > total_ticks:
        return [[round(i / float(n), 6), round((i + 1) / float(n), 6)] for i in range(n)]

    out_ticks: list[tuple[int, int]] = []
    prev_t1 = 0
    for i, (f0, f1) in enumerate(raw_fracs):
        max_t0 = total_ticks - (n - i)
        if i == 0:
            t0 = 0
        else:
            t0 = max(prev_t1, int(round(max(0.0, min(1.0, f0)) * total_ticks)))
            t0 = min(t0, max_t0)

        if i == n - 1:
            t1 = total_ticks
        else:
            max_t1 = total_ticks - (n - 1 - i)
            t1 = int(round(max(0.0, min(1.0, f1)) * total_ticks))
            if t1 <= t0:
                t1 = t0 + max(1, (total_ticks - t0) // (n - i))
            t1 = min(t1, max_t1)
            t1 = max(t1, t0 + 1)

        out_ticks.append((t0, t1))
        prev_t1 = t1

    return [[round(t0 / 10000.0, 4), round(t1 / 10000.0, 4)] for t0, t1 in out_ticks]


def _map_spans_to_vis_fracs(
    spans: Sequence[tuple[float, float]],
    vis_len: int,
    cue_start: float,
    cue_end: float,
) -> list[list[float]]:
    """Forward-trim spans within [cue_start, cue_end] and map cleanly onto vis_len visible chars."""
    if vis_len <= 0:
        return []
    n_sp = len(spans)
    if n_sp == 0:
        return _enforce_monotonic_fracs(
            [(i / float(vis_len), (i + 1) / float(vis_len)) for i in range(vis_len)]
        )

    dur = max(1e-4, cue_end - cue_start)
    # If all spans fell entirely outside [cue_start, cue_end], distribute evenly
    if spans[-1][1] <= cue_start + 1e-6 or spans[0][0] >= cue_end - 1e-6:
        return _enforce_monotonic_fracs(
            [(i / float(vis_len), (i + 1) / float(vis_len)) for i in range(vis_len)]
        )

    min_step = min(0.001, dur / float(max(1, n_sp * 2)))
    trimmed: list[tuple[float, float]] = []
    for j, (raw_s, raw_e) in enumerate(spans):
        s = max(cue_start, min(cue_end - min_step * (n_sp - j), float(raw_s)))
        if trimmed:
            s = max(s, trimmed[-1][1])
        s = min(s, cue_end - min_step * (n_sp - j))
        if j + 1 < n_sp:
            next_raw_s = float(spans[j + 1][0])
            e = min(float(raw_e), next_raw_s) if next_raw_s > s else (s + min_step)
            e = max(s + min_step, e)
            e = min(e, cue_end - min_step * (n_sp - 1 - j))
            if e <= s:
                e = s + min_step
        else:
            e = max(s + min_step, min(cue_end, float(raw_e)))
        trimmed.append((s, e))

    raw_fracs: list[tuple[float, float]] = []
    for i in range(vis_len):
        u0 = (i / float(vis_len)) * n_sp
        u1 = ((i + 1) / float(vis_len)) * n_sp
        k0 = min(n_sp - 1, max(0, int(u0)))
        rem0 = max(0.0, min(1.0, u0 - k0))
        t0 = trimmed[k0][0] + rem0 * (trimmed[k0][1] - trimmed[k0][0])

        if abs(u1 - round(u1)) < 1e-9 and int(round(u1)) >= 1:
            k1 = min(n_sp - 1, int(round(u1)) - 1)
            t1 = trimmed[k1][1]
        else:
            k1 = min(n_sp - 1, max(0, int(u1)))
            rem1 = max(0.0, min(1.0, u1 - k1))
            t1 = trimmed[k1][0] + rem1 * (trimmed[k1][1] - trimmed[k1][0])

        f0 = max(0.0, min(1.0, (t0 - cue_start) / dur))
        f1 = max(f0, min(1.0, (t1 - cue_start) / dur))
        raw_fracs.append((f0, f1))

    return _enforce_monotonic_fracs(raw_fracs)


def _populate_char_timings(
    items: list[SubtitleItem],
    cue_char_ranges: Sequence[tuple[int, int]],
    s_to_a: Sequence[int | None],
    asr_result: ASRResult,
    global_offset: float = 0.0,
    a_norm_to_orig_range: Sequence[tuple[int, int]] | None = None,
) -> None:
    """Store normalized [frac_start, frac_end] in item.effects['char_timings'] for aligned cues."""
    asr_chars = asr_result.chars
    for k, (c_s, c_e) in enumerate(cue_char_ranges):
        if k >= len(items):
            break
        item = items[k]
        if item.start is None or item.end is None or item.end <= item.start:
            continue
        raw_clean = item.text.replace("\r\n", "\n").replace("\r", "\n")
        vis_chars = [ch for ch in raw_clean if ch != "\n"]
        vis_len = len(vis_chars)
        if vis_len == 0:
            continue

        cue_start = float(item.start)
        cue_end = float(item.end)
        dur = max(1e-4, cue_end - cue_start)
        cue_len = max(0, c_e - c_s)

        # Build per-norm-char absolute timestamp spans from ASR matches + linear interpolation
        norm_spans: list[tuple[float, float]] = []
        if cue_len > 0:
            known: list[tuple[int, float, float]] = []
            for rel in range(cue_len):
                a_idx = s_to_a[c_s + rel]
                if a_idx is not None:
                    if a_norm_to_orig_range is not None:
                        if not (0 <= a_idx < len(a_norm_to_orig_range)):
                            continue
                        orig_s, orig_e = a_norm_to_orig_range[a_idx]
                    else:
                        orig_s, orig_e = a_idx, a_idx
                    if 0 <= orig_s < len(asr_chars) and 0 <= orig_e < len(asr_chars):
                        ts0 = max(cue_start, min(cue_end, asr_chars[orig_s].start + global_offset))
                        ts1 = max(ts0, min(cue_end, asr_chars[orig_e].end + global_offset))
                        known.append((rel, ts0, ts1))

            if known:
                # Forward-trim known timestamps so k_s < k_e <= next_k_s within [cue_start, cue_end]
                trimmed_known: list[tuple[int, float, float]] = []
                n_k = len(known)
                min_k_step = min(0.001, dur / float(max(1, n_k * 2)))
                for j, (k_rel, raw_ks, raw_ke) in enumerate(known):
                    ks = max(cue_start, min(cue_end - min_k_step * (n_k - j), raw_ks))
                    if trimmed_known:
                        ks = max(ks, trimmed_known[-1][2])
                    ks = min(ks, cue_end - min_k_step * (n_k - j))
                    if j + 1 < n_k:
                        next_ks = known[j + 1][1]
                        ke = min(raw_ke, next_ks) if next_ks > ks else (ks + min_k_step)
                        ke = max(ks + min_k_step, ke)
                        ke = min(ke, cue_end - min_k_step * (n_k - 1 - j))
                        if ke <= ks:
                            ke = ks + min_k_step
                    else:
                        ke = max(ks + min_k_step, min(cue_end, raw_ke))
                    trimmed_known.append((k_rel, ks, ke))

                # Interpolate each normalized char position
                k_ptr = 0
                for rel in range(cue_len):
                    while k_ptr + 1 < len(trimmed_known) and trimmed_known[k_ptr + 1][0] <= rel:
                        k_ptr += 1
                    k_rel, k_s, k_e = trimmed_known[k_ptr]
                    if k_rel == rel:
                        norm_spans.append((k_s, k_e))
                    elif rel < k_rel:
                        # Before first matched char
                        frac = float(rel) / float(max(1, k_rel))
                        frac_next = float(rel + 1) / float(max(1, k_rel))
                        t0 = cue_start + (k_s - cue_start) * frac
                        t1 = cue_start + (k_s - cue_start) * frac_next
                        norm_spans.append((t0, max(t0 + 1e-4, t1)))
                    elif k_ptr + 1 < len(trimmed_known):
                        # Between trimmed_known[k_ptr] and trimmed_known[k_ptr + 1]
                        n_rel, n_s, _ = trimmed_known[k_ptr + 1]
                        span_cnt = max(1, n_rel - k_rel)
                        step_idx = rel - k_rel
                        t0 = (
                            k_e + (n_s - k_e) * ((step_idx - 1) / max(1, span_cnt - 1))
                            if span_cnt > 1
                            else k_e
                        )
                        t1 = (
                            k_e + (n_s - k_e) * (step_idx / max(1, span_cnt - 1))
                            if span_cnt > 1
                            else n_s
                        )
                        norm_spans.append((min(t0, t1), max(t0 + 1e-4, t1)))
                    else:
                        # After last matched char
                        rem_cnt = max(1, cue_len - 1 - k_rel)
                        step_idx = rel - k_rel
                        t0 = k_e + (cue_end - k_e) * ((step_idx - 1) / rem_cnt)
                        t1 = k_e + (cue_end - k_e) * (step_idx / rem_cnt)
                        norm_spans.append((t0, max(t0 + 1e-4, t1)))

        if not norm_spans:
            continue

        fracs = _map_spans_to_vis_fracs(norm_spans, vis_len, cue_start, cue_end)
        if fracs:
            if not isinstance(item.effects, dict):
                item.effects = {}
            item.effects["char_timings"] = fracs


_S2TW_CONVERTER: object | None = None


def _convert_s2tw(text: str) -> str:
    """Lazily convert Simplified Chinese ASR text to Taiwan Traditional Chinese (s2tw)."""
    global _S2TW_CONVERTER
    if not text:
        return text
    if _S2TW_CONVERTER is None:
        try:
            import opencc  # Lazy import to preserve startup budget

            _S2TW_CONVERTER = opencc.OpenCC("s2tw")
        except Exception:
            try:
                import opencc

                _S2TW_CONVERTER = opencc.OpenCC("s2t")
            except Exception:
                return text
    try:
        return str(_S2TW_CONVERTER.convert(text))  # type: ignore[attr-defined]
    except Exception:
        return text


def _token_visual_units(tok: str) -> float:
    units = 0.0
    for ch in tok:
        units += 0.55 if ord(ch) < 128 else 1.0
    return max(0.55, units)


def _is_ascii_alnum(ch: str) -> bool:
    return ch.isascii() and ch.isalnum()


def _find_vad_index(t_s: float, vad_segments: Sequence[tuple[float, float]]) -> int:
    for idx, (vs, ve) in enumerate(vad_segments):
        if vs - 0.05 <= t_s <= ve + 0.05:
            return idx
    return -1


def transcribe_asr_to_items(
    asr_result: ASRResult,
    config: AlignmentConfig | None = None,
    max_chars_per_line: int = 13,
    pause_split_s: float = 0.42,
    to_traditional: bool = True,
) -> list[SubtitleItem]:
    """Build Shorts-friendly SubtitleItems directly from ASRResult without a TXT script.

    Segments on VAD boundaries, inter-char silences, and smart breath lookback around
    `max_chars_per_line`, converts to Taiwan Traditional Chinese (`s2tw`), and populates
    monotonic `item.effects['char_timings']` so karaoke/typewriter effects sync to voice.
    """
    cfg = config or AlignmentConfig()
    chars = [
        c
        for c in (asr_result.chars or [])
        if (c.display_char or c.char) and (c.display_char or c.char).strip()
    ]
    if not chars:
        return []

    max_units = max(6.0, float(max_chars_per_line))
    pause_thr = max(0.18, float(pause_split_s))
    vad_segs = asr_result.vad_segments or []

    groups: list[list[CharTimestamp]] = []
    cur: list[CharTimestamp] = []
    cur_units = 0.0
    cur_vad = -1

    for tok in chars:
        tok_disp = tok.display_char or tok.char
        tok_units = _token_visual_units(tok_disp)
        tok_vad = _find_vad_index((tok.start + tok.end) * 0.5, vad_segs) if vad_segs else -1

        if not cur:
            cur = [tok]
            cur_units = tok_units
            cur_vad = tok_vad
            continue

        prev = cur[-1]
        gap = max(0.0, tok.start - prev.end)
        cur_dur = max(0.0, prev.end - cur[0].start)
        vad_changed = vad_segs and cur_vad != -1 and tok_vad != -1 and tok_vad != cur_vad

        if (not tok.continuing) and (gap >= pause_thr or vad_changed or cur_dur >= 3.8):
            groups.append(cur)
            cur = [tok]
            cur_units = tok_units
            cur_vad = tok_vad
            continue

        if (not tok.continuing) and cur_units + tok_units > max_units and len(cur) >= 4:
            # Look back up to 5 tokens for a natural breath gap so we don't split mid-phrase
            best_split = len(cur)
            best_gap = 0.08
            search_lo = max(2, len(cur) - 5)
            for j in range(len(cur) - 1, search_lo - 1, -1):
                if cur[j].continuing:
                    continue
                g_j = cur[j].start - cur[j - 1].end
                if g_j >= best_gap:
                    best_gap = g_j
                    best_split = j
            if best_split < len(cur):
                groups.append(cur[:best_split])
                rem = cur[best_split:]
                cur = rem + [tok]
                cur_units = sum(_token_visual_units(x.display_char or x.char) for x in cur)
                cur_vad = tok_vad
            else:
                groups.append(cur)
                cur = [tok]
                cur_units = tok_units
                cur_vad = tok_vad
            continue

        cur.append(tok)
        cur_units += tok_units
        if cur_vad == -1:
            cur_vad = tok_vad

    if cur:
        groups.append(cur)

    # Merge tiny 1-char orphan trailing fragment into neighbor if close in time (< 0.35s)
    merged_groups: list[list[CharTimestamp]] = []
    for grp in groups:
        if (
            merged_groups
            and len(grp) == 1
            and (grp[0].start - merged_groups[-1][-1].end) < 0.35
            and sum(_token_visual_units(x.display_char or x.char) for x in merged_groups[-1])
            <= max_units + 1.5
        ):
            merged_groups[-1].extend(grp)
        else:
            merged_groups.append(grp)

    items: list[SubtitleItem] = []
    group_spans: list[list[tuple[float, float]]] = []

    for idx, grp in enumerate(merged_groups, start=1):
        raw_parts: list[str] = []
        tok_spans: list[tuple[float, float]] = []
        for t_i, tok in enumerate(grp):
            piece = (tok.display_char or tok.char).strip()
            if not piece:
                continue
            if (
                raw_parts
                and not tok.continuing
                and _is_ascii_alnum(raw_parts[-1][-1])
                and _is_ascii_alnum(piece[0])
            ):
                raw_parts.append(" ")
                mid_t = (grp[t_i - 1].end + tok.start) * 0.5
                tok_spans.append((mid_t, mid_t))
            raw_parts.append(piece)
            c_len = len(piece)
            t_dur = max(1e-4 * c_len, tok.end - tok.start)
            for ci in range(c_len):
                c0 = tok.start + t_dur * (ci / float(c_len))
                c1 = tok.start + t_dur * ((ci + 1) / float(c_len))
                tok_spans.append((c0, c1))

        text_raw = "".join(raw_parts).strip()
        if not text_raw:
            continue
        final_text = _convert_s2tw(text_raw) if to_traditional else text_raw

        start_s = max(0.0, round(grp[0].start, 4))
        end_s = max(round(start_s + 0.12, 4), round(grp[-1].end, 4))
        if asr_result.duration > 0:
            end_s = min(round(asr_result.duration, 4), end_s)
            if end_s <= start_s:
                end_s = round(start_s + 0.10, 4)

        items.append(
            SubtitleItem(
                index=idx,
                enabled=True,
                start=start_s,
                end=end_s,
                text=final_text,
                status="accurate",
                confidence=1.0,
                original_line_idx=None,
                effects={},
            )
        )
        group_spans.append(tok_spans)

    if not items:
        return []

    # Re-index sequentially
    for i, it in enumerate(items, start=1):
        it.index = i

    fix_overlaps(items)
    if cfg.gap_fill_enabled:
        apply_short_gap_fill(items, threshold=cfg.gap_threshold)
    if cfg.global_offset != 0.0:
        max_dur = asr_result.duration if asr_result.duration > 0 else None
        apply_global_offset(items, cfg.global_offset, max_duration=max_dur)

    # Populate strict monotonic char_timings for every transcribed cue
    # (handling s2tw unequal lengths)
    for item, spans in zip(items, group_spans, strict=False):
        if item.start is None or item.end is None or item.end <= item.start:
            continue
        vis_chars = [ch for ch in item.text if ch != "\n"]
        vis_len = len(vis_chars)
        if vis_len == 0 or not spans:
            continue
        c_start = float(item.start)
        c_end = float(item.end)
        shifted_spans = [(s0 + cfg.global_offset, s1 + cfg.global_offset) for s0, s1 in spans]
        fracs = _map_spans_to_vis_fracs(shifted_spans, vis_len, c_start, c_end)
        if fracs:
            if not isinstance(item.effects, dict):
                item.effects = {}
            item.effects["char_timings"] = fracs

    return items
