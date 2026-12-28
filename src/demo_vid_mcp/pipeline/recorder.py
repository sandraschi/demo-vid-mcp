"""Playwright recording stage."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlparse

from demo_vid_mcp.config import config
from demo_vid_mcp.pipeline.vfx import (
    DEFAULT_TRANSITION,
    DEFAULT_TRANSITION_DURATION,
    fit_clips,
    stitch_clips,
)

logger = logging.getLogger("demo-vid-mcp.recorder")


def _find_capture_script() -> Path | None:
    """Locate playwright-capture.js in dev (repo checkout) or packaged mode.

    `Path(__file__).resolve().parents[3]` only makes sense for a real
    source-tree layout; inside a PyInstaller-frozen backend.exe, __file__
    resolves somewhere under a temp extraction dir with no "scripts/"
    sibling, so that alone always fails once installed. The installer puts
    the script beside the backend.exe, in the app's resources folder.
    """
    candidates = [
        Path(__file__).resolve().parents[3] / "scripts" / "playwright-capture.js",
        Path(sys.executable).resolve().parent / "playwright-capture.js",
        Path(sys.executable).resolve().parent / "resources" / "playwright-capture.js",
    ]
    for c in candidates:
        if c.exists():
            return c
    return None


def _node_path_env() -> dict[str, str]:
    """Extra NODE_PATH entries so `require("playwright")` resolves even when
    playwright-capture.js runs from resources/ (no local node_modules
    ancestor to walk up to - the packaged app's install dir isn't nested
    under the dev repo). Covers a global `npm install -g playwright` if one
    exists; does not bundle Playwright/Chromium into the installer itself
    (~300MB+) - that remains a separate, deliberate packaging decision.
    """
    from demo_vid_mcp.pipeline.prerequisites import find_playwright

    env = os.environ.copy()
    folder = find_playwright()
    if folder:
        existing = env.get("NODE_PATH", "")
        env["NODE_PATH"] = os.pathsep.join([str(folder), existing]) if existing else str(folder)
    return env


async def _answers(url: str) -> bool:
    """True when something accepts connections at this address."""
    parsed = urlparse(url)
    try:
        _, writer = await asyncio.wait_for(
            asyncio.open_connection(parsed.hostname, parsed.port or 80), timeout=2
        )
        writer.close()
        return True
    except (OSError, TimeoutError):
        return False


def _capture_timeout(steps: list[dict]) -> int:
    """Playwright capture timeout, scaled to the script's own content length.

    A flat 45s was fine when scripts totaled ~15s of wait time, but
    default_script() now gives "detail" pages 6-8s each and can easily
    produce 50s+ of narrated content - the capture genuinely needs that
    long to run, plus browser launch and per-page navigation overhead.
    """
    content_seconds = sum(float(s.get("wait") or 0) for s in steps)
    pages = sum(1 for s in steps if s.get("action") == "goto")
    return max(45, round(content_seconds) + 60 + 5 * pages)


async def record(script: dict, output_dir: str, theme: str = "dark") -> dict:
    """Run Playwright to capture a .webm from a narration script.

    Uses Playwright's native video recording. Checks process exit code
    BEFORE looking for output files - prevents stale files from a
    previous run being reported as success. Kills subprocess on timeout
    to prevent hanging the pipeline.

    theme: "dark" (fleet default) or "light" - passed to the capture
    script, which forces the theme class on the target page so demo
    videos match the requested mode.

    ## Return Format
    {"success": bool, "video_path": str | None, "message": str}
    """
    steps = script.get("steps", [])

    # Nothing to record - succeed without spawning the browser. This keeps
    # the empty-script path hermetic (no node, no playwright, no Chromium),
    # so the pipeline works even on machines without the browser installed.
    if not steps:
        return {"success": True, "video_path": None, "message": "No steps - nothing to record"}

    capture_js = _find_capture_script()
    if capture_js is None:
        return {
            "success": False,
            "error": "Capture script (playwright-capture.js) not found",
            "suggestions": [
                "Dev checkout: confirm scripts/playwright-capture.js exists at the repo root",
                "Packaged app: confirm the installed resources/ directory contains "
                "playwright-capture.js (reinstall if missing)",
            ],
        }

    node = shutil.which("node")
    if node is None:
        return {
            "success": False,
            "error": "Node.js not found - it runs the browser that is recorded",
            "suggestions": ["Install Node.js: winget install OpenJS.NodeJS.LTS"],
        }

    # Fresh output directory - delete stale files from prior runs
    for pattern in ("*.webm", "*.mkv"):
        for old in Path(output_dir).glob(pattern):
            old.unlink(missing_ok=True)

    steps_file = Path(output_dir) / ".capture-steps.json"
    steps_file.write_text(json.dumps(steps), encoding="utf-8")
    output_base = str(Path(output_dir) / "recording")

    aspect = str(script.get("aspect_ratio", "16:9"))
    resolution = str(script.get("resolution", "720p"))

    capture_timeout = _capture_timeout(steps)

    logger.info(
        "Starting Playwright capture (%d steps, theme=%s, aspect=%s, res=%s, timeout=%ds)...",
        len(steps),
        theme,
        aspect,
        resolution,
        capture_timeout,
    )
    env = await asyncio.to_thread(_node_path_env)
    proc = await asyncio.create_subprocess_exec(
        node,
        str(capture_js),
        str(steps_file),
        output_base,
        theme,
        aspect,
        resolution,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        env=env,
    )

    try:
        _, stderr = await asyncio.wait_for(proc.communicate(), timeout=capture_timeout)
    except TimeoutError:
        proc.kill()
        await proc.wait()
        steps_file.unlink(missing_ok=True)
        return {
            "success": False,
            "error": f"Playwright capture timed out after {capture_timeout}s",
            "suggestions": [
                "Check the target webapp loads without errors",
                "Check Chromium can launch: npx playwright install chromium",
            ],
        }

    steps_file.unlink(missing_ok=True)
    logger.info("Playwright exited with code %d", proc.returncode)

    if proc.returncode != 0:
        err_text = (
            stderr.decode(errors="replace")[:500] if stderr else f"Exit code {proc.returncode}"
        )
        return {
            "success": False,
            "error": err_text,
            "suggestions": ["Check the target webapp is running and has actual content"],
        }

    # playwright-capture.js records one clip per page-visit segment (a run
    # of steps starting at a "goto"), listed in order in <output_base>.clips.json,
    # so real crossfade/wipe/slide transitions can run between pages instead
    # of one flat capture.
    manifest_path = Path(f"{output_base}.clips.json")
    transition = script.get("transition_style") or DEFAULT_TRANSITION
    if not config.vfx_mcp_url or not await _answers(config.vfx_mcp_url):
        transition = "none"  # known before the clips are cut: a hard cut has no overlap
    clips: list[str] = []
    segments: list[dict] = []
    if manifest_path.exists():
        try:
            segments = json.loads(manifest_path.read_text(encoding="utf-8"))
            overlap = 0 if transition == "none" else DEFAULT_TRANSITION_DURATION
            clips = await fit_clips(segments, overlap)
        except (json.JSONDecodeError, OSError) as e:
            logger.warning("Failed to read clips manifest %s: %s", manifest_path, e)
        finally:
            manifest_path.unlink(missing_ok=True)

    if not clips:
        # No manifest (older capture script, or the run produced nothing) -
        # fall back to globbing for whatever .webm exists, same as before
        # per-page clip splitting existed.
        webms = list(Path(output_dir).glob("*.webm"))
        if not webms:
            return {
                "success": False,
                "error": "Recording produced no video file",
                "suggestions": [
                    "Check Playwright is installed: npx playwright install chromium",
                    "Check the target URLs resolve in a browser",
                ],
            }
        clips = [str(webms[0])]

    used_transitions = False
    transition_style = "cut"
    transition_note = "single page-visit clip, nothing to transition"
    if len(clips) > 1:
        transition_style = "cut" if transition == "none" else transition
        stitch_result = await stitch_clips(
            clips, output_dir, config.vfx_mcp_url, transition=transition
        )
        if not stitch_result["success"]:
            return {
                "success": False,
                "error": stitch_result["error"],
                "suggestions": ["Check FFmpeg is installed - required even without vfx-mcp"],
            }
        used_transitions = bool(stitch_result.get("used_transitions"))
        if used_transitions:
            transition_note = ""
        elif script.get("transition_style") == "none":
            transition_note = "the script asks for plain cuts"
        else:
            transition_note = (
                f"vfx-mcp not reachable at {config.vfx_mcp_url or '(unset)'} "
                f"or the transition call failed; clips were hard-cut"
            )
        logger.info(
            "Stitched %d clips (transitions=%s)", len(clips), stitch_result["used_transitions"]
        )
        for clip in clips:
            if clip != stitch_result["video_path"]:
                Path(clip).unlink(missing_ok=True)
        output = Path(stitch_result["video_path"])
    else:
        output = Path(clips[0])

    size_kb = output.stat().st_size // 1024
    logger.info("Recording complete: %s (%d KB)", output.name, size_kb)
    return {
        "success": True,
        "video_path": str(output),
        "message": "Recording complete",
        "transitions": used_transitions,
        "transition_style": transition_style,
        "transition_note": transition_note,
    }
