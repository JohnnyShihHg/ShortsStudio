"""TDD tests for P1-12: CapCut Free 6.0-10.0 exporter, SRT, 9:16 render, QC, and tools."""

from __future__ import annotations

import importlib.util
import json
import subprocess
from pathlib import Path
from typing import Any

import pytest
from PIL import Image
from shorts_studio.core.schemas import (
    AlignedLine,
    AlignmentInfo,
    AudioClip,
    BlurBox,
    CanvasFormat,
    CaptionTrackRef,
    CropShot,
    CropSpec,
    MediaRangeSrc,
    NarrationBeat,
    NarrationLine,
    NarrationV1,
    RootRef,
    SourceSpan,
    TimelineTracks,
    TimelineUiState,
    TimelineV1,
    VideoClip,
    VideoFx,
    VoiceoverAudio,
    VoiceoverAudioRef,
    VoiceoverBasedOn,
    VoiceoverV1,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURES_DIR = REPO_ROOT / "engine" / "tests" / "fixtures" / "generated"
TEMPLATE_DIR = REPO_ROOT / "templates" / "capcut" / "cc-9.9"
FFMPEG_EXE = REPO_ROOT / "vendor" / "ffmpeg" / "ffmpeg.exe"


def _load_capcut_parser() -> Any:
    spec = importlib.util.spec_from_file_location(
        "capcut_spike_parser", REPO_ROOT / "spikes" / "capcut" / "parser.py"
    )
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _make_logo_png(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    img = Image.new("RGBA", (1920, 1080), (0, 0, 0, 0))
    for y in range(40, 120):
        for x in range(1560, 1880):
            img.putpixel((x, y), (200, 40, 30, 230))
    img.save(path)
    return path


def _make_bgm_mp3(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            str(FFMPEG_EXE),
            "-y",
            "-loglevel",
            "error",
            "-threads",
            "2",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=220:sample_rate=44100:duration=20",
            "-af",
            "volume=0.2",
            "-c:a",
            "libmp3lame",
            "-q:a",
            "4",
            str(path),
        ],
        check=True,
    )
    return path


def test_export_capcut_draft_auto_versioned_free_edition_and_logo_toggle(tmp_path: Path) -> None:
    from shorts_studio.stages.deliver.capcut import export_capcut_draft

    master_mp4 = FIXTURES_DIR / "master_16x9.mp4"
    vo_mp3 = FIXTURES_DIR / "voiceover_short.mp3"
    if not master_mp4.is_file() or not vo_mp3.is_file():
        pytest.skip("Synthetic fixtures not generated")

    proj_dir = tmp_path / "proj_cc"
    drafts_root = tmp_path / "capcut_drafts"
    proj_dir.mkdir()
    (proj_dir / "audio").mkdir()
    (proj_dir / "assets").mkdir()
    _make_bgm_mp3(proj_dir / "audio" / "bgm.mp3")
    logo_path = _make_logo_png(proj_dir / "assets" / "logo.png")
    vo_dst = proj_dir / "audio" / "vo.mp3"
    vo_dst.write_bytes(vo_mp3.read_bytes())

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
                    NarrationLine(line_id="n01", text="第一句錯字", caption_text="第一句修正字幕"),
                    NarrationLine(line_id="n02", text="第二句半放大畫面"),
                ],
            )
        ],
        estimated_ms=8000,
    )
    voiceover = VoiceoverV1(
        schema="voiceover.v1",
        mode="rewrite_narration",
        based_on=VoiceoverBasedOn(narration="narration/v1"),
        audio=VoiceoverAudio(
            root="project", path="audio/vo.mp3", duration_ms=12000, source="import"
        ),
        alignment=AlignmentInfo(
            engine="sherpa-onnx/paraformer-zh",
            lines=[
                AlignedLine(line_id="n01", start_ms=200, end_ms=3600, score=0.95),
                AlignedLine(line_id="n02", start_ms=4200, end_ms=7800, score=0.94),
            ],
        ),
        mismatches=[],
    )
    timeline = TimelineV1(
        schema="timeline.v1",
        version=1,
        based_on={"voiceover": "voiceover/v1"},
        format=CanvasFormat(width=1080, height=1920, fps=30),
        tracks=TimelineTracks(
            V1=[
                VideoClip(
                    clip_id="v01",
                    beat_id="b1",
                    covers=["n01", "n02"],
                    src=MediaRangeSrc(asset_id="m1", in_ms=0, out_ms=8000),
                    layout="fit_blur",
                    fit_zoom=2.0,
                    crop=CropSpec(
                        mode="shots",
                        shots=[
                            CropShot(
                                shot_id="sh_001",
                                in_ms=0,
                                out_ms=4000,
                                layout="fill",
                                cx=0.35,
                                cy=0.5,
                                zoom=1.0,
                            ),
                            CropShot(
                                shot_id="sh_002",
                                in_ms=4000,
                                out_ms=8000,
                                layout="fit_blur",
                                cx=0.5,
                                cy=0.5,
                                zoom=1.0,
                                fit_zoom=2.0,
                            ),
                        ],
                    ),
                    fx=VideoFx(sub_blur="auto"),
                    locked=False,
                    by="ai",
                )
            ],
            V2=[],
            A1=[
                AudioClip(
                    clip_id="a01",
                    src=VoiceoverAudioRef(kind="voiceover", ref="voiceover/v1"),
                    at_ms=0,
                )
            ],
            A2=[
                AudioClip(
                    clip_id="m01",
                    src=RootRef(root="project", path="audio/bgm.mp3"),
                    at_ms=0,
                    gain_db=-14.0,
                    fade_out_ms=1500,
                )
            ],
            A3=[],
            T=[CaptionTrackRef(**{"from": "voiceover/v1", "style": "series"})],
        ),
        ui=TimelineUiState(selected=[], playhead_ms=0),
    )

    media_map = {"m1": master_mp4}
    out_v1 = export_capcut_draft(
        timeline=timeline,
        narration=narration,
        voiceover=voiceover,
        project_dir=proj_dir,
        media_paths=media_map,
        out_root=drafts_root,
        title="TestShort",
        logo_path=logo_path,
        include_logo=True,
        template_dir=TEMPLATE_DIR,
    )
    assert out_v1.name == "TestShort-ShortsStudio-v1"
    parser = _load_capcut_parser()
    assert parser.verify_draft(out_v1, require_features=True) == []

    # Subtitle uses caption_text override ("第一句修正字幕")
    dc = json.loads((out_v1 / "draft_content.json").read_text(encoding="utf-8"))
    texts = [json.loads(tm["content"])["text"] for tm in dc["materials"]["texts"]]
    assert "第一句修正字幕" in texts
    assert "第一句錯字" not in texts

    # Second export auto-increments to -v2 and supports include_logo=False
    out_v2 = export_capcut_draft(
        timeline=timeline,
        narration=narration,
        voiceover=voiceover,
        project_dir=proj_dir,
        media_paths=media_map,
        out_root=drafts_root,
        title="TestShort",
        logo_path=logo_path,
        include_logo=False,
        template_dir=TEMPLATE_DIR,
    )
    assert out_v2.name == "TestShort-ShortsStudio-v2"
    assert out_v1.is_dir()
    assert parser.verify_draft(out_v2, require_features=False) == []
    assert parser.summarize_draft(out_v2)["has_logo_track"] is False


