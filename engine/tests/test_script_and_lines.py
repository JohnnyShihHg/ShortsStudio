"""TDD tests for P1-06: .docx script parser and dual-path longform lines extraction."""

from __future__ import annotations

import subprocess
import time
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

import pytest
from shorts_studio.core.schemas import ScriptV1, parse_schema

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURES_DIR = REPO_ROOT / "engine" / "tests" / "fixtures" / "generated"
FFMPEG_EXE = REPO_ROOT / "vendor" / "ffmpeg" / "ffmpeg.exe"


def _creation_flags() -> int:
    return getattr(subprocess, "CREATE_NO_WINDOW", 0) | 0x00004000


def _make_docx(
    path: Path, paragraphs: list[str], table_rows: list[list[str]] | None = None
) -> Path:
    """Create a minimal valid .docx file using pure stdlib zipfile."""
    w_ns = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    body_parts: list[str] = []
    for p_text in paragraphs:
        body_parts.append(f"<w:p><w:r><w:t>{escape(p_text)}</w:t></w:r></w:p>")
    if table_rows:
        rows_xml = []
        for row in table_rows:
            cells_xml = "".join(
                f"<w:tc><w:p><w:r><w:t>{escape(cell)}</w:t></w:r></w:p></w:tc>" for cell in row
            )
            rows_xml.append(f"<w:tr>{cells_xml}</w:tr>")
        body_parts.append(f"<w:tbl>{''.join(rows_xml)}</w:tbl>")

    doc_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:document xmlns:w="{w_ns}"><w:body>{"".join(body_parts)}</w:body></w:document>'
    )
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" '
        'ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        "</Types>"
    )
    rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="word/document.xml"/>'
        "</Relationships>"
    )

    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("_rels/.rels", rels)
        zf.writestr("word/document.xml", doc_xml)
    return path


def test_parse_screenplay_docx_into_script_v1(tmp_path: Path) -> None:
    from shorts_studio.media.script_docx import parse_script_docx

    docx_path = _make_docx(
        tmp_path / "story_screenplay.docx",
        [
            "劇本：霧夜驛站【第一幕：深夜月台】",
            "場景：舊驛站月台 時間：深夜 23:45 人物：旅人",
            "[SFX：遠處傳來火車汽笛聲] [畫面：濃霧中一盞紙燈籠在風裡晃動。]",
            "(OS): 如果有一天，末班車停在你面前。",
            "旅人 (驚訝，壓低聲音): 奇怪，這班車不是早就停駛了嗎？",
            "[畫面特寫：懷錶指針突然逆轉。]",
            "這是一段無法分類的補充筆記。",
            "【第二幕：指路人】",
            "場景：產業道路 時間：凌晨 00:30",
            "（OS）：我這才發現，月台盡頭站著一個人影。",
        ],
    )

    script = parse_script_docx(docx_path)
    assert isinstance(script, ScriptV1)
    parse_schema(script.model_dump(by_alias=True, exclude_none=True), "script", 1)

    assert len(script.acts) == 2
    assert script.acts[0].title == "第一幕：深夜月台"
    assert len(script.acts[0].scenes) == 1
    scene1 = script.acts[0].scenes[0]
    assert scene1.place == "舊驛站月台"
    assert scene1.time == "深夜 23:45"

    types = [it.type for it in scene1.items]
    assert types == ["sfx", "visual", "os", "dialogue", "visual", "text"]
    assert scene1.items[0].text == "遠處傳來火車汽笛聲"
    assert scene1.items[1].text == "濃霧中一盞紙燈籠在風裡晃動。"
    assert scene1.items[2].text == "如果有一天，末班車停在你面前。"
    assert scene1.items[3].speaker == "旅人"
    assert scene1.items[3].text == "奇怪，這班車不是早就停駛了嗎？"
    assert scene1.items[4].text == "懷錶指針突然逆轉。"
    assert scene1.items[5].text == "這是一段無法分類的補充筆記。"

    assert script.acts[1].title == "第二幕：指路人"
    assert script.acts[1].scenes[0].items[0].type == "os"


