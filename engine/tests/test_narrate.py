"""TDD tests for P1-07: Dual-mode narration (condense_original & rewrite_narration)."""

from __future__ import annotations

from shorts_studio.core.schemas import (
    NarrationBeat,
    NarrationLine,
    NarrationV1,
    ScriptAct,
    ScriptItem,
    ScriptScene,
    ScriptV1,
    parse_schema,
)


def _sample_script_and_lines(num_lines: int = 12, line_dur_ms: int = 5000) -> tuple[ScriptV1, dict]:
    items: list[ScriptItem] = []
    lines_json: list[dict] = []
    cur_ms = 500
    for idx in range(num_lines):
        item_id = f"I{idx + 1:04d}"
        if idx == num_lines - 1:
            txt = "真相終於揭曉，一切只是誤會，大家平安回家。"
        elif idx == 0:
            txt = "如果有一天，你半夜收到一張沒有地址的訂單？"
        elif idx == num_lines - 2:
            txt = "車燈照到的瞬間，草叢裡有東西猛然轉身！"
        else:
            txt = f"第{idx + 1}段關鍵線索讓氣氛越來越詭異。"

        items.append(
            ScriptItem(
                item_id=item_id,
                type="os" if idx % 2 == 0 else "dialogue",
                speaker=None if idx % 2 == 0 else "主角",
                text=txt,
            )
        )
        lines_json.append(
            {
                "line_id": f"L{idx + 1:04d}",
                "item_id": item_id,
                "start_ms": cur_ms,
                "end_ms": cur_ms + line_dur_ms,
                "text": txt,
                "status": "accurate",
            }
        )
        cur_ms += line_dur_ms + 300

    script = ScriptV1(
        schema="script.v1",
        acts=[
            ScriptAct(
                act_id="A1",
                title="第一幕",
                scenes=[
                    ScriptScene(
                        scene_id="S1.1",
                        place="夜路",
                        time="深夜",
                        items=items,
                    )
                ],
            )
        ],
    )
    return script, {"source": "srt", "lines": lines_json}


def test_condense_original_populates_source_span_and_avoids_ending_spoiler() -> None:
    from shorts_studio.stages.narrate import extract_condense_narration

    script, lines_data = _sample_script_and_lines(num_lines=14, line_dur_ms=5200)
    narration = extract_condense_narration(
        script=script,
        lines_data=lines_data,
        asset_id="m1",
        target_ms=55000,
        max_ms=180000,
    )

    assert isinstance(narration, NarrationV1)
    parse_schema(narration.model_dump(by_alias=True, exclude_none=True), "narration", 1)
    assert narration.mode == "condense_original"
    assert 40000 <= narration.estimated_ms <= 70000
    assert narration.split_suggestion is None

    all_lines = [ln for b in narration.beats for ln in b.lines]
    assert len(all_lines) >= 6
    for ln in all_lines:
        assert ln.source_span is not None
        assert ln.source_span.asset_id == "m1"
        assert ln.source_span.end_ms > ln.source_span.start_ms

    # Ending spoiler line must NOT be included
    assert all("大家平安回家" not in ln.text for ln in all_lines)
    assert narration.beats[0].role == "hook"
    assert narration.beats[-1].role == "cliffhanger"


def test_condense_original_triggers_ep2_split_suggestion_over_180s() -> None:
    from shorts_studio.stages.narrate import extract_condense_narration

    # 30 lines * 8000ms = 240s > 180s max_ms
    script, lines_data = _sample_script_and_lines(num_lines=30, line_dur_ms=8000)
    narration = extract_condense_narration(
        script=script,
        lines_data=lines_data,
        asset_id="m1",
        target_ms=180000,
        max_ms=180000,
    )

    assert narration.estimated_ms <= 180000
    assert narration.split_suggestion is not None
    assert narration.split_suggestion.recommended is True
    assert narration.split_suggestion.ep1_end_beat_id is not None
    assert (narration.split_suggestion.estimated_ep2_ms or 0) > 0


def test_export_narration_text_subtitle_lines_and_minimax_tts_paragraphs() -> None:
    from shorts_studio.stages.narrate import estimate_narration_duration, export_narration_text

    narration = NarrationV1(
        schema="narration.v1",
        mode="rewrite_narration",
        based_on={"script": "script/v1"},
        target_ms=55000,
        max_ms=180000,
        voice="first_person",
        beats=[
            NarrationBeat(
                beat_id="b1",
                role="hook",
                lines=[
                    NarrationLine(line_id="n01", text="如果有一天"),
                    NarrationLine(line_id="n02", text="末班車停下", caption_text="末班車突然停下"),
                    NarrationLine(line_id="n03", text="你敢上車嗎？"),
                ],
            ),
            NarrationBeat(
                beat_id="b2",
                role="cliffhanger",
                lines=[
                    NarrationLine(line_id="n04", text="燈籠亮起"),
                    NarrationLine(line_id="n05", text="裡面沒有人"),
                ],
                hold_ms=2500,
            ),
        ],
        estimated_ms=12000,
    )

    sub_txt = export_narration_text(narration, mode="subtitle_lines")
    assert sub_txt.splitlines() == [
        "如果有一天",
        "末班車突然停下",
        "你敢上車嗎？",
        "燈籠亮起",
        "裡面沒有人",
    ]

    tts_txt = export_narration_text(narration, mode="tts_paragraphs")
    tts_paras = [p for p in tts_txt.splitlines() if p.strip()]
    assert len(tts_paras) == 2
    assert tts_paras[0] == "如果有一天，末班車突然停下，你敢上車嗎？"
    assert tts_paras[1] == "燈籠亮起，裡面沒有人。"

    est_ms = estimate_narration_duration(narration)
    assert est_ms > 5000


