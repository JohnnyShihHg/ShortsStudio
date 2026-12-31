"""Pure-stdlib .docx screenplay parser and candidate script finder (P1-06)."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
import zipfile
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from shorts_studio.core.schemas import ScriptAct, ScriptItem, ScriptScene, ScriptV1

_W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"

_ACT_RE = re.compile(r"【([^】]+)】")
_SCENE_META_RE = re.compile(
    r"^場景[：:]\s*(?P<place>.+?)(?:\s+時間[：:]\s*(?P<time>.+?))?(?:\s+人物[：:]\s*(?P<chars>.+))?$"
)
_SCENE_BLOCK_RE = re.compile(r"^Scene\s*\d+[｜|:：\s]+(?P<title>.+)$", re.IGNORECASE)
_BRACKET_TAG_FIXED_RE = re.compile(
    r"[\[［](?P<kind>SFX|sfx|畫面[^：:\]］]*)[：:]\s*(?P<body>[^\]］]+)[\]］]"
)
_OS_PREFIX_RE = re.compile(r"^[（(]\s*OS\s*[）)]\s*[：:]\s*(?P<body>.+)$", re.IGNORECASE)
_NARRATOR_PREFIX_RE = re.compile(r"^(?:旁白|VO|旁白\s*VO)[：:]\s*(?P<body>.+)$", re.IGNORECASE)
_DIALOGUE_RE = re.compile(
    r"^(?P<speaker>[^：:\n]{1,20}?)(?:\s*[（(][^）)]{1,30}[）)])?\s*[：:]\s*(?P<body>.+)$"
)
_NON_SPEAKER_PREFIXES = ("劇本", "場景", "時間", "人物", "核心概念", "備註", "轉場", "標題")


def _extract_docx_paragraphs(docx_path: Path) -> list[str]:
    """Read paragraphs and table cells from word/document.xml using pure stdlib."""
    if not docx_path.is_file():
        raise FileNotFoundError(f"Script .docx not found: {docx_path}")
    with zipfile.ZipFile(docx_path, "r") as zf:
        xml_bytes = zf.read("word/document.xml")

    root = ET.fromstring(xml_bytes)
    body = root.find(f"{_W_NS}body")
    if body is None:
        return []

    lines: list[str] = []

    def _p_text(p_elem: ET.Element) -> str:
        parts = [t.text for t in p_elem.iter(f"{_W_NS}t") if t.text]
        return "".join(parts).strip()

    for child in body:
        if child.tag == f"{_W_NS}p":
            txt = _p_text(child)
            if txt:
                lines.append(txt)
        elif child.tag == f"{_W_NS}tbl":
            for tr in child.findall(f".//{_W_NS}tr"):
                cell_texts: list[str] = []
                for tc in tr.findall(f"./{_W_NS}tc"):
                    tc_parts = [_p_text(p) for p in tc.findall(f".//{_W_NS}p")]
                    joined = " ".join(part for part in tc_parts if part)
                    if joined:
                        cell_texts.append(joined)
                if cell_texts:
                    lines.append(" | ".join(cell_texts))
    return lines


def _is_block_speaker_header(line: str) -> tuple[bool, str | None, bool]:
    """Detect standalone speaker lines like '旁白 VO' or short character names."""
    clean = line.strip()
    if not clean or len(clean) > 16:
        return False, None, False
    if any(ch in clean for ch in "。！？，、：:()（）[]【】《》「」"):
        return False, None, False
    if clean in _NON_SPEAKER_PREFIXES:
        return False, None, False
    lower = clean.lower()
    if lower in ("旁白", "旁白 vo", "vo", "os", "narrator"):
        return True, "旁白", True
    if " " not in clean and len(clean) <= 6:
        return True, clean, False
    return False, None, False


def parse_script_docx(docx_path: str | Path) -> ScriptV1:
    """Parse a .docx screenplay into a validated ScriptV1 model."""
    path = Path(docx_path)
    paragraphs = _extract_docx_paragraphs(path)

    acts: list[ScriptAct] = []
    current_act: ScriptAct | None = None
    current_scene: ScriptScene | None = None
    act_seq = 0
    scene_seq = 0
    item_seq = 0

    active_block_speaker: str | None = None
    active_block_is_os = False

    def _ensure_act(title: str = "第一幕") -> ScriptAct:
        nonlocal act_seq, current_act, current_scene
        if current_act is None:
            act_seq += 1
            current_act = ScriptAct(act_id=f"A{act_seq}", title=title, scenes=[])
            acts.append(current_act)
            current_scene = None
        return current_act

    def _new_scene(place: str | None = None, time_str: str | None = None) -> ScriptScene:
        nonlocal scene_seq, current_scene, active_block_speaker, active_block_is_os
        act = _ensure_act()
        scene_seq += 1
        scene = ScriptScene(
            scene_id=f"S{act_seq}.{len(act.scenes) + 1}",
            place=place,
            time=time_str,
            items=[],
        )
        act.scenes.append(scene)
        current_scene = scene
        active_block_speaker = None
        active_block_is_os = False
        return scene

    def _ensure_scene() -> ScriptScene:
        if current_scene is None:
            return _new_scene()
        return current_scene

    def _add_item(item_type: str, text: str, speaker: str | None = None) -> None:
        nonlocal item_seq
        clean_text = text.strip()
        if not clean_text:
            return
        scene = _ensure_scene()
        item_seq += 1
        scene.items.append(
            ScriptItem(
                item_id=f"I{item_seq:04d}",
                type=item_type,  # type: ignore[arg-type]
                speaker=speaker,
                text=clean_text,
            )
        )

    for raw_line in paragraphs:
        line = raw_line.strip()
        if not line:
            continue

        # 1. Act heading: 【第一幕：...】 (even if prefixed by "劇本：...")
        act_match = _ACT_RE.search(line)
        if act_match and ("幕" in act_match.group(1) or line.startswith("【")):
            act_seq += 1
            current_act = ScriptAct(
                act_id=f"A{act_seq}",
                title=act_match.group(1).strip(),
                scenes=[],
            )
            acts.append(current_act)
            current_scene = None
            active_block_speaker = None
            active_block_is_os = False
            continue

        # 2. Scene metadata line: 場景：... 時間：... 人物：...
        sc_meta = _SCENE_META_RE.match(line)
        if sc_meta:
            _new_scene(
                place=sc_meta.group("place").strip(),
                time_str=sc_meta.group("time").strip() if sc_meta.group("time") else None,
            )
            continue

        # 3. Block-style scene heading: Scene 0｜序幕：...
        sc_block = _SCENE_BLOCK_RE.match(line)
        if sc_block:
            _new_scene(place=sc_block.group("title").strip())
            continue

        # Skip document title lines like 《片名》 or "核心概念"
        if (line.startswith("《") and line.endswith("》")) or line == "核心概念":
            continue

        # 4. Inline [SFX：...] and [畫面：...] tags (possibly multiple per paragraph)
        tag_matches = list(_BRACKET_TAG_FIXED_RE.finditer(line))
        if tag_matches:
            consumed = _BRACKET_TAG_FIXED_RE.sub("", line).strip()
            for m in tag_matches:
                kind = m.group("kind").strip().lower()
                body = m.group("body").strip()
                item_type = "sfx" if kind == "sfx" else "visual"
                _add_item(item_type, body)
            if consumed:
                _add_item("text", consumed)
            continue

        # 5. (OS): ... or 旁白：...
        os_m = _OS_PREFIX_RE.match(line)
        if os_m:
            active_block_speaker = None
            _add_item("os", os_m.group("body"))
            continue
        nar_m = _NARRATOR_PREFIX_RE.match(line)
        if nar_m:
            active_block_speaker = None
            _add_item("os", nar_m.group("body"))
            continue

        # 6. Dialogue: 角色 (語氣): 台詞
        dlg_m = _DIALOGUE_RE.match(line)
        if dlg_m:
            speaker = dlg_m.group("speaker").strip()
            if speaker not in _NON_SPEAKER_PREFIXES and not speaker.startswith("場景"):
                active_block_speaker = None
                _add_item("dialogue", dlg_m.group("body"), speaker=speaker)
                continue

        # 7. Standalone block speaker header (e.g. "旁白 VO" or "卡菲爾")
        is_hdr, hdr_speaker, hdr_is_os = _is_block_speaker_header(line)
        if is_hdr and current_scene is not None:
            active_block_speaker = hdr_speaker
            active_block_is_os = hdr_is_os
            continue

        # 8. Block body under active speaker, else fallback plain text
        if active_block_speaker is not None:
            if active_block_is_os:
                _add_item("os", line)
            else:
                _add_item("dialogue", line, speaker=active_block_speaker)
        else:
            _add_item("text", line)

    if not acts:
        _ensure_act("第一幕")
        _ensure_scene()

    return ScriptV1(schema="script.v1", acts=acts)


def _tokenize_title(name: str) -> list[str]:
    clean = re.sub(r"[-_]?logo$", "", name, flags=re.IGNORECASE)
    clean = re.sub(r"[-_](?:shorts?|ep\d+|final|v\d+)$", "", clean, flags=re.IGNORECASE)
    parts = re.split(r"[\s\-_｜|:：()（）《》【】]+", clean)
    tokens: list[str] = []
    for part in parts:
        p = part.strip()
        if not p:
            continue
        tokens.append(p.lower())
        # Add 2-char bigrams for CJK title matching
        if len(p) >= 2:
            for idx in range(len(p) - 1):
                tokens.append(p[idx : idx + 2].lower())
    return list(dict.fromkeys(tokens))


def find_candidate_scripts(
    master_path: str | Path,
    roots: Sequence[str | Path] | None = None,
    limit: int = 8,
) -> list[dict[str, Any]]:
    """Search sibling folders and `01 腳本` under roots for matching .docx scripts."""
    master = Path(master_path)
    master_tokens = _tokenize_title(master.stem)

    search_dirs: list[Path] = [master.parent]
    if roots:
        for r in roots:
            rp = Path(r)
            if rp.is_dir():
                search_dirs.append(rp / "01 腳本")
                search_dirs.append(rp)

    seen: set[Path] = set()
    candidates: list[dict[str, Any]] = []
    for base in search_dirs:
        if not base.is_dir():
            continue
        for cand in base.rglob("*.docx"):
            if cand.name.startswith("~$"):
                continue
            resolved = cand.resolve()
            if resolved in seen:
                continue
            seen.add(resolved)

            cand_tokens = set(_tokenize_title(cand.stem))
            parent_tokens = set(_tokenize_title(cand.parent.name))
            all_cand = cand_tokens | parent_tokens
            if not master_tokens or not all_cand:
                score = 0.0
            else:
                overlap = sum(1 for tok in master_tokens if tok in all_cand)
                score = round(overlap / float(len(master_tokens)), 4)
            candidates.append(
                {
                    "path": cand,
                    "name": cand.name,
                    "score": score,
                }
            )

    candidates.sort(key=lambda c: (-float(c["score"]), str(c["name"])))
    return candidates[:limit]
