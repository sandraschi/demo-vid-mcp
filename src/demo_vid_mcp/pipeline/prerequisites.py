"""What recording needs on this computer: Node.js, Playwright with Chromium, FFmpeg."""

from __future__ import annotations

import asyncio
import os
import shutil
import subprocess
from pathlib import Path

from demo_vid_mcp.pipeline import composer
from demo_vid_mcp.pipeline.recorder import CAPTURE_SCRIPT


def _playwright_folders() -> list[Path]:
    """Where `require("playwright")` finds the package from the capture script."""
    above = CAPTURE_SCRIPT.resolve().parents
    folders = [p / "node_modules" for p in above]
    folders.append(above[3] / "webapp" / "node_modules")  # <checkout>/webapp
    npm = shutil.which("npm")
    if npm:
        try:
            r = subprocess.run(
                [npm, "root", "-g"],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=10,
            )
            if r.returncode == 0 and r.stdout.strip():
                folders.append(Path(r.stdout.strip()))
        except (OSError, subprocess.TimeoutExpired):
            pass
    return folders


def find_playwright() -> Path | None:
    """The node_modules folder that holds Playwright, or None."""
    for folder in _playwright_folders():
        if (folder / "playwright" / "package.json").is_file():
            return folder
    return None


def _chromium_installed() -> bool:
    browsers = os.environ.get("PLAYWRIGHT_BROWSERS_PATH")
    base = (
        Path(browsers)
        if browsers and browsers != "0"
        else Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".cache") / "ms-playwright"
    )
    return any(base.glob("chromium*"))


def check() -> list[dict]:
    """Each requirement with its state and how to install it."""
    return [
        {
            "name": "Node.js",
            "ok": shutil.which("node") is not None,
            "fix": "Install Node.js: winget install OpenJS.NodeJS.LTS",
        },
        {
            "name": "Playwright",
            "ok": find_playwright() is not None,
            "fix": "Install Playwright: npm install -g playwright",
        },
        {
            "name": "Chromium for Playwright",
            "ok": _chromium_installed(),
            "fix": "Install its browser: npx playwright install chromium",
        },
        {
            "name": "FFmpeg",
            "ok": composer.find_ffmpeg() is not None,
            "fix": "Install FFmpeg: winget install Gyan.FFmpeg, then restart this app",
        },
    ]


async def missing_for_recording(desktop_mode: bool = False) -> list[dict]:
    """The requirements that are not met. Desktop capture records with OBS, not Playwright."""
    checks = await asyncio.to_thread(check)
    return [c for c in checks if not c["ok"] and (not desktop_mode or c["name"] == "FFmpeg")]
