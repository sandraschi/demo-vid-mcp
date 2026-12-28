"""Composition stage - FFmpeg-based video composition."""

from __future__ import annotations

import asyncio
import logging
import os
import shutil
import subprocess
from pathlib import Path

logger = logging.getLogger("demo-vid-mcp.composer")

_FFMPEG_PATH: str | None = None


def _find_ffmpeg() -> str | None:
    candidates = [
        shutil.which("ffmpeg"),
        str(Path.home() / "scoop" / "shims" / "ffmpeg.exe"),
        str(Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft/WinGet/Links/ffmpeg.exe"),
        "C:\\Program Files\\FFmpeg\\bin\\ffmpeg.exe",
        "C:\\ffmpeg\\bin\\ffmpeg.exe",
    ]
    for c in candidates:
        if c and Path(c).exists():
            return c
    return None


_FFMPEG_PATH = _find_ffmpeg()


def find_ffmpeg() -> str | None:
    """FFmpeg's path. Looks again while it is missing, so installing it needs no restart."""
    global _FFMPEG_PATH
    if not _FFMPEG_PATH:
        _FFMPEG_PATH = _find_ffmpeg()
    return _FFMPEG_PATH


def _find_font() -> str | None:
    """Locate a usable TTF for FFmpeg's drawtext filter.

    drawtext with no explicit fontfile= falls back to fontconfig's default
    font lookup - Windows has no fonts.conf, so any fontconfig-enabled
    FFmpeg build (e.g. the Gyan full_build from winget) crashes with
    "Fontconfig error: Cannot load default config file" (surfaces as a
    raw access-violation exit code, not a clean error return). Passing
    fontfile= explicitly bypasses fontconfig lookup entirely.
    """
    candidates = [
        "C:\\Windows\\Fonts\\segoeui.ttf",
        "C:\\Windows\\Fonts\\arial.ttf",
    ]
    for c in candidates:
        if Path(c).exists():
            return c
    return None


_FONT_PATH = _find_font()


def generate_subtitles(
    steps: list[dict],
    output_dir: Path,
    segment_durations: list[float] | None = None,
) -> tuple[Path | None, Path | None]:
    """Generate WebVTT and SRT subtitle sidecars based on narration step timings.

    Page boundaries always advance on wait durations (current_s += wait), but
    when segment_durations (true TTS lengths, in say-step order) is given,
    each caption ends at start + narration length instead of start + full
    wait - so the caption disappears when the line finishes speaking while
    the page itself still holds through its end-of-line pad. Falls back to
    the old wait-block timing when durations are absent (silent video).
    """
    vtt_lines = ["WEBVTT", ""]
    srt_lines = []

    current_s = 0.0
    index = 1
    seg_idx = 0

    for step in steps:
        say_text = (step.get("say") or "").strip()
        wait_s = float(step.get("wait") or (2.0 if say_text else 0))
        if say_text:
            start_s = current_s
            if segment_durations is not None and seg_idx < len(segment_durations):
                # Cap at the full dwell so a mis-measured duration can never
                # bleed a caption onto the next page.
                end_s = start_s + min(segment_durations[seg_idx], wait_s)
            else:
                end_s = current_s + wait_s
            seg_idx += 1

            def fmt_time(sec: float, decimal_sep: str) -> str:
                secs, ms = divmod(round(sec * 1000), 1000)
                mins, secs = divmod(secs, 60)
                hours, mins = divmod(mins, 60)
                return f"{hours:02d}:{mins:02d}:{secs:02d}{decimal_sep}{ms:03d}"

            vtt_start, vtt_end = fmt_time(start_s, "."), fmt_time(end_s, ".")
            srt_start, srt_end = fmt_time(start_s, ","), fmt_time(end_s, ",")

            vtt_lines.append(f"{index}")
            vtt_lines.append(f"{vtt_start} --> {vtt_end}")
            vtt_lines.append(say_text)
            vtt_lines.append("")

            srt_lines.append(f"{index}")
            srt_lines.append(f"{srt_start} --> {srt_end}")
            srt_lines.append(say_text)
            srt_lines.append("")
            index += 1

        current_s += wait_s

    vtt_path = output_dir / "subtitles.vtt"
    srt_path = output_dir / "subtitles.srt"

    try:
        vtt_path.write_text("\n".join(vtt_lines), encoding="utf-8")
        srt_path.write_text("\n".join(srt_lines), encoding="utf-8")
        return vtt_path, srt_path
    except Exception as e:
        logger.warning("Failed to write subtitle sidecars: %s", e)
        return None, None


async def extract_poster(video_path: Path, output_dir: Path) -> Path | None:
    """Extract a high-quality poster frame from the composed video."""
    ffmpeg = find_ffmpeg()
    if not ffmpeg or not video_path.exists():
        return None
    poster_path = output_dir / "poster.jpg"
    try:
        cmd = [
            ffmpeg,
            "-y",
            "-ss",
            "00:00:01.500",
            "-i",
            str(video_path),
            "-vframes",
            "1",
            "-q:v",
            "2",
            str(poster_path),
        ]
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        await asyncio.wait_for(proc.communicate(), timeout=15)
        if proc.returncode == 0 and poster_path.exists():
            return poster_path
    except Exception as e:
        logger.warning("Failed to extract poster frame: %s", e)
    return None


def _build_audio_graph(
    voice_idx: int | None,
    music_idx: int | None,
    sfx: list[tuple[int, float]] | None = None,
) -> tuple[str | None, str | None]:
    """Build the -filter_complex audio graph and its output pad name.

    voice_idx/music_idx: ffmpeg input index for the voiceover/music track, or
    None if absent. sfx: [(input_index, start_seconds), ...] - each timed
    sound-effect clip is delayed to its point in the timeline via `adelay`,
    then mixed in alongside voice/music.

    - nothing at all: (None, None) - caller adds -an
    - exactly one raw source (voice or music alone) and no sfx: mapped or
      filtered directly, no amix wrapper needed (kept as a fast path so the
      common single-source case stays a one-filter graph)
    - anything else (2+ sources, or any sfx present): every source becomes a
      named pad, combined via amix. music is ducked under voice via
      sidechaincompress when both are present - the "voiceover ducking"
      this pipeline's release notes always claimed but never implemented
      until real music-generation support existed.

    The voiceover is as long as the picture, so with one the mix ends with it. Without one
    the mix is padded with silence and compose() cuts it at the end of the picture.
    """
    sfx = sfx or []

    if voice_idx is None and music_idx is None and not sfx:
        return None, None
    if voice_idx is not None and music_idx is None and not sfx:
        return None, f"{voice_idx}:a"
    if voice_idx is None and music_idx is not None and not sfx:
        return f"[{music_idx}:a]volume=0.35,apad[aout]", "[aout]"

    parts: list[str] = []
    pads: list[str] = []
    weights: list[str] = []

    if voice_idx is not None:
        parts.append(f"[{voice_idx}:a]anull[voice]")
        pads.append("voice")
        weights.append("1.0")

    if music_idx is not None:
        if voice_idx is not None:
            parts.append(f"[{music_idx}:a]volume=0.5[music_pre]")
            parts.append(
                f"[music_pre][{voice_idx}:a]sidechaincompress="
                "threshold=0.05:ratio=8:attack=5:release=400[music_ducked]"
            )
            pads.append("music_ducked")
            weights.append("0.8")
        else:
            parts.append(f"[{music_idx}:a]volume=0.35[music_only]")
            pads.append("music_only")
            weights.append("1.0")

    for i, (idx, start) in enumerate(sfx):
        delay_ms = max(0, round(start * 1000))
        label = f"sfx{i}"
        parts.append(f"[{idx}:a]adelay={delay_ms}|{delay_ms},volume=0.9[{label}]")
        pads.append(label)
        weights.append("1.0")

    inputs = "".join(f"[{p}]" for p in pads)
    length, pad = ("first", "") if voice_idx is not None else ("longest", ",apad")
    parts.append(
        f"{inputs}amix=inputs={len(pads)}:duration={length}:weights={' '.join(weights)}{pad}[aout]"
    )
    return ";".join(parts), "[aout]"


async def compose(
    script: dict,
    video_path: str | None,
    audio_path: str | None,
    output_dir: str,
    music_path: str | None = None,
    sfx_clips: list[dict] | None = None,
    voice_durations: list[float] | None = None,
) -> dict:
    """Compose final .mp4 from recording + optional voiceover + music + sfx + title card.

    music_path is mixed under the voiceover with sidechain ducking (music
    volume drops while narration is speaking) when both are present; at a
    fixed low volume with no ducking when there's music but no voiceover.
    sfx_clips (from pipeline.sfx.resolve_all_sfx) is a list of
    {"audio_path": str, "start": float} - each clip is delayed to its
    timestamp and mixed in alongside voice/music.
    voice_durations (true per-say TTS lengths, in say-step order) is passed
    through to generate_subtitles so captions end at end-of-speech while
    page boundaries still hold through the alignment pad.

    ## Return Format
    {"success": bool, "mp4_path": str | None, "poster_path": str | None, "vtt_path": str | None, "srt_path": str | None, "message": str}
    """
    out_dir = Path(output_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    output = out_dir / "final.mp4"
    title = " ".join(str(script.get("title") or "Demo Video").split())

    if not video_path or not Path(video_path).exists():
        return {
            "success": False,
            "error": "No recording to compose",
            "suggestions": ["Run recording stage first"],
        }

    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        return {
            "success": False,
            "error": "FFmpeg not found - cannot compose video",
            "suggestions": [
                "Install FFmpeg: scoop install ffmpeg",
                "Install FFmpeg: winget install ffmpeg",
            ],
        }

    audio_file = Path(audio_path) if audio_path and Path(audio_path).exists() else None
    music_file = Path(music_path) if music_path and Path(music_path).exists() else None
    sfx_files = [
        (Path(c["audio_path"]), float(c["start"]))
        for c in (sfx_clips or [])
        if c.get("audio_path") and Path(c["audio_path"]).exists()
    ]

    title_file = out_dir / ".title.txt"
    try:
        title_file.write_text(title, encoding="utf-8")
        cmd = [ffmpeg, "-y", "-loglevel", "error", "-i", str(Path(video_path).resolve())]

        next_input = 1
        voice_idx = None
        music_idx = None
        sfx_idx_starts: list[tuple[int, float]] = []
        if audio_file:
            cmd += ["-i", str(audio_file.resolve())]
            voice_idx = next_input
            next_input += 1
        if music_file:
            cmd += ["-i", str(music_file.resolve())]
            music_idx = next_input
            next_input += 1
        for sfx_path, start in sfx_files:
            cmd += ["-i", str(sfx_path.resolve())]
            sfx_idx_starts.append((next_input, start))
            next_input += 1

        cmd += [
            "-c:v",
            "libx264",
            "-preset",
            "medium",
            "-crf",
            "23",
        ]
        if _FONT_PATH:
            # fontfile= bypasses fontconfig's default-font lookup entirely -
            # required on Windows (see _find_font()). Escape backslashes and
            # the drive-letter colon per FFmpeg filtergraph syntax.
            # The title comes from a file: quotes, commas and % in it would
            # otherwise be read as filter syntax.
            safe_font = _FONT_PATH.replace("\\", "/").replace(":", r"\:")
            drawtext = (
                f"drawtext=fontfile='{safe_font}':textfile={title_file.name}:expansion=none:"
                "fontsize=24:fontcolor=white:x=10:y=10"
            )
            cmd += ["-vf", drawtext]
        else:
            logger.warning("No usable font found for drawtext - composing without a title overlay")

        audio_graph, audio_map = _build_audio_graph(voice_idx, music_idx, sfx_idx_starts)
        if audio_graph:
            cmd += ["-filter_complex", audio_graph]
        cmd += ["-map", "0:v"]
        if audio_map:
            cmd += ["-map", audio_map, "-c:a", "aac", "-b:a", "128k"]
            if voice_idx is None:
                cmd += ["-shortest"]
        else:
            cmd += ["-an"]
        cmd += [
            "-pix_fmt",
            "yuv420p",
            # Without faststart, FFmpeg writes the moov atom (container
            # metadata, including duration) at the END of the file. Browsers'
            # <video> elements typically can't report duration or seek until
            # that's been read, showing "0:00" for what's actually a full-
            # length video - this is exactly what surfaced as "success, but
            # the video is 0 seconds" in the Depot player.
            "-movflags",
            "+faststart",
            str(output),
        ]
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            cwd=out_dir,  # the title file is given by name only
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        try:
            _, stderr = await asyncio.wait_for(proc.communicate(), timeout=300)
        except TimeoutError:
            proc.kill()
            await proc.wait()
            raise
        if proc.returncode != 0:
            logger.error("FFmpeg failed: %s", stderr.decode(errors="replace")[-500:])
            return {
                "success": False,
                "error": f"Composition failed (FFmpeg exit {proc.returncode})",
                "suggestions": ["Check source video file exists and is valid"],
            }

        # Generate subtitles & poster thumbnail
        vtt_path, srt_path = generate_subtitles(
            script.get("steps", []), out_dir, segment_durations=voice_durations
        )
        poster_path = await extract_poster(output, out_dir)

        return {
            "success": True,
            "mp4_path": str(output),
            "poster_path": str(poster_path) if poster_path else None,
            "vtt_path": str(vtt_path) if vtt_path else None,
            "srt_path": str(srt_path) if srt_path else None,
            "message": "Composition complete",
        }
    except FileNotFoundError:
        return {
            "success": False,
            "error": "FFmpeg binary not found at resolved path",
            "suggestions": ["Reinstall FFmpeg: scoop install ffmpeg"],
        }
    except TimeoutError:
        return {"success": False, "error": "Composition timed out after 5 minutes"}
    except Exception as e:
        return {"success": False, "error": str(e)}
    finally:
        title_file.unlink(missing_ok=True)