def test_narration_red_pen_proposal_helpers() -> None:
    from shorts_studio.stages.narrate import (
        apply_narration_proposal,
        resolve_narration_proposal,
    )

    base = NarrationV1(
        schema="narration.v1",
        mode="rewrite_narration",
        based_on={"script": "script/v1"},
        voice="first_person",
        beats=[
            NarrationBeat(
                beat_id="b1",
                role="hook",
                lines=[NarrationLine(line_id="n01", text="那天晚上很安靜")],
            )
        ],
        estimated_ms=3000,
    )
    proposed = apply_narration_proposal(
        base,
        target_id="n01",
        proposal_text="那天深夜靜得嚇人",
        reason="加強懸疑張力",
    )
    assert proposed.beats[0].lines[0].proposal is not None
    assert proposed.beats[0].lines[0].text == "那天晚上很安靜"

    accepted = resolve_narration_proposal(proposed, target_id="n01", accept=True)
    assert accepted.beats[0].lines[0].text == "那天深夜靜得嚇人"
    assert accepted.beats[0].lines[0].proposal is None

    rejected = resolve_narration_proposal(proposed, target_id="n01", accept=False)
    assert rejected.beats[0].lines[0].text == "那天晚上很安靜"
    assert rejected.beats[0].lines[0].proposal is None


def test_condense_original_splits_long_dialogue_into_short_subtitle_cues() -> None:
    from shorts_studio.stages.narrate import extract_condense_narration

    long_para = (
        "在中國歷史長河中，有些名字承受了千年的誤解，這句出自清代小說的俗語，"
        "讓將軍被死死釘在平庸無能的刻板印象上，後人多半以為他只是後期人才凋零時靠熬資歷上位。"
    )
    items = [
        ScriptItem(item_id="I0001", type="os", speaker=None, text=long_para),
        ScriptItem(
            item_id="I0002",
            type="os",
            speaker=None,
            text="但歷史的真相更為驚心動魄，真實的他絕非草莽武夫。",
        ),
        ScriptItem(
            item_id="I0003",
            type="os",
            speaker=None,
            text="他即將展開一場歷史上最不可思議的孤膽逃亡！",
        ),
        ScriptItem(
            item_id="I0004", type="os", speaker=None, text="多年後一切只是誤會，大家平安回家。"
        ),
    ]
    lines_json = [
        {
            "line_id": "L0001",
            "item_id": "I0001",
            "start_ms": 500,
            "end_ms": 15500,
            "text": long_para,
            "status": "accurate",
        },
        {
            "line_id": "L0002",
            "item_id": "I0002",
            "start_ms": 16000,
            "end_ms": 22000,
            "text": items[1].text,
            "status": "accurate",
        },
        {
            "line_id": "L0003",
            "item_id": "I0003",
            "start_ms": 22500,
            "end_ms": 28500,
            "text": items[2].text,
            "status": "accurate",
        },
        {
            "line_id": "L0004",
            "item_id": "I0004",
            "start_ms": 29000,
            "end_ms": 34000,
            "text": items[3].text,
            "status": "accurate",
        },
    ]
    script = ScriptV1(
        schema="script.v1",
        acts=[
            ScriptAct(
                act_id="A1",
                title="第一幕",
                scenes=[ScriptScene(scene_id="S1.1", place="戰場", time="夜", items=items)],
            )
        ],
    )
    narration = extract_condense_narration(
        script=script,
        lines_data={"source": "asr", "lines": lines_json},
        asset_id="m1",
        target_ms=55000,
        max_ms=180000,
    )
    all_lines = [ln for b in narration.beats for ln in b.lines]
    assert len(all_lines) >= 6
    for ln in all_lines:
        assert len(ln.text) <= 14, f"Mode A line too long ({len(ln.text)} chars): {ln.text!r}"
        assert ln.source_span is not None
        assert ln.source_span.end_ms > ln.source_span.start_ms
        assert ln.source_span.end_ms - ln.source_span.start_ms >= 300

    # Verify split segments for I0001 cover [500, 15500] continuously
    first_group = [
        ln
        for ln in all_lines
        if ln.source_span and ln.source_span.start_ms >= 500 and ln.source_span.end_ms <= 15500
    ]
    assert len(first_group) >= 4
    assert first_group[0].source_span is not None and first_group[0].source_span.start_ms == 500
    assert first_group[-1].source_span is not None and first_group[-1].source_span.end_ms == 15500
    for idx in range(1, len(first_group)):
        prev_sp = first_group[idx - 1].source_span
        cur_sp = first_group[idx].source_span
        assert prev_sp is not None and cur_sp is not None
        assert cur_sp.start_ms == prev_sp.end_ms
