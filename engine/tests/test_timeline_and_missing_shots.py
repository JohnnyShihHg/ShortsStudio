"""TDD tests for P1-10: Deterministic build_timeline, pacing, missing-shot pack, external import."""

from __future__ import annotations

import time
from pathlib import Path

import pytest
from PIL import Image
from shorts_studio.core.schemas import (
    AlignedLine,
    AlignmentInfo,
    AssetRequest,
    MediaAsset,
    NarrationBeat,
    NarrationLine,
    NarrationV1,
    SourceSpan,
    TimelineV1,
    VoiceoverAudio,
    VoiceoverBasedOn,
    VoiceoverV1,
    parse_schema,
)
from shorts_studio.media.scenes import init_shots_db, save_shots

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURES_DIR = REPO_ROOT / "engine" / "tests" / "fixtures" / "generated"


def _seed_shots_db(db_path: Path) -> None:
    init_shots_db(db_path)
    save_shots(
        db_path,
        [
            {
                "shot_id": "sh_001",
                "asset_id": "m1",
                "start_ms": 0,
                "end_ms": 3000,
                "description": "深夜月台霧中紙燈籠搖晃",
                "script_items": ["I01"],
                "tags": {"framing": "closeup", "emotion": "horror", "subject": "object"},
                "subjects": [{"label": "lantern", "x": 0.14, "y": 0.2, "w": 0.14, "h": 0.45}],
                "crop_suggestion": {"layout": "fill", "cx": 0.21, "cy": 0.5, "zoom": 1.0},
                "burned_sub": {"y": 0.8, "h": 0.12},
                "style": "anime",
                "motion": "static",
            },
            {
                "shot_id": "sh_002",
                "asset_id": "m1",
                "start_ms": 3000,
                "end_ms": 6000,
                "description": "主角驚訝看著手機螢幕",
                "script_items": ["I02"],
                "tags": {"framing": "medium", "emotion": "tense", "subject": "single"},
                "subjects": [{"label": "person", "x": 0.42, "y": 0.18, "w": 0.16, "h": 0.5}],
                "crop_suggestion": {"layout": "fill", "cx": 0.5, "cy": 0.5, "zoom": 1.0},
                "burned_sub": {"y": 0.8, "h": 0.12},
                "style": "anime",
                "motion": "static",
            },
            {
                "shot_id": "sh_003",
                "asset_id": "m1",
                "start_ms": 9000,
                "end_ms": 12000,
                "description": "兩人在月台對峙",
                "script_items": ["I03"],
                "tags": {"framing": "wide", "emotion": "tense", "subject": "two_person"},
                "subjects": [{"label": "duo", "x": 0.2, "y": 0.22, "w": 0.58, "h": 0.44}],
                "crop_suggestion": {
                    "layout": "fit_blur",
                    "cx": 0.49,
                    "cy": 0.5,
                    "zoom": 1.0,
                    "fit_zoom": 2.0,
                },
                "burned_sub": {"y": 0.8, "h": 0.12},
                "style": "anime",
                "motion": "static",
            },
            {
                "shot_id": "sh_004",
                "asset_id": "m1",
                "start_ms": 12000,
                "end_ms": 15000,
                "description": "空蕩鐵軌特寫",
                "script_items": ["I04"],
                "tags": {"framing": "closeup", "emotion": "calm", "subject": "environment"},
                "subjects": [{"label": "track", "x": 0.38, "y": 0.2, "w": 0.24, "h": 0.5}],
                "crop_suggestion": {"layout": "fill", "cx": 0.5, "cy": 0.5, "zoom": 1.0},
                "burned_sub": {"y": 0.8, "h": 0.12},
                "style": "anime",
                "motion": "push",
            },
        ],
    )


