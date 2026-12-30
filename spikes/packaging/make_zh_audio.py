"""Generate a ~60s fictional Mandarin Chinese WAV using edge-tts for P0-03 ASR spike."""

from __future__ import annotations

import asyncio
import json
import subprocess
import sys
from pathlib import Path

import edge_tts

REPO_ROOT = Path(__file__).resolve().parents[2]
FFMPEG_EXE = REPO_ROOT / "vendor" / "ffmpeg" / "ffmpeg.exe"
FFPROBE_EXE = REPO_ROOT / "vendor" / "ffmpeg" / "ffprobe.exe"
OUT_DIR = REPO_ROOT / "engine" / "tests" / "fixtures" / "generated"
TEMP_MP3 = OUT_DIR / "voiceover_60s_zh_tmp.mp3"
OUT_WAV = OUT_DIR / "voiceover_60s_zh.wav"

VOICE = "zh-TW-HsiaoChenNeural"

SCRIPT_TEXT = (
    "如果有一天，你在深夜的舊驛站等最後一班車。"
    "月台上的時鐘明明停在十一點四十五分，遠方的鐵軌卻傳來輕微的震動聲。"
    "你以為是末班車終於進站，可是濃霧散開之後，出現在眼前的並不是列車。"
    "而是一盞昏黃的紙燈籠，靜靜地懸浮在半空中，緩緩朝你的方向飄了過來。"
    "你試著轉身離開，卻發現身後的樓梯不見了，只剩下無止盡的灰色月台。"
    "燈籠越來越近，裡面的影子似乎正在對你低聲說話。"
    "你聽不清楚那句話的內容，只感覺四周的空氣忽然變得非常冰冷。"
    "就在你伸手想擋住燈光的那一瞬間，手腕上的手錶突然倒轉了一格。"
    "遠處的鐘聲再次響起，這一次，你清楚地看見月台盡頭站著一個人影。"
    "他手裡也提著一模一樣的紙燈籠，正緩緩地朝你點了點頭。"
    "你還來不及開口問他是誰，眼前的燈火就忽然熄滅了。"
)


async def _synthesize(text: str, out_mp3: Path) -> None:
    communicate = edge_tts.Communicate(text=text, voice=VOICE, rate="-5%")
    await communicate.save(str(out_mp3))


def _probe_duration(path: Path) -> float:
    res = subprocess.run(
        [
            str(FFPROBE_EXE),
            "-v",
            "error",
            "-print_format",
            "json",
            "-show_format",
            str(path),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    return float(json.loads(res.stdout)["format"]["duration"])


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    if not FFMPEG_EXE.is_file() or not FFPROBE_EXE.is_file():
        print("Missing vendor ffmpeg/ffprobe", file=sys.stderr)
        return 1

    asyncio.run(_synthesize(SCRIPT_TEXT, TEMP_MP3))
    raw_dur = _probe_duration(TEMP_MP3)
    print(f"Raw TTS duration: {raw_dur:.2f}s")

    # Convert to 16kHz mono 16-bit PCM WAV; pad with silence if <60s or trim if >60s.
    if raw_dur < 60.0:
        af = "apad=whole_dur=60"
        extra = ["-t", "60"]
    else:
        af = "anull"
        extra = ["-t", "60"]

    subprocess.run(
        [
            str(FFMPEG_EXE),
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(TEMP_MP3),
            "-af",
            af,
            *extra,
            "-ar",
            "16000",
            "-ac",
            "1",
            "-c:a",
            "pcm_s16le",
            str(OUT_WAV),
        ],
        check=True,
    )
    TEMP_MP3.unlink(missing_ok=True)

    final_dur = _probe_duration(OUT_WAV)
    print(f"Generated {OUT_WAV} ({final_dur:.2f}s, {OUT_WAV.stat().st_size:,} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