def test_export_capcut_mode_a_multi_a1_and_render_mp4_with_qc(tmp_path: Path) -> None:
    from shorts_studio.media.qc import run_qc_report
    from shorts_studio.media.render import export_srt, render_video
    from shorts_studio.stages.deliver.capcut import export_capcut_draft

    master_mp4 = FIXTURES_DIR / "master_16x9.mp4"
    if not master_mp4.is_file():
        pytest.skip("Synthetic master_16x9.mp4 not generated")

    proj_dir = tmp_path / "proj_mode_a"
    proj_dir.mkdir()
    (proj_dir / "assets").mkdir()
    logo_path = _make_logo_png(proj_dir / "assets" / "logo.png")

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
                        text="原片精華第一段",
                        source_span=SourceSpan(asset_id="m1", start_ms=0, end_ms=2500),
                    )
                ],
            ),
            NarrationBeat(
                beat_id="b2",
                role="cliffhanger",
                lines=[
                    NarrationLine(
                        line_id="n02",
                        text="原片精華第二段",
                        source_span=SourceSpan(asset_id="m1", start_ms=9000, end_ms=11500),
                    )
                ],
            ),
        ],
        estimated_ms=5000,
    )
    voiceover = VoiceoverV1(
        schema="voiceover.v1",
        mode="condense_original",
        based_on=VoiceoverBasedOn(narration="narration/v1"),
        audio=None,
        alignment=AlignmentInfo(
            engine="original_source_span",
            lines=[
                AlignedLine(line_id="n01", start_ms=0, end_ms=2500, score=1.0),
                AlignedLine(line_id="n02", start_ms=2500, end_ms=5000, score=1.0),
            ],
        ),
        mismatches=[],
    )
    timeline = TimelineV1(
        schema="timeline.v1",
        version=1,
        based_on={"narration": "narration/v1"},
        format=CanvasFormat(width=1080, height=1920, fps=30),
        tracks=TimelineTracks(
            V1=[
                VideoClip(
                    clip_id="v01",
                    beat_id="b1",
                    covers=["n01"],
                    src=MediaRangeSrc(asset_id="m1", in_ms=0, out_ms=2500),
                    layout="fill",
                    crop=CropSpec(
                        mode="shots",
                        shots=[
                            CropShot(
                                shot_id="sh_001",
                                in_ms=0,
                                out_ms=2500,
                                layout="fill",
                                cx=0.3,
                                cy=0.5,
                                zoom=1.0,
                            )
                        ],
                    ),
                    fx=VideoFx(sub_blur="auto", blur_box=BlurBox(y=0.8, h=0.12)),
                    locked=False,
                    by="ai",
                ),
                VideoClip(
                    clip_id="v02",
                    beat_id="b2",
                    covers=["n02"],
                    src=MediaRangeSrc(asset_id="m1", in_ms=9000, out_ms=11500),
                    layout="fit_blur",
                    fit_zoom=2.0,
                    crop=CropSpec(
                        mode="shots",
                        shots=[
                            CropShot(
                                shot_id="sh_003",
                                in_ms=9000,
                                out_ms=11500,
                                layout="fit_blur",
                                cx=0.5,
                                cy=0.5,
                                zoom=1.0,
                                fit_zoom=2.0,
                            )
                        ],
                    ),
                    fx=VideoFx(sub_blur="auto", blur_box=BlurBox(y=0.8, h=0.12)),
                    locked=False,
                    by="ai",
                ),
            ],
            V2=[],
            A1=[
                AudioClip(
                    clip_id="a01", src=MediaRangeSrc(asset_id="m1", in_ms=0, out_ms=2500), at_ms=0
                ),
                AudioClip(
                    clip_id="a02",
                    src=MediaRangeSrc(asset_id="m1", in_ms=9000, out_ms=11500),
                    at_ms=2500,
                ),
            ],
            A2=[],
            A3=[],
            T=[CaptionTrackRef(**{"from": "narration/v1", "style": "series"})],
        ),
        ui=TimelineUiState(selected=[], playhead_ms=0),
    )

    draft_dir = export_capcut_draft(
        timeline=timeline,
        narration=narration,
        voiceover=voiceover,
        project_dir=proj_dir,
        media_paths={"m1": master_mp4},
        out_root=proj_dir / "exports",
        title="ModeAShort",
        logo_path=logo_path,
        include_logo=True,
        template_dir=TEMPLATE_DIR,
    )
    parser = _load_capcut_parser()
    assert parser.verify_draft(draft_dir, require_features=True) == []
    dc = json.loads((draft_dir / "draft_content.json").read_text(encoding="utf-8"))
    audio_tracks = [tr for tr in dc["tracks"] if tr["type"] == "audio"]
    assert len(audio_tracks) == 1
    assert len(audio_tracks[0]["segments"]) == 2
    for seg in dc["tracks"][0]["segments"]:
        assert seg["volume"] == 0.0

    srt_path = export_srt(narration, voiceover, proj_dir / "exports" / "output.srt")
    assert srt_path.is_file()
    srt_txt = srt_path.read_text(encoding="utf-8")
    assert "原片精華第一段" in srt_txt
    assert "原片精華第二段" in srt_txt

    mp4_path = render_video(
        timeline=timeline,
        narration=narration,
        voiceover=voiceover,
        project_dir=proj_dir,
        media_paths={"m1": master_mp4},
        out_mp4_path=proj_dir / "exports" / "output_9x16.mp4",
        kind="preview",
        logo_path=logo_path,
        include_logo=True,
    )
    assert mp4_path.is_file()

    qc = run_qc_report(mp4_path=mp4_path, draft_dir=draft_dir, timeline=timeline, srt_path=srt_path)
    assert qc["passed"] is True
    assert qc["video"]["width"] == 1080
    assert qc["video"]["height"] == 1920
    assert qc["audio"]["non_silent"] is True
    assert qc["capcut"]["errors"] == []


