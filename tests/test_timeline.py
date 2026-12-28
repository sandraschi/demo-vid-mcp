"""Picture, voice and captions share one timeline. Uses the real FFmpeg where there is one."""

import asyncio
import subprocess
from unittest.mock import patch

import httpx
import pytest
from pydub import AudioSegment

from demo_vid_mcp.pipeline import composer, vfx, voiceover

needs_ffmpeg = pytest.mark.skipif(not composer.find_ffmpeg(), reason="FFmpeg not available")


def _clip(path, seconds: float, color: str = "red") -> str:
    ffmpeg = composer.find_ffmpeg()
    assert ffmpeg
    subprocess.run(
        [ffmpeg, "-y", "-loglevel", "error", "-f", "lavfi", "-i"]
        + [f"color={color}:s=320x240:r=25:d={seconds}", str(path)],
        check=True,
        timeout=60,
    )
    return str(path)


def _seconds(path) -> float:
    """Length of the picture: count the frames, the header can say anything."""
    ffmpeg = composer.find_ffmpeg()
    assert ffmpeg
    r = subprocess.run(
        [ffmpeg, "-i", str(path), "-map", "0:v", "-vf", "fps=25", "-f", "rawvideo"]
        + ["-pix_fmt", "gray", "-s", "2x2", "-"],
        capture_output=True,
        timeout=60,
    )
    return len(r.stdout) / 4 / 25


def _sound_seconds(path) -> float:
    ffmpeg = composer.find_ffmpeg()
    assert ffmpeg
    r = subprocess.run(
        [ffmpeg, "-i", str(path), "-map", "0:a", "-f", "s16le", "-ac", "1", "-ar", "8000", "-"],
        capture_output=True,
        timeout=60,
    )
    return len(r.stdout) / 2 / 8000


@needs_ffmpeg
def test_clips_are_cut_to_the_script(tmp_path):
    """Page load is cut off, a too short clip holds its last frame, overlaps are added."""
    segments = [
        {"path": _clip(tmp_path / "a.webm", 3), "lead": 1.0, "seconds": 2},
        {"path": _clip(tmp_path / "b.webm", 1), "lead": 0.2, "seconds": 2},
    ]
    fitted = asyncio.run(vfx.fit_clips(segments, tail=1))
    assert [_seconds(f) for f in fitted] == pytest.approx([3, 2], abs=0.1)
    joined = asyncio.run(vfx.stitch_clips(fitted, str(tmp_path), None))
    assert _seconds(joined["video_path"]) == pytest.approx(5, abs=0.15)


@needs_ffmpeg
@pytest.mark.parametrize("title", ["It's 100% done: a, b; [c] \\ %{x}", "", None, "Ünïcode"])
def test_any_title_can_be_composed(tmp_path, title):
    video = _clip(tmp_path / "v.webm", 1)
    r = asyncio.run(composer.compose({"title": title, "steps": []}, video, None, str(tmp_path)))
    assert r["success"], r
    assert not (tmp_path / ".title.txt").exists()


@needs_ffmpeg
def test_sound_without_a_voice_ends_with_the_picture(tmp_path):
    video = _clip(tmp_path / "v.webm", 3)
    music, blip = tmp_path / "m.wav", tmp_path / "s.wav"
    AudioSegment.silent(duration=8000).export(str(music), format="wav")
    AudioSegment.silent(duration=200).export(str(blip), format="wav")
    sfx = [{"audio_path": str(blip), "start": 1.0}]
    for kwargs in ({"music_path": str(music)}, {"sfx_clips": sfx}):
        r = asyncio.run(composer.compose({"steps": []}, video, None, str(tmp_path), **kwargs))
        assert r["success"], r
        assert _seconds(r["mp4_path"]) == pytest.approx(3, abs=0.15)
        assert _sound_seconds(r["mp4_path"]) == pytest.approx(3, abs=0.2)


def test_caption_times(tmp_path):
    steps = [
        {"action": "click"},  # no wait: takes no time
        {"action": "hold", "wait": 59.9996, "say": "a"},
        {"action": "hold", "wait": 1, "say": "b"},
    ]
    vtt, _ = composer.generate_subtitles(steps, tmp_path)
    assert vtt is not None
    text = vtt.read_text()
    assert "00:00:00.000 --> 00:01:00.000" in text
    assert ".1000" not in text


def test_a_failed_line_keeps_its_place(tmp_path):
    """The second of three lines fails: the third must still start on its own page."""
    wav = tmp_path / "tts.wav"
    AudioSegment.silent(duration=1000).export(str(wav), format="wav")

    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.params["text"] == "two words":
            return httpx.Response(500)
        return httpx.Response(200, content=wav.read_bytes())

    real_client = httpx.AsyncClient
    script = {
        "steps": [
            {"action": "goto", "wait": 5, "say": "one"},
            {"action": "goto", "wait": 5, "say": "two words"},
            {"action": "goto", "wait": 5, "say": "three"},
        ]
    }
    with patch.object(
        voiceover.httpx,
        "AsyncClient",
        lambda **kw: real_client(transport=httpx.MockTransport(answer), **kw),
    ):
        voice = asyncio.run(voiceover.generate_voiceover(script, str(tmp_path), "http://tts"))
    assert voice["success"] and voice["failed_segments"] == 1
    assert len(voice["segment_durations"]) == 3
    voice = voiceover.assemble_voiceover(voice, script, str(tmp_path))
    assert voice["timeline"]["starts"] == [0, 5, 10]


def test_no_line_spoken_is_a_failure(tmp_path):
    script = {"steps": [{"action": "hold", "wait": 1, "say": "x"}]}
    r = asyncio.run(voiceover.generate_voiceover(script, str(tmp_path), "http://127.0.0.1:9"))
    assert r["success"] is False
    assert not list(tmp_path.glob("*.wav"))
