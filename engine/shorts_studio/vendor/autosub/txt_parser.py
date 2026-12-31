# Vendored read-only from D:\AutoSub\core\txt_parser.py
"""TXT script encoding detection, parsing, and comparison-only normalization."""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from .adapter import SubtitleItem

ENCODING_CANDIDATES: tuple[str, ...] = ("utf-8-sig", "utf-8", "cp950", "big5", "gb18030")

_OPENCC_T2S = None

_DIGIT_ZH = ("零", "一", "二", "三", "四", "五", "六", "七", "八", "九")
_UNIT_ZH = ("", "十", "百", "千")

# Strip CJK & ASCII punctuation, ellipsis, symbols, and all whitespace (comparison-only).
_STRIP_PUNCT_WS_RE = re.compile(
    r"[\s\u3000"
    r"，。！？、；：‘’“”「」『』（）()\[\]【】《》〈〉〔〕｛｝{}"
    r"—－\-–_·~～‧•・…,.!?;:'\"`/\\|@#$%^&*+=<>]+"
)
_THOUSANDS_RE = re.compile(
    r"(?<![A-Za-z0-9.])(?<!\d,)(\d{1,3}(?:,\d{3})+)(?=(?:\.\d+)?(?![A-Za-z0-9.]|,\d))"
)
_PERCENT_RE = re.compile(r"(?<![A-Za-z0-9.])(\d+(?:\.\d+)?)%")
_DECIMAL_RE = re.compile(r"(?<![A-Za-z0-9.])(\d+)\.(\d+)(?![A-Za-z0-9.])")
_YEAR_RE = re.compile(
    r"(?<![A-Za-z0-9.])((?:19\d{2}|20\d{2})(?=年)|19(?:0[1-9]|[1-9]\d)|20(?:0[1-9]|[1-9]\d))(?![A-Za-z0-9.])"
)
_LEADING_ZERO_CODE_RE = re.compile(r"(?<![A-Za-z0-9.])(0\d+)(?![A-Za-z0-9.])")
_INTEGER_RE = re.compile(r"(?<![0-9.])([1-9]\d*|0)(?![0-9.])")


@dataclass
class ParsedCue:
    """Single non-blank line extracted from a TXT script."""

    index: int  # 1-based cue index
    text: str  # 100% original non-whitespace-stripped-ends line text
    original_line_idx: int  # 0-based line index in source TXT
    norm_text: str  # Comparison-only normalized string


@dataclass
class ParsedScript:
    """Parsed TXT script with flattened character-to-cue index mapping."""

    cues: list[ParsedCue]
    norm_chars: list[str]
    char_to_cue_idx: list[int]  # Maps each norm_chars[i] -> 0-based index into cues
    cue_char_ranges: list[
        tuple[int, int]
    ]  # For cues[k]: [start_char_idx, end_char_idx) in norm_chars


def _get_opencc_t2s():
    """Lazily instantiate OpenCC('t2s') converter so module import stays instantaneous."""
    global _OPENCC_T2S
    if _OPENCC_T2S is None:
        from opencc import OpenCC  # Lazy import (< 3.0s app startup invariant)

        _OPENCC_T2S = OpenCC("t2s")
    return _OPENCC_T2S


def _digits_to_zh(digits: str) -> str:
    return "".join(_DIGIT_ZH[int(ch)] for ch in digits)