def test_stages_register_tools_duck_typed_registry() -> None:
    from shorts_studio.stages.tools import register_tools

    class _FakeRegistry:
        def __init__(self) -> None:
            self.tools: dict[str, Any] = {}

        def add_tool(
            self,
            name: str,
            description: str,
            input_model: Any,
            handler: Any,
            *,
            mutating: bool = False,
            overwrite: bool = True,
        ) -> None:
            self.tools[name] = {
                "name": name,
                "description": description,
                "input_model": input_model,
                "handler": handler,
                "mutating": mutating,
            }

    reg = _FakeRegistry()
    register_tools(reg, runtime_ctx=None)
    for expected in (
        "search_shots",
        "inspect_frames",
        "get_preferences",
        "remember_preference",
        "review_learned",
        "import_assets",
        "ingest_status",
        "get_untagged_shots",
        "write_shot_annotations",
        "get_story_lines",
        "import_voiceover",
        "align_voiceover",
        "build_timeline",
        "export_capcut_draft",
        "export_srt",
        "render_video",
        "get_qc_report",
    ):
        assert expected in reg.tools, f"Missing domain tool: {expected}"


def test_render_logo_16x9_top_right_and_cli_logo_option(tmp_path: Path) -> None:
    from shorts_studio.cli import main as cli_main
    from shorts_studio.core.project import ProjectStore
    from shorts_studio.core.schemas import StageState
    from shorts_studio.media.sheets import extract_frame_png

    master_mp4 = FIXTURES_DIR / "master_16x9.mp4"
    if not master_mp4.is_file():
        pytest.skip("Synthetic master_16x9.mp4 not generated")

    share_dir = tmp_path / "share"
    share_dir.mkdir()
    master = share_dir / "ep_logo.mp4"
    master.write_bytes(master_mp4.read_bytes())
    srt_path = share_dir / "ep_logo.srt"
    srt_path.write_text("1\n00:00:00,200 --> 00:00:02,600\n測試標誌疊加畫面\n", encoding="utf-8")

    data_dir = tmp_path / "data"
    store = ProjectStore(data_dir=data_dir)
    with store.create_project(
        master_path=master, title="LogoTest", project_dir=tmp_path / "proj"
    ) as ctx:
        proj_dir = ctx.project_dir
        ctx.project.stages["ingest"] = StageState(state="done")
        ctx.save_project()

    assert (
        cli_main(
            [
                "ingest",
                "--project",
                str(proj_dir),
                "--srt",
                str(srt_path),
                "--data-dir",
                str(data_dir),
            ]
        )
        == 0
    )
    assert (
        cli_main(
            [
                "narrate",
                "--project",
                str(proj_dir),
                "--mode",
                "condense_original",
                "--data-dir",
                str(data_dir),
            ]
        )
        == 0
    )
    assert cli_main(["arrange", "--project", str(proj_dir), "--data-dir", str(data_dir)]) == 0

    # 1920x1080 transparent logo with bright red block at exact EBC alpha bbox
    logo_16x9 = tmp_path / "EBC_logo.png"
    img = Image.new("RGBA", (1920, 1080), (0, 0, 0, 0))
    for y in range(56, 102):
        for x in range(1400, 1819):
            img.putpixel((x, y), (240, 20, 20, 255))
    img.save(logo_16x9)

    out_mp4 = proj_dir / "exports" / "with_cli_logo.mp4"
    rc = cli_main(
        [
            "render",
            "--project",
            str(proj_dir),
            "--kind",
            "preview",
            "--out",
            str(out_mp4),
            "--logo",
            str(logo_16x9),
            "--data-dir",
            str(data_dir),
        ]
    )
    assert rc == 0
    assert out_mp4.is_file()

    frame_png = tmp_path / "frame_logo.png"
    extract_frame_png(out_mp4, 500, frame_png)
    with Image.open(frame_png) as im:
        rgb = im.convert("RGB")
        assert rgb.size == (1080, 1920)
        px = rgb.load()
        assert px is not None
        red_pixels = 0
        for y in range(40, 160):
            for x in range(520, 1040):
                val = px[x, y]
                assert isinstance(val, tuple)
                r, g, b = int(val[0]), int(val[1]), int(val[2])
                if r > 150 and g < 80 and b < 80:
                    red_pixels += 1
        assert red_pixels > 2000, (
            f"Expected crisp top-right logo in 1080x1920, got {red_pixels} pixels"
        )

    # Also verify auto-fallback when logo PNG sits in project_dir/assets/ without --logo
    assets_logo = proj_dir / "assets" / "EBC_logo.png"
    assets_logo.parent.mkdir(parents=True, exist_ok=True)
    assets_logo.write_bytes(logo_16x9.read_bytes())
    out_mp4_auto = proj_dir / "exports" / "with_auto_logo.mp4"
    rc2 = cli_main(
        [
            "render",
            "--project",
            str(proj_dir),
            "--kind",
            "preview",
            "--out",
            str(out_mp4_auto),
            "--data-dir",
            str(data_dir),
        ]
    )
    assert rc2 == 0
    drafts = sorted((proj_dir / "exports").glob("LogoTest-ShortsStudio-v*"))
    assert len(drafts) >= 2
    parser = _load_capcut_parser()
    assert parser.summarize_draft(drafts[-1])["has_logo_track"] is True