def test_build_timeline_mode_b_deterministic_and_set_pacing(tmp_path: Path) -> None:
    from shorts_studio.stages.arrange import build_timeline, set_pacing

    proj_dir = tmp_path / "proj_b"
    proj_dir.mkdir()
    _seed_shots_db(proj_dir / "index" / "shots.sqlite")

    bgm_file = proj_dir / "audio" / "bgm.mp3"
    bgm_file.parent.mkdir(parents=True, exist_ok=True)
    bgm_file.write_bytes(b"stub_bgm")

    narration = NarrationV1(
        schema="narration.v1",
        mode="rewrite_narration",
        based_on={"script": "script/v1"},
        voice="first_person",
        beats=[
            NarrationBeat(
                beat_id="b1",
                role="hook",
                lines=[
                    NarrationLine(line_id="n01", text="深夜月台起霧了"),
                    NarrationLine(line_id="n02", text="紙燈籠在晃動"),
                ],
                picture_hint="霧中紙燈籠搖晃",
                script_items=["I01"],
            ),
            NarrationBeat(
                beat_id="b2",
                role="setup",
                lines=[
                    NarrationLine(line_id="n03", text="兩人在月台對峙"),
                ],
                picture_hint="兩人在月台對峙",
                script_items=["I03"],
            ),
        ],
        estimated_ms=6000,
    )
    voiceover = VoiceoverV1(
        schema="voiceover.v1",
        mode="rewrite_narration",
        based_on=VoiceoverBasedOn(narration="narration/v1"),
        audio=VoiceoverAudio(
            root="project", path="audio/narration_v1.wav", duration_ms=6000, source="import"
        ),
        alignment=AlignmentInfo(
            engine="sherpa-onnx/paraformer-zh",
            lines=[
                AlignedLine(line_id="n01", start_ms=0, end_ms=1400, score=0.95),
                AlignedLine(line_id="n02", start_ms=1400, end_ms=3000, score=0.94),
                AlignedLine(line_id="n03", start_ms=3000, end_ms=6000, score=0.96),
            ],
        ),
        mismatches=[],
    )

    t0 = time.perf_counter()
    tl, requests = build_timeline(
        project_dir=proj_dir,
        narration=narration,
        voiceover=voiceover,
        bgm_rel_path="audio/bgm.mp3",
        pacing="standard",
    )
    elapsed = time.perf_counter() - t0

    assert elapsed < 1.0
    assert isinstance(tl, TimelineV1)
    parse_schema(tl.model_dump(by_alias=True, exclude_none=True), "timeline", 1)
    assert requests == []
    assert len(tl.tracks.V1) == 2
    assert tl.tracks.V1[0].crop.mode == "shots"
    assert tl.tracks.V1[0].crop.shots is not None
    assert tl.tracks.V1[0].crop.shots[0].in_ms == tl.tracks.V1[0].src.in_ms
    assert tl.tracks.V1[0].crop.shots[-1].out_ms == tl.tracks.V1[0].src.out_ms
    assert len(tl.tracks.V1[0].candidates) >= 1
    assert tl.tracks.V1[1].layout == "fit_blur"

    # Mode B audio routing
    assert len(tl.tracks.A1) == 1
    assert len(tl.tracks.A2) == 1
    assert tl.tracks.A2[0].fade_out_ms == 1500

    # Lock clip v01 and verify set_pacing preserves locked clip
    tl.tracks.V1[0].locked = True
    orig_v01 = tl.tracks.V1[0].model_copy(deep=True)
    tl_fast = set_pacing(tl, pacing="fast", project_dir=proj_dir)
    assert tl_fast.tracks.V1[0].src == orig_v01.src
    assert tl_fast.tracks.V1[0].locked is True


def test_build_timeline_mode_a_sequential_audio_and_no_bgm(tmp_path: Path) -> None:
    from shorts_studio.stages.arrange import build_timeline
    from shorts_studio.stages.voice import prepare_original_voice_timeline

    proj_dir = tmp_path / "proj_a"
    proj_dir.mkdir()
    _seed_shots_db(proj_dir / "index" / "shots.sqlite")

    narration = NarrationV1(
        schema="narration.v1",
        mode="condense_original",
        based_on={"script": "script/v1"},
        voice="narrator",
        beats=[
            NarrationBeat(
                beat_id="b1",
                role="hook",
                lines=[
                    NarrationLine(
                        line_id="n01",
                        text="紙燈籠在濃霧中晃動",
                        source_span=SourceSpan(asset_id="m1", start_ms=0, end_ms=2500),
                    )
                ],
                script_items=["I01"],
            ),
            NarrationBeat(
                beat_id="b2",
                role="cliffhanger",
                lines=[
                    NarrationLine(
                        line_id="n02",
                        text="兩人在月台對峙",
                        source_span=SourceSpan(asset_id="m1", start_ms=9000, end_ms=11800),
                    )
                ],
                script_items=["I03"],
            ),
        ],
        estimated_ms=5300,
    )
    vo, _ = prepare_original_voice_timeline(narration)
    tl, _reqs = build_timeline(project_dir=proj_dir, narration=narration, voiceover=vo)
    parse_schema(tl.model_dump(by_alias=True, exclude_none=True), "timeline", 1)

    # Mode A: A1 holds sequential MediaRangeSrc clips matching V1; A2 empty by default
    assert len(tl.tracks.A1) == 2
    assert tl.tracks.A1[0].src.in_ms == 0  # type: ignore[union-attr]
    assert tl.tracks.A1[1].src.in_ms == 9000  # type: ignore[union-attr]
    assert tl.tracks.A1[1].at_ms == 2500
    assert tl.tracks.A2 == []