def test_parse_scene_block_vo_docx_format(tmp_path: Path) -> None:
    from shorts_studio.media.script_docx import parse_script_docx

    docx_path = _make_docx(
        tmp_path / "block_vo.docx",
        [
            "《天秤測試篇》",
            "Scene 0｜序幕：古老傳說",
            "旁白 VO",
            "三千年前，人們相信審判決定去向。",
            "沒有人能對自己的心說謊。",
            "Scene 1｜甦醒",
            "旅人",
            "這裡不是我的房間。",
        ],
    )

    script = parse_script_docx(docx_path)
    parse_schema(script.model_dump(by_alias=True, exclude_none=True), "script", 1)
    scenes = [sc for act in script.acts for sc in act.scenes]
    assert len(scenes) == 2
    assert scenes[0].items[0].type == "os"
    assert "三千年前" in scenes[0].items[0].text
    assert scenes[1].items[0].type == "dialogue"
    assert scenes[1].items[0].speaker == "旅人"
    assert scenes[1].items[0].text == "這裡不是我的房間。"


def test_find_candidate_scripts_ranks_matching_docx(tmp_path: Path) -> None:
    from shorts_studio.media.script_docx import find_candidate_scripts

    share_root = tmp_path / "share"
    master_dir = share_root / "YT影片-排播"
    master_dir.mkdir(parents=True)
    master = master_dir / "外送員的高額小費-LOGO.mp4"
    master.write_bytes(b"stub")

    script_dir = share_root / "01 腳本" / "第5期" / "1215-外送鬼訂單AI"
    match_docx = _make_docx(
        script_dir / "外送員的高額小費.docx", ["【第一幕：開端】", "(OS): 測試。"]
    )
    other_docx = _make_docx(
        share_root / "01 腳本" / "第5期" / "別的故事.docx", ["【第一幕：無關】", "(OS): 無關。"]
    )

    candidates = find_candidate_scripts(master, roots=[share_root])
    assert candidates
    assert candidates[0]["path"] == match_docx
    assert all(c["path"] != other_docx or candidates[0]["score"] > c["score"] for c in candidates)


def test_extract_longform_lines_path_a_srt_and_ass(tmp_path: Path) -> None:
    from shorts_studio.media.lines import extract_longform_lines

    master_mp4 = FIXTURES_DIR / "master_16x9.mp4"
    if not master_mp4.is_file():
        pytest.skip("Synthetic master_16x9.mp4 not generated")

    srt_path = tmp_path / "master.srt"
    srt_path.write_text(
        "1\n00:00:00,200 --> 00:00:02,800\n第一段旁白台詞\n\n"
        "2\n00:00:03,200 --> 00:00:05,800\n第二段旁白台詞\n",
        encoding="utf-8",
    )
    proj_dir = tmp_path / "proj_srt"
    proj_dir.mkdir()

    t0 = time.perf_counter()
    res = extract_longform_lines(master_mp4, proj_dir, srt_path=srt_path)
    elapsed = time.perf_counter() - t0

    assert elapsed < 2.0
    assert res["source"] == "srt"
    assert len(res["lines"]) == 2
    assert res["lines"][0]["start_ms"] == 200
    assert res["lines"][0]["end_ms"] == 2800
    assert 0.75 <= res["burned_sub_box"]["y"] <= 0.85
    assert (proj_dir / "index" / "lines.json").is_file()

    # Also test ASS subtitle parsing
    ass_path = tmp_path / "master.ass"
    ass_path.write_text(
        "[Script Info]\nTitle: test\n\n[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
        "Dialogue: 0,0:00:01.50,0:00:04.25,Default,,0,0,0,,{\\fad(100,100)}第一句ASS台詞\\N換行\n",
        encoding="utf-8",
    )
    proj_ass = tmp_path / "proj_ass"
    proj_ass.mkdir()
    res_ass = extract_longform_lines(master_mp4, proj_ass, srt_path=ass_path)
    assert res_ass["source"] == "srt"
    assert len(res_ass["lines"]) == 1
    assert res_ass["lines"][0]["start_ms"] == 1500
    assert res_ass["lines"][0]["end_ms"] == 4250
    assert res_ass["lines"][0]["text"] == "第一句ASS台詞 換行"