def test_create_asset_request_tool_generates_missing_shot_pack(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from shorts_studio.cli import main as cli_main
    from shorts_studio.core.project import ProjectStore

    master_mp4 = FIXTURES_DIR / "master_16x9.mp4"
    if not master_mp4.is_file():
        pytest.skip("Synthetic master_16x9.mp4 not generated")

    data_dir = tmp_path / "data"
    master = tmp_path / "ep_req.mp4"
    master.write_bytes(master_mp4.read_bytes())
    store = ProjectStore(data_dir=data_dir)
    with store.create_project(
        master_path=master, title="ReqTest", project_dir=tmp_path / "proj"
    ) as ctx:
        proj_dir = ctx.project_dir

    capsys.readouterr()
    rc = cli_main(
        [
            "call-tool",
            "--project",
            str(proj_dir),
            "--tool",
            "create_asset_request",
            "--args-json",
            json.dumps(
                {
                    "beat_id": "b1",
                    "need": "雨夜古城牆邊將軍獨自遠望的垂直特寫",
                    "duration_ms": 3000,
                    "style": "anime",
                },
                ensure_ascii=False,
            ),
            "--data-dir",
            str(data_dir),
        ]
    )
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["isError"] is False
    req = out["data"]["asset_request"]
    req_id = req["request_id"]
    assert len(req["reference_frames"]) >= 2
    for rel_png in req["reference_frames"]:
        png_path = proj_dir / rel_png
        assert png_path.is_file() and png_path.stat().st_size > 0
    prompts_json = proj_dir / "exports" / "missing_shots" / req_id / "prompts.json"
    assert prompts_json.is_file()
    prompts_data = json.loads(prompts_json.read_text(encoding="utf-8"))
    assert prompts_data["image_prompt"]
    assert "Veo 3.1-Lite" in prompts_data["veo_lite_prompt"]
    assert req["suggested_prompt"]["image_prompt"]
    assert "Veo 3.1-Lite" in req["suggested_prompt"]["veo_lite_prompt"]


def test_export_srt_skips_zero_duration_unaligned_cues(tmp_path: Path) -> None:
    from shorts_studio.media.render import export_srt

    nar = NarrationV1(
        schema="narration.v1",
        mode="rewrite_narration",
        based_on={"script": "script/v1"},
        voice="first_person",
        estimated_ms=3000,
        beats=[
            NarrationBeat(
                beat_id="b1",
                role="hook",
                lines=[
                    NarrationLine(line_id="n01", text="第一句已對齊"),
                    NarrationLine(line_id="n02", text="第二句未在短音檔內"),
                ],
            )
        ],
    )
    vo = VoiceoverV1(
        schema="voiceover.v1",
        mode="rewrite_narration",
        based_on=VoiceoverBasedOn(narration="narration/v1"),
        audio=VoiceoverAudio(
            root="project", path="audio/vo.wav", duration_ms=3000, source="import"
        ),
        alignment=AlignmentInfo(
            engine="sherpa-onnx/paraformer-zh",
            lines=[
                AlignedLine(line_id="n01", start_ms=100, end_ms=2500, score=0.92),
                AlignedLine(line_id="n02", start_ms=2500, end_ms=2500, score=0.0),
            ],
        ),
        mismatches=[],
    )
    srt_p = export_srt(nar, vo, tmp_path / "out.srt")
    txt = srt_p.read_text(encoding="utf-8")
    assert "第一句已對齊" in txt
    assert "第二句未在短音檔內" not in txt


def test_probe_media_handles_utf8_cjk_filename(tmp_path: Path) -> None:
    from shorts_studio.media._proc import probe_media

    master_mp4 = FIXTURES_DIR / "master_16x9.mp4"
    if not master_mp4.is_file():
        pytest.skip("Synthetic master_16x9.mp4 not generated")

    cjk_mp4 = tmp_path / "測試暗影錄AI-LOGO.mp4"
    cjk_mp4.write_bytes(master_mp4.read_bytes())
    meta = probe_media(cjk_mp4)
    assert meta["width"] == 1920
    assert meta["height"] == 1080
    assert meta["has_video"] is True


def test_render_places_subtitles_in_lower_third_not_center(tmp_path: Path) -> None:
    from shorts_studio.media.render import export_ass, render_video
    from shorts_studio.media.sheets import extract_frame_png

    # Create a pure dark 16:9 test clip so white subtitle pixels stand out cleanly
    dark_mp4 = tmp_path / "dark_16x9.mp4"
    subprocess.run(
        [
            str(FFMPEG_EXE),
            "-y",
            "-loglevel",
            "error",
            "-threads",
            "2",
            "-f",
            "lavfi",
            "-i",
            "color=c=#101018:s=1920x1080:r=30:d=3",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:sample_rate=44100:duration=3",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            str(dark_mp4),
        ],
        check=True,
    )

    nar = NarrationV1(
        schema="narration.v1",
        mode="condense_original",
        based_on={"script": "script/v1"},
        voice="narrator",
        estimated_ms=3000,
        beats=[
            NarrationBeat(
                beat_id="b1",
                role="hook",
                lines=[
                    NarrationLine(
                        line_id="n01",
                        text="測試下三分之一字幕位置",
                        source_span=SourceSpan(asset_id="m1", start_ms=0, end_ms=3000),
                    )
                ],
            )
        ],
    )
    vo = VoiceoverV1(
        schema="voiceover.v1",
        mode="condense_original",
        based_on=VoiceoverBasedOn(narration="narration/v1"),
        audio=None,
        alignment=AlignmentInfo(
            engine="original_source_span",
            lines=[AlignedLine(line_id="n01", start_ms=200, end_ms=2800, score=1.0)],
        ),
        mismatches=[],
    )

    ass_path = export_ass(nar, vo, tmp_path / "subs.ass")
    ass_txt = ass_path.read_text(encoding="utf-8")
    assert "PlayResX: 1080" in ass_txt
    assert "PlayResY: 1920" in ass_txt

    tl = TimelineV1(
        schema="timeline.v1",
        version=1,
        based_on={"voiceover": "voiceover/v1"},
        format=CanvasFormat(width=1080, height=1920, fps=30),
        tracks=TimelineTracks(
            V1=[
                VideoClip(
                    clip_id="v01",
                    beat_id="b1",
                    covers=["n01"],
                    src=MediaRangeSrc(asset_id="m1", in_ms=0, out_ms=3000),
                    layout="fill",
                    crop=CropSpec(mode="manual", cx=0.5, cy=0.5, zoom=1.0),
                    fx=VideoFx(sub_blur="off"),
                    locked=False,
                    by="ai",
                )
            ],
            V2=[],
            A1=[
                AudioClip(
                    clip_id="a01", src=MediaRangeSrc(asset_id="m1", in_ms=0, out_ms=3000), at_ms=0
                )
            ],
            A2=[],
            A3=[],
            T=[CaptionTrackRef(**{"from": "voiceover/v1", "style": "series"})],
        ),
        ui=TimelineUiState(selected=[], playhead_ms=0),
    )

    out_mp4 = render_video(
        timeline=tl,
        narration=nar,
        voiceover=vo,
        project_dir=tmp_path,
        media_paths={"m1": dark_mp4},
        out_mp4_path=tmp_path / "sub_pos.mp4",
        kind="preview",
        include_logo=False,
    )
    frame_png = tmp_path / "sub_frame.png"
    extract_frame_png(out_mp4, 1500, frame_png)
    with Image.open(frame_png) as im:
        rgb = im.convert("RGB")
        px = rgb.load()
        assert px is not None
        mid_white = 0
        lower_white = 0
        for y in range(850, 1250):
            for x in range(100, 980):
                val = px[x, y]
                assert isinstance(val, tuple)
                if int(val[0]) > 200 and int(val[1]) > 200 and int(val[2]) > 200:
                    mid_white += 1
        for y in range(1450, 1780):
            for x in range(100, 980):
                val = px[x, y]
                assert isinstance(val, tuple)
                if int(val[0]) > 200 and int(val[1]) > 200 and int(val[2]) > 200:
                    lower_white += 1
        assert lower_white > 1000, f"Expected white subtitle in lower third, got {lower_white}"
        assert mid_white < 50, f"Subtitle leaked into center band: {mid_white}"


def test_stages_tools_set_pacing_and_import_assets_use_command_bus_and_undo(tmp_path: Path) -> None:
    from shorts_studio.core.events import EventLog
    from shorts_studio.core.project import ProjectStore
    from shorts_studio.core.settings import AppSettings, save_settings
    from shorts_studio.core.tool_registry import build_core_registry
    from shorts_studio.stages.tools import register_tools

    share = tmp_path / "share"
    share.mkdir()
    master = share / "ep01.mp4"
    master.write_bytes(b"V" * 2048)

    data_dir = tmp_path / "data"
    save_settings(
        AppSettings(media_roots={"share": str(share)}, projects_dir=str(tmp_path / "projects")),
        data_dir=data_dir,
    )
    store = ProjectStore(data_dir=data_dir)
    ctx = store.create_project(master_path=master, title="Bus Parity Test")
    try:
        ctx.artifacts.save_artifact(
            "narration",
            {
                "schema": "narration.v1",
                "mode": "rewrite_narration",
                "episode_part": 1,
                "based_on": {"script": "script/v1"},
                "target_ms": 55000,
                "max_ms": 180000,
                "voice": "first_person",
                "beats": [
                    {
                        "beat_id": "b1",
                        "role": "hook",
                        "lines": [{"line_id": "n01", "text": "第一段"}],
                        "locked": False,
                    },
                    {
                        "beat_id": "b2",
                        "role": "setup",
                        "lines": [{"line_id": "n02", "text": "第二段"}],
                        "locked": True,
                    },
                ],
                "estimated_ms": 10000,
            },
        )
        initial_tl = {
            "schema": "timeline.v1",
            "version": 1,
            "based_on": {"narration": "narration/v1"},
            "format": {"width": 1080, "height": 1920, "fps": 30},
            "tracks": {
                "V1": [
                    {
                        "clip_id": "v01",
                        "beat_id": "b1",
                        "covers": ["n01"],
                        "src": {"asset_id": "m1", "in_ms": 0, "out_ms": 8000},
                        "speed": 1.0,
                        "layout": "fill",
                        "crop": {
                            "mode": "shots",
                            "shots": [
                                {
                                    "shot_id": "sh_1",
                                    "in_ms": 0,
                                    "out_ms": 8000,
                                    "layout": "fill",
                                    "cx": 0.5,
                                    "cy": 0.5,
                                    "zoom": 1.0,
                                }
                            ],
                        },
                        "fx": {"sub_blur": "auto"},
                        "locked": False,
                        "by": "ai",
                    },
                    {
                        "clip_id": "v02",
                        "beat_id": "b2",
                        "covers": ["n02"],
                        "src": {"asset_id": "m1", "in_ms": 8000, "out_ms": 16000},
                        "speed": 1.0,
                        "layout": "fill",
                        "crop": {
                            "mode": "shots",
                            "shots": [
                                {
                                    "shot_id": "sh_2",
                                    "in_ms": 8000,
                                    "out_ms": 16000,
                                    "layout": "fill",
                                    "cx": 0.5,
                                    "cy": 0.5,
                                    "zoom": 1.0,
                                }
                            ],
                        },
                        "fx": {"sub_blur": "auto"},
                        "locked": True,
                        "by": "user",
                    },
                ],
                "V2": [],
                "A1": [],
                "A2": [],
                "A3": [],
                "T": [{"from": "narration/v1", "style": "series"}],
            },
            "links": [],
            "ui": {"selected": ["v01"], "playhead_ms": 0},
        }
        ctx.artifacts.save_working_timeline(initial_tl)

        class _Runtime:
            def __init__(self) -> None:
                self.bus = ctx.command_bus
                self.current_pacing = "standard"

            def current_project(self):
                return ctx

        rt = _Runtime()
        reg = build_core_registry(
            store=store,
            current_project_getter=lambda: ctx,
            extra_registrars=[lambda r: register_tools(r, rt)],
        )

        # 1. Stale base_version on set_pacing must reject with 409 VERSION_CONFLICT
        code_bad, res_bad = reg.call(
            "set_pacing", {"pacing": "fast", "base_version": 99}, actor="user"
        )
        assert code_bad == 409
        assert res_bad["error_code"] == "VERSION_CONFLICT"

        # 2. Valid set_pacing flows via CommandBus -> bumps version & subdivides unlocked v01
        code_p, res_p = reg.call("set_pacing", {"pacing": "fast", "base_version": 1}, actor="user")
        assert code_p == 200
        assert res_p["data"]["version"] == 2
        tl_v2 = ctx.artifacts.load_working_timeline()
        assert tl_v2 is not None
        assert tl_v2["version"] == 2
        assert len(tl_v2["tracks"]["V1"][0]["crop"]["shots"]) > 1
        assert len(tl_v2["tracks"]["V1"][1]["crop"]["shots"]) == 1  # locked v02 untouched
        events_after_pacing = EventLog(ctx.events_path).read_all()
        assert any(e.op == "set_pacing" and e.undoable for e in events_after_pacing)

        # 3. Undo restores v1 exact shot count
        code_u1, res_u1 = reg.call("undo", {}, actor="user")
        assert code_u1 == 200
        assert res_u1["data"]["version"] == 1
        tl_restored = ctx.artifacts.load_working_timeline()
        assert tl_restored is not None
        assert len(tl_restored["tracks"]["V1"][0]["crop"]["shots"]) == 1

        # 4. import_assets appends V2 clips via CommandBus (insert/batch) and supports undo
        still1 = tmp_path / "補鏡1.png"
        still2 = tmp_path / "補鏡2.png"
        Image.new("RGB", (1080, 1920), (30, 50, 90)).save(still1)
        Image.new("RGB", (1080, 1920), (90, 50, 30)).save(still2)

        code_imp, res_imp = reg.call(
            "import_assets",
            {"paths": [str(still1), str(still2)], "origin": "ai_generated", "duration_ms": 3000},
            actor="user",
        )
        assert code_imp == 200
        assert len(res_imp["data"]["v2_clips_added"]) == 2
        tl_after_imp = ctx.artifacts.load_working_timeline()
        assert tl_after_imp is not None
        assert tl_after_imp["version"] == 2
        assert len(tl_after_imp["tracks"]["V2"]) == 2

        events_after_imp = EventLog(ctx.events_path).read_all()
        assert events_after_imp[-1].op in ("insert", "batch")
        assert events_after_imp[-1].undoable is True

        # Undo removes both V2 clips and restores version 1
        code_u2, res_u2 = reg.call("undo", {}, actor="user")
        assert code_u2 == 200
        assert res_u2["data"]["version"] == 1
        tl_after_undo_imp = ctx.artifacts.load_working_timeline()
        assert tl_after_undo_imp is not None
        assert tl_after_undo_imp["tracks"]["V2"] == []
    finally:
        ctx.close()