def test_missing_shot_rule_and_generate_missing_shot_pack(tmp_path: Path) -> None:
    from shorts_studio.stages.arrange import build_timeline

    master_mp4 = FIXTURES_DIR / "master_16x9.mp4"
    if not master_mp4.is_file():
        pytest.skip("Synthetic master_16x9.mp4 not generated")

    proj_dir = tmp_path / "proj_missing"
    proj_dir.mkdir()
    _seed_shots_db(proj_dir / "index" / "shots.sqlite")

    narration = NarrationV1(
        schema="narration.v1",
        mode="rewrite_narration",
        based_on={"script": "script/v1"},
        voice="first_person",
        beats=[
            NarrationBeat(
                beat_id="b1",
                role="hook",
                lines=[NarrationLine(line_id="n01", text="紙燈籠在濃霧中晃動")],
                picture_hint="紙燈籠",
                script_items=["I01"],
            ),
            NarrationBeat(
                beat_id="b2",
                role="cliffhanger",
                lines=[NarrationLine(line_id="n02", text="外星飛船降落在金字塔頂端")],
                picture_hint="外星飛船降落在沙漠金字塔頂端發光",
                script_items=["I999"],
            ),
        ],
        estimated_ms=6000,
    )
    voiceover = VoiceoverV1(
        schema="voiceover.v1",
        mode="rewrite_narration",
        based_on=VoiceoverBasedOn(narration="narration/v1"),
        audio=VoiceoverAudio(
            root="project", path="audio/narration_v1.wav", duration_ms=6000, source="import"
        ),
        alignment=AlignmentInfo(
            engine="sherpa-onnx/paraformer-zh",
            lines=[
                AlignedLine(line_id="n01", start_ms=0, end_ms=2800, score=0.95),
                AlignedLine(line_id="n02", start_ms=2800, end_ms=6000, score=0.95),
            ],
        ),
        mismatches=[],
    )

    tl, requests = build_timeline(
        project_dir=proj_dir,
        narration=narration,
        voiceover=voiceover,
        source_video_path=master_mp4,
    )

    assert len(requests) == 1
    req = requests[0]
    assert isinstance(req, AssetRequest)
    assert req.beat_id == "b2"
    assert req.status == "open"
    assert len(req.reference_frames) >= 2
    for rel_ref in req.reference_frames:
        assert rel_ref.startswith(f"exports/missing_shots/{req.request_id}/")
        assert (proj_dir / rel_ref).is_file()
    assert req.suggested_prompt is not None
    assert req.suggested_prompt.image_prompt
    assert req.suggested_prompt.veo_lite_prompt
    assert (
        "Veo 3.1-Lite" in req.suggested_prompt.veo_lite_prompt
        or "9:16" in req.suggested_prompt.image_prompt
    )
    assert any("missing_shot" in (c.reason or "") for c in tl.tracks.V1)