def test_extract_longform_lines_path_b_filters_script_and_unloads_onnx(tmp_path: Path) -> None:
    from shorts_studio.media.lines import extract_longform_lines, filter_spoken_script_lines
    from shorts_studio.media.script_docx import parse_script_docx
    from shorts_studio.vendor.autosub.asr_engine import _RECOGNIZER_CACHE

    zh_wav = FIXTURES_DIR / "voiceover_60s_zh.wav"
    if not zh_wav.is_file():
        pytest.skip("Synthetic voiceover_60s_zh.wav not generated")

    docx_path = _make_docx(
        tmp_path / "spoken_test.docx",
        [
            "【第一幕：深夜】",
            "場景：舊驛站 時間：23:45",
            "[畫面：月台濃霧瀰漫。]",
            "[SFX：遠方火車震動聲]",
            "(OS): 如果有一天，你在深夜的舊驛站等最後一班車。",
            "旁白 (低語): 月台上的時鐘明明停在十一點四十五分，",
            "旅人: 遠方的鐵軌卻傳來輕微的震動聲。",
            "旅人: 你以為是末班車終於進站，",
        ],
    )
    script = parse_script_docx(docx_path)
    spoken = filter_spoken_script_lines(script)
    assert len(spoken) == 4
    assert all(entry["type"] in ("dialogue", "os") for entry in spoken)
    assert spoken[1]["text"] == "月台上的時鐘明明停在十一點四十五分，"

    # Build a short 15s 16:9 video with burned subtitle strip + Chinese speech
    synth_video = tmp_path / "synth_master.mp4"
    filter_complex = (
        "color=c=0x1e293b:s=960x540:r=15:d=15,"
        "drawbox=x=0:y=432:w=960:h=64:color=black@0.8:t=fill,"
        "drawbox=x=180:y=450:w=600:h=18:color=white@0.95:t=fill:enable='between(t,0.2,4.3)',"
        "drawbox=x=150:y=450:w=660:h=18:color=white@0.95:t=fill:enable='between(t,5.0,8.7)',"
        "drawbox=x=220:y=450:w=520:h=18:color=white@0.95:t=fill:enable='between(t,8.8,11.8)',"
        "format=yuv420p[vout]"
    )
    subprocess.run(
        [
            str(FFMPEG_EXE),
            "-y",
            "-loglevel",
            "error",
            "-threads",
            "2",
            "-filter_complex",
            filter_complex,
            "-t",
            "15",
            "-i",
            str(zh_wav),
            "-map",
            "[vout]",
            "-map",
            "0:a",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-c:a",
            "aac",
            "-shortest",
            str(synth_video),
        ],
        check=True,
        creationflags=_creation_flags(),
    )

    proj_dir = tmp_path / "proj_asr"
    proj_dir.mkdir()
    res = extract_longform_lines(synth_video, proj_dir, script=script, chunk_max_s=120)

    assert res["source"] == "asr"
    assert res["threads_used"] <= 4
    assert len(_RECOGNIZER_CACHE) == 0
    assert (proj_dir / "index" / "lines.json").is_file()

    accurate = [ln for ln in res["lines"] if ln["status"] == "accurate"]
    assert len(accurate) >= 3
    assert accurate[0]["item_id"] == spoken[0]["item_id"]
    assert abs(accurate[0]["start_ms"] - 230) <= 300