def _section_to_zh(num: int) -> str:
    """Convert an integer 0 <= num < 10000 to Simplified Chinese."""
    if num == 0:
        return ""
    parts: list[str] = []
    zero_pending = False
    for pos in range(3, -1, -1):
        divisor = 10**pos
        digit = (num // divisor) % 10
        if digit == 0:
            if parts:
                zero_pending = True
        else:
            if zero_pending:
                parts.append(_DIGIT_ZH[0])
                zero_pending = False
            if pos == 1 and digit == 1 and not parts:
                parts.append(_UNIT_ZH[pos])
            else:
                parts.append(_DIGIT_ZH[digit] + _UNIT_ZH[pos])
    return "".join(parts)


def int_to_zh(n: int) -> str:
    """Convert a non-negative integer to spoken Simplified Chinese."""
    if n < 0:
        return "负" + int_to_zh(-n)
    if n == 0:
        return _DIGIT_ZH[0]
    if n >= 100_000_000:
        yi = n // 100_000_000
        rem = n % 100_000_000
        res = int_to_zh(yi) + "亿"
        if rem > 0:
            if rem < 10_000_000:
                res += _DIGIT_ZH[0]
            res += int_to_zh(rem)
        return res

    wan = n // 10_000
    rem = n % 10_000
    if wan == 0:
        return _section_to_zh(rem)

    if wan == 1 and rem == 0:
        return "一万"
    wan_str = _section_to_zh(wan)
    if 10 <= wan < 20 and wan_str.startswith("十"):
        pass
    res = wan_str + "万"
    if rem > 0:
        if rem < 1000:
            res += _DIGIT_ZH[0]
        res += _section_to_zh(rem)
    return res


def number_str_to_zh(num_str: str) -> str:
    """Convert an integer or decimal numeric string to spoken Simplified Chinese."""
    if "." in num_str:
        int_part, frac_part = num_str.split(".", 1)
        int_zh = int_to_zh(int(int_part)) if int_part else _DIGIT_ZH[0]
        return f"{int_zh}点{_digits_to_zh(frac_part)}"
    return int_to_zh(int(num_str))


def normalize_for_alignment(text: str) -> str:
    """Normalize text for internal ASR/alignment comparison ONLY.

    Applies OpenCC t2s, converts percentages, decimals, 4-digit years / leading-zero codes,
    and general integers to spoken Simplified Chinese, strips CJK/ASCII punctuation &
    whitespace, and lowercases ASCII.
    """
    if not text:
        return ""

    converted = _get_opencc_t2s().convert(text)
    converted = converted.replace("...", "").replace("…", "")

    # 0. Strip valid thousands separators (e.g. 1,000 -> 1000) before number rules
    converted = _THOUSANDS_RE.sub(lambda m: m.group(1).replace(",", ""), converted)

    # 1. Percentages: 50% -> 百分之五十, 3.5% -> 百分之三点五
    converted = _PERCENT_RE.sub(lambda m: "百分之" + number_str_to_zh(m.group(1)), converted)

    # 2. Decimals: 3.14 -> 三点一四
    converted = _DECIMAL_RE.sub(
        lambda m: f"{int_to_zh(int(m.group(1)))}点{_digits_to_zh(m.group(2))}",
        converted,
    )

    # 3. 4-digit years (19xx / 20xx): 2026 -> 二零二六
    converted = _YEAR_RE.sub(lambda m: _digits_to_zh(m.group(1)), converted)

    # 4. Leading-zero codes (007, 0123): digit-by-digit
    converted = _LEADING_ZERO_CODE_RE.sub(lambda m: _digits_to_zh(m.group(1)), converted)

    # 5. General standalone integers (e.g. 2000 -> 二千, 12 -> 十二)
    converted = _INTEGER_RE.sub(lambda m: int_to_zh(int(m.group(1))), converted)

    # 6. Strip punctuation and whitespace, lowercase ASCII
    converted = _STRIP_PUNCT_WS_RE.sub("", converted)
    return converted.lower()


def decode_txt_bytes(raw_bytes: bytes) -> tuple[str, str]:
    """Decode TXT bytes (UTF-16 BOM, utf-8-sig, utf-8, cp950, big5, gb18030)."""
    if raw_bytes.startswith(b"\xff\xfe"):
        text = raw_bytes.decode("utf-16-le")
        if text.startswith("\ufeff"):
            text = text[1:]
        return text, "utf-16-le"
    if raw_bytes.startswith(b"\xfe\xff"):
        text = raw_bytes.decode("utf-16-be")
        if text.startswith("\ufeff"):
            text = text[1:]
        return text, "utf-16-be"

    last_err: UnicodeDecodeError | None = None
    for enc in ENCODING_CANDIDATES:
        try:
            return raw_bytes.decode(enc), enc
        except UnicodeDecodeError as exc:
            last_err = exc
    raise UnicodeDecodeError(
        last_err.encoding if last_err else "unknown",
        raw_bytes,
        last_err.start if last_err else 0,
        last_err.end if last_err else len(raw_bytes),
        "無法以 utf-16-le、utf-16-be、utf-8-sig、utf-8、cp950、big5 或 gb18030 解碼此 TXT 檔案",
    )


def read_txt_file(path: str | Path) -> str:
    """Read and decode a TXT script file using strict encoding fallback order."""
    target = Path(path)
    raw = target.read_bytes()
    text, _ = decode_txt_bytes(raw)
    return text


def parse_txt_text(content: str) -> ParsedScript:
    """Parse raw TXT content into ParsedScript without altering original cue text."""
    cues: list[ParsedCue] = []
    norm_chars: list[str] = []
    char_to_cue_idx: list[int] = []
    cue_char_ranges: list[tuple[int, int]] = []

    # Strip potential BOM if caller passed raw string from elsewhere
    cleaned_content = content.lstrip("\ufeff")
    lines = [ln.rstrip("\r") for ln in cleaned_content.split("\n")]
    non_empty_indices = [i for i, ln in enumerate(lines) if ln.strip()]
    if not non_empty_indices:
        return ParsedScript(
            cues=cues,
            norm_chars=norm_chars,
            char_to_cue_idx=char_to_cue_idx,
            cue_char_ranges=cue_char_ranges,
        )

    first_idx = non_empty_indices[0]
    last_idx = non_empty_indices[-1]
    has_internal_blank = any(not lines[i].strip() for i in range(first_idx + 1, last_idx))

    raw_cues: list[tuple[int, str]] = []
    if has_internal_blank:
        block_lines: list[str] = []
        block_start_idx: int | None = None
        for line_idx in range(first_idx, last_idx + 1):
            stripped = lines[line_idx].strip()
            if stripped:
                if block_start_idx is None:
                    block_start_idx = line_idx
                block_lines.append(stripped)
            elif block_lines:
                assert block_start_idx is not None
                raw_cues.append((block_start_idx, "\n".join(block_lines)))
                block_lines = []
                block_start_idx = None
        if block_lines:
            assert block_start_idx is not None
            raw_cues.append((block_start_idx, "\n".join(block_lines)))
    else:
        for line_idx in non_empty_indices:
            raw_cues.append((line_idx, lines[line_idx].strip()))

    for line_idx, stripped in raw_cues:
        cue_zero_idx = len(cues)
        norm = normalize_for_alignment(stripped)
        start_pos = len(norm_chars)
        for ch in norm:
            norm_chars.append(ch)
            char_to_cue_idx.append(cue_zero_idx)
        end_pos = len(norm_chars)

        cues.append(
            ParsedCue(
                index=cue_zero_idx + 1,
                text=stripped,
                original_line_idx=line_idx,
                norm_text=norm,
            )
        )
        cue_char_ranges.append((start_pos, end_pos))

    return ParsedScript(
        cues=cues,
        norm_chars=norm_chars,
        char_to_cue_idx=char_to_cue_idx,
        cue_char_ranges=cue_char_ranges,
    )


def parse_txt_file(path: str | Path) -> ParsedScript:
    """Read a TXT file with encoding detection and parse into ParsedScript."""
    return parse_txt_text(read_txt_file(path))


def build_parsed_script_from_lines(lines: Iterable[str]) -> ParsedScript:
    """Build a ParsedScript from an existing sequence of cue strings (preserving order)."""
    cues: list[ParsedCue] = []
    norm_chars: list[str] = []
    char_to_cue_idx: list[int] = []
    cue_char_ranges: list[tuple[int, int]] = []

    for idx, text in enumerate(lines):
        stripped = text.strip()
        if not stripped:
            continue
        cue_zero_idx = len(cues)
        norm = normalize_for_alignment(stripped)
        start_pos = len(norm_chars)
        for ch in norm:
            norm_chars.append(ch)
            char_to_cue_idx.append(cue_zero_idx)
        end_pos = len(norm_chars)
        cues.append(
            ParsedCue(
                index=cue_zero_idx + 1,
                text=stripped,
                original_line_idx=idx,
                norm_text=norm,
            )
        )
        cue_char_ranges.append((start_pos, end_pos))

    return ParsedScript(
        cues=cues,
        norm_chars=norm_chars,
        char_to_cue_idx=char_to_cue_idx,
        cue_char_ranges=cue_char_ranges,
    )


def to_subtitle_items(parsed: ParsedScript) -> list[SubtitleItem]:
    """Convert ParsedScript cues into initial SubtitleItem seeds prior to alignment."""
    return [
        SubtitleItem(
            index=cue.index,
            enabled=True,
            start=None,
            end=None,
            text=cue.text,
            status="accurate",
            confidence=0.0,
            original_line_idx=cue.original_line_idx,
        )
        for cue in parsed.cues
    ]