def test_external_importer_still_and_9x16_video(tmp_path: Path) -> None:
    from shorts_studio.media.importers.external import import_external_assets

    proj_dir = tmp_path / "proj_ext"
    proj_dir.mkdir()
    still_src = tmp_path / "flow_still.png"
    Image.new("RGB", (1080, 1920), (40, 20, 60)).save(still_src)

    assets, v2_clips = import_external_assets(
        paths=[still_src],
        project_dir=proj_dir,
        origin="ai_generated",
        request_id="req_b2",
        tool="google_flow_veo_lite",
        prompt="Slow push in",
        duration_ms=4000,
        at_ms=2800,
    )

    assert len(assets) == 1
    asset = assets[0]
    assert isinstance(asset, MediaAsset)
    assert asset.kind == "still"
    assert asset.origin == "ai_generated"
    assert asset.provenance is not None and asset.provenance.request_id == "req_b2"
    assert (proj_dir / asset.path).is_file()

    assert len(v2_clips) == 1
    clip = v2_clips[0]
    assert clip.fx.sub_blur == "off"
    assert clip.crop.mode == "keyframes"
    assert clip.crop.keys is not None and len(clip.crop.keys) == 2
    assert clip.crop.keys[1].zoom > clip.crop.keys[0].zoom


def test_build_timeline_mode_a_locked_clip_preserves_a1_audio_and_cursor(tmp_path: Path) -> None:
    from shorts_studio.core.schemas import (
        CanvasFormat,
        CropShot,
        CropSpec,
        MediaRangeSrc,
        TimelineTracks,
        TimelineUiState,
        VideoClip,
        VideoFx,
    )
    from shorts_studio.stages.arrange import build_timeline
    from shorts_studio.stages.voice import prepare_original_voice_timeline

    proj_dir = tmp_path / "proj_a_locked"
    proj_dir.mkdir()
    _seed_shots_db(proj_dir / "index" / "shots.sqlite")

    narration = NarrationV1(
        schema="narration.v1",
        mode="condense_original",
        based_on={"script": "script/v1"},
        voice="narrator",
        beats=[
            NarrationBeat(
                beat_id="b1",
                role="hook",
                locked=True,
                lines=[
                    NarrationLine(
                        line_id="n01",
                        text="紙燈籠在濃霧中晃動",
                        source_span=SourceSpan(asset_id="m1", start_ms=0, end_ms=2500),
                    )
                ],
                script_items=["I01"],
            ),
            NarrationBeat(
                beat_id="b2",
                role="cliffhanger",
                lines=[
                    NarrationLine(
                        line_id="n02",
                        text="兩人在月台對峙",
                        source_span=SourceSpan(asset_id="m1", start_ms=9000, end_ms=11800),
                    )
                ],
                script_items=["I03"],
            ),
        ],
        estimated_ms=5300,
    )
    vo, _ = prepare_original_voice_timeline(narration)

    # User locked b1 and trimmed its range to [200, 1800] (duration 1600ms)
    existing_tl = TimelineV1(
        schema="timeline.v1",
        version=1,
        based_on={"narration": "narration/v1"},
        format=CanvasFormat(width=1080, height=1920, fps=30),
        tracks=TimelineTracks(
            V1=[
                VideoClip(
                    clip_id="v01_custom",
                    beat_id="b1",
                    covers=["n01"],
                    src=MediaRangeSrc(asset_id="m1", in_ms=200, out_ms=1800),
                    layout="fill",
                    crop=CropSpec(
                        mode="shots",
                        shots=[
                            CropShot(
                                shot_id="sh_001",
                                in_ms=200,
                                out_ms=1800,
                                layout="fill",
                                cx=0.5,
                                cy=0.5,
                                zoom=1.0,
                            )
                        ],
                    ),
                    fx=VideoFx(sub_blur="auto"),
                    locked=True,
                    by="user",
                )
            ],
            V2=[],
            A1=[],
            A2=[],
            A3=[],
            T=[],
        ),
        ui=TimelineUiState(selected=[], playhead_ms=0),
    )

    tl, _reqs = build_timeline(
        project_dir=proj_dir,
        narration=narration,
        voiceover=vo,
        existing_timeline=existing_tl,
    )
    assert len(tl.tracks.V1) == 2
    assert tl.tracks.V1[0].clip_id == "v01_custom"
    assert len(tl.tracks.A1) == 2
    assert tl.tracks.A1[0].src.asset_id == "m1"  # type: ignore[union-attr]
    assert tl.tracks.A1[0].src.in_ms == 200  # type: ignore[union-attr]
    assert tl.tracks.A1[0].src.out_ms == 1800  # type: ignore[union-attr]
    assert tl.tracks.A1[0].at_ms == 0
    assert tl.tracks.A1[1].src.in_ms == 9000  # type: ignore[union-attr]
    assert tl.tracks.A1[1].at_ms == 1600
