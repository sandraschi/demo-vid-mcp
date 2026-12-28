"""Tool: demo_vid_generate - full pipeline orchestration."""

from __future__ import annotations

import asyncio
import logging
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Annotated
from urllib.parse import urlparse

import httpx
from fastmcp import Context
from pydantic import Field

from demo_vid_mcp.config import bad_repo_name, config, is_repo_name
from demo_vid_mcp.pipeline.composer import compose
from demo_vid_mcp.pipeline.desktop_capture import record_desktop
from demo_vid_mcp.pipeline.music import DEFAULT_MUSIC_PROMPT, generate_background_music
from demo_vid_mcp.pipeline.prerequisites import missing_for_recording
from demo_vid_mcp.pipeline.recorder import record
from demo_vid_mcp.pipeline.script import default_script, validate_script
from demo_vid_mcp.pipeline.sfx import resolve_all_sfx
from demo_vid_mcp.pipeline.voiceover import (
    PAGE_GAP_S,
    align_script_waits,
    assemble_voiceover,
    generate_voiceover,
)
from demo_vid_mcp.server import mcp

logger = logging.getLogger("demo-vid-mcp.tools.generate")


def _load_frontend_ports() -> dict[str, int]:
    """Read frontend ports from WEBAPP_PORTS.md."""
    ports_path = config.repos_root / "mcp-central-docs" / "operations" / "WEBAPP_PORTS.md"
    if not ports_path.exists():
        return {}
    result = {}
    for line in ports_path.read_text(encoding="utf-8").splitlines():
        m = re.match(
            r"\|\s*(\d+)\s*\|\s*([\w-]+(?:-mcp|_mcp)?)\s*\|\s*(.*\b(Frontend|frontend|dashboard frontend)\b.*)",
            line,
        )
        if m:
            repo, port = m.group(2), int(m.group(1))
            if repo not in result:
                result[repo] = port
    return result


def _frontend_port(repo: str) -> int | None:
    """The repo's webapp port: from its own start config, else from the port registry."""
    start_config = config.repos_root / repo / "fleet-start.config.ps1"
    if start_config.is_file():
        m = re.search(
            r"^\s*FrontendPort\s*=\s*(\d+)",
            start_config.read_text(encoding="utf-8", errors="replace"),
            re.MULTILINE,
        )
        if m and int(m.group(1)):
            return int(m.group(1))
    return _load_frontend_ports().get(repo)


async def _is_reachable(url: str, timeout: float = 3) -> bool:
    try:
        async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
            return (await client.get(url)).status_code < 400
    except (httpx.HTTPError, httpx.InvalidURL):
        return False


def _stop_hung_webapp(repo_dir: Path, port: int) -> None:
    """Stop a hung earlier start of this repo's webapp.

    Only a process that was started from the repo's own folder: anything else on the port is
    somebody else's program. Folder and port travel as environment variables, not as script text.
    """
    script = (
        "Get-NetTCPConnection -State Listen -LocalPort $env:DV_PORT -ErrorAction SilentlyContinue | "
        "Select-Object -ExpandProperty OwningProcess -Unique | ForEach-Object { "
        '$p = Get-CimInstance Win32_Process -Filter "ProcessId=$_"; '
        "if ($p.CommandLine -and $p.CommandLine.Replace('/', '\\').ToLower().Contains($env:DV_DIR)) "
        "{ Stop-Process -Id $_ -Force -ErrorAction SilentlyContinue } }"
    )
    try:
        subprocess.run(
            ["powershell.exe", "-NoProfile", "-Command", script],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=20,
            env={
                **os.environ,
                "DV_PORT": str(port),
                "DV_DIR": f"{str(repo_dir.resolve()).lower()}{os.sep}",
            },
        )
    except (OSError, subprocess.TimeoutExpired) as e:
        logger.warning("Could not check port %d: %s", port, e)


async def _ensure_target_running(repo: str, base_url: str) -> bool:
    """True when the target answers. Starts the repo's backend and frontend if it does not."""
    if await _is_reachable(base_url):
        return True

    parsed = urlparse(base_url)
    frontend_port = parsed.port
    repo_dir = config.repos_root / repo
    if parsed.hostname not in ("127.0.0.1", "localhost") or not frontend_port:
        return False  # not a program this server can start
    if not repo_dir.is_dir():
        logger.warning("Repo dir not found: %s", repo_dir)
        return False

    await asyncio.to_thread(_stop_hung_webapp, repo_dir, frontend_port)
    # 1. Start backend
    start_ps1 = repo_dir / "start.ps1"
    if start_ps1.exists():
        logger.info("Starting %s backend via start.ps1...", repo)
        _proc = await asyncio.create_subprocess_exec(  # noqa: F841
            "powershell.exe",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(start_ps1),
            "-Headless",
            "-BackendOnly",
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,  # not PIPE: nobody reads it, and a full pipe stops the target
            stderr=subprocess.DEVNULL,
        )
    elif uv := shutil.which("uv"):
        logger.info("Starting %s backend directly...", repo)
        _proc = await asyncio.create_subprocess_exec(  # noqa: F841
            uv,
            "run",
            "python",
            "-m",
            repo.replace("-", "_"),
            "--serve",
            cwd=repo_dir,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

    # 2. Start frontend (Vite dev server)
    webapp_dirs = ["webapp", "web_sota", "frontend"]
    for wd in webapp_dirs:
        webapp_dir = repo_dir / wd
        if webapp_dir.exists() and (webapp_dir / "package.json").exists():
            path = os.pathsep.join(
                [
                    str(Path.home() / ".bun" / "bin"),
                    os.environ.get("PATH", ""),
                    "C:/Program Files/nodejs",
                ]
            )
            bun, npm = shutil.which("bun", path=path), shutil.which("npm", path=path)
            if bun:
                command = [bun, "run", "dev", "--port", str(frontend_port)]
            elif npm:
                command = [npm, "run", "dev", "--", "--port", str(frontend_port)]
            else:
                logger.warning("Neither bun nor npm found - cannot start the %s webapp", repo)
                return False
            logger.info("Starting %s frontend (Vite) from %s...", repo, wd)
            _proc = await asyncio.create_subprocess_exec(  # noqa: F841
                *command,
                cwd=webapp_dir,
                env={**os.environ, "PATH": path},
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            break

    # 3. Wait until it answers (up to 90 tries - Vite cold start after backend autostart)
    for i in range(90):
        await asyncio.sleep(1)
        if await _is_reachable(base_url, timeout=2):
            logger.info("Target %s is now reachable on %s (attempt %d/90)", repo, base_url, i + 1)
            return True

    logger.warning("Target %s did not come up on %s", repo, base_url)
    return False


def _resolve_base_url(repo: str, base_url: str | None) -> str | None:
    """The webapp's address, or None when no port is known for this repo."""
    if base_url:
        base_url = base_url.strip().rstrip("/")
        return base_url if "://" in base_url else f"http://{base_url}"
    port = _frontend_port(repo)
    return f"http://127.0.0.1:{port}" if port else None


def _resolve_urls(script: dict, base_url: str) -> dict:
    """Prefix relative URLs in script steps with the base URL."""
    for step in script.get("steps", []):
        url = step.get("url", "")
        if url and not url.startswith("http"):
            step["url"] = f"{base_url}{url}"
    return script


def _is_desktop_capture(script: dict) -> bool:
    """True if this script drives a native app window (Blender/Resonite/...)
    instead of recording a fleet webapp. Set explicitly via the top-level
    `desktop_capture` flag, or inferred from an `mcp_call` step being present."""
    if script.get("desktop_capture"):
        return True
    return any(step.get("action") == "mcp_call" for step in script.get("steps", []))


@mcp.tool()
async def demo_vid_generate(
    repo: Annotated[str, Field(description="Repository name (e.g. 'chitchat').")],
    script_yaml: Annotated[
        str | None, Field(description="Optional YAML narration script. Defaults to auto-generated.")
    ] = None,
    base_url: Annotated[
        str | None,
        Field(
            description="Target webapp URL (e.g. 'http://127.0.0.1:10975'). Auto-detected from port registry if omitted."
        ),
    ] = None,
    theme: Annotated[
        str | None,
        Field(
            description="Video theme: 'dark' or 'light'. Unset: the script's own theme, else dark."
        ),
    ] = None,
    aspect_ratio: Annotated[
        str | None,
        Field(
            description="'16:9' (desktop) or '9:16' (mobile vertical). Unset: the script's own, else 16:9."
        ),
    ] = None,
    resolution: Annotated[
        str | None,
        Field(description="'720p' or '1080p'. Unset: the script's own, else 720p."),
    ] = None,
    page_config: Annotated[
        dict[str, str] | None,
        Field(
            description="Optional {page name: 'skip'|'show'|'detail'} overrides for the "
            "auto-drafted script (ignored if script_yaml is given). See demo_vid_list_pages."
        ),
    ] = None,
    voice: Annotated[
        str | None,
        Field(
            description="speech-mcp voice, e.g. 'heart', 'sky', 'adam'. Unset: the script's own, else heart."
        ),
    ] = None,
    music_enabled: Annotated[
        bool | None,
        Field(
            description="Generate and mix in ambient background music via songgeneration-mcp, "
            "ducked under the voiceover. Leave unset to honour the script's own bg_music."
        ),
    ] = None,
    music_prompt: Annotated[
        str | None,
        Field(description="Text prompt describing the background music's mood/style."),
    ] = None,
    ctx: Context | None = None,
) -> dict:
    """Record a narrated demo video of a webapp and compose it to an MP4.

    Runs the full pipeline: validate script → voiceover (speech-mcp) → align
    waits to true narration lengths → record → compose (FFmpeg).
    Voiceover runs first so each page holds past end-of-speech; music/sfx
    overlap with recording. Output saved to data/videos/<repo>/.
    theme="light" records the target webapp with its light-mode toggle forced
    on (bright demo); default "dark" matches fleet identity.
    aspect_ratio="9:16" generates mobile vertical video; default "16:9" is landscape desktop.

    A repo's webapp is started if it does not answer. For any other webapp, pass its
    base_url and a name of your choice as repo.

    Two recording modes, auto-detected from the script:
    - Webapp mode (default): Playwright records the repo's own webapp on its
      registered port. base_url/theme apply here.
    - Desktop-capture mode: triggered by a top-level `desktop_capture: true`
      flag or any step with `action: mcp_call` in script_yaml. OBS records a
      window-capture scene (`obs_scene`, auto-created if missing) of a native
      app (`capture_window`, e.g. "Blender" or "Resonite") while `mcp_call`
      steps actually drive that app's own MCP server live via the real MCP
      protocol - real tool calls, not a staged screen recording. Requires
      windows-computer-use-mcp + obs-mcp running, and each *_MCP_URL env var
      set to the target server's full /mcp endpoint (see DEMO_VID_MCP_PLAN.md).

    ## Return Format
    {"success": bool, "message": str, "video_path": str | None, "poster_path": str | None, "vtt_path": str | None, "stages": {...}}

    ## Examples
    await demo_vid_generate(repo="chitchat")
    await demo_vid_generate(repo="chitchat", theme="light", aspect_ratio="9:16")
    await demo_vid_generate(repo="chitchat", base_url="http://127.0.0.1:10975")
    await demo_vid_generate(repo="arxiv-mcp", page_config={"search": "detail", "logs": "skip"})
    await demo_vid_generate(repo="chitchat", music_enabled=True, music_prompt="upbeat lofi hip hop")
    await demo_vid_generate(repo="blender-mcp", script_yaml=open("data/scripts/blender-chair-demo.yaml").read())
    """
    if not repo or not repo.strip():
        return {
            "success": False,
            "error": "repo parameter is required",
            "suggestions": ["Provide a repository name, e.g. 'chitchat'"],
        }
    repo = repo.strip()
    if not is_repo_name(repo):
        return bad_repo_name(repo)
    if script_yaml:
        validated = validate_script(script_yaml)
        if not validated["success"]:
            return {"success": False, "error": validated["error"]}
        script = validated["script"]
    else:
        custom_path = config.repos_root / repo / "docs" / "demo-vid" / "narration.yaml"
        if custom_path.is_file():
            validated = validate_script(custom_path.read_text(encoding="utf-8"))
            if validated["success"]:
                script = validated["script"]
                logger.info("Using repo narration script: %s", custom_path)
            else:
                logger.warning(
                    "Invalid %s: %s - falling back to default_script",
                    custom_path,
                    validated.get("error"),
                )
                script = default_script(repo, page_config)
        else:
            script = default_script(repo, page_config)

    # Only override what the caller actually specified. A saved script carries its own
    # voice, format, theme and music; forcing the tool defaults here silently disabled
    # music, and turned a vertical video into a horizontal one on every rebuild.
    chosen = {
        "aspect_ratio": (aspect_ratio, "16:9", ("16:9", "9:16")),
        "resolution": (resolution, "720p", ("720p", "1080p")),
        "theme": (theme, "dark", ("dark", "light")),
        "voice": (voice, "heart", None),
    }
    for key, (value, default, allowed) in chosen.items():
        script[key] = value or script.get(key) or default
        if allowed and script[key] not in allowed:
            return {
                "success": False,
                "error": f"Invalid {key} '{script[key]}'. Supported: {', '.join(allowed)}",
            }
    if music_enabled is not None:
        script["bg_music"] = music_enabled
    if music_prompt:
        script["music_prompt"] = music_prompt

    for step in script.get("steps", []):
        if (step.get("say") or "").strip():
            step["wait"] = step.get("wait") or 2  # a caption needs time even without a voice

    desktop_mode = _is_desktop_capture(script)
    missing = await missing_for_recording(desktop_mode)
    if missing:
        return {
            "success": False,
            "error": f"Cannot record yet, missing: {', '.join(m['name'] for m in missing)}",
            "suggestions": [m["fix"] for m in missing],
        }

    if not desktop_mode:
        base = _resolve_base_url(repo, base_url)
        needs_base = any(
            s.get("url") and not s["url"].startswith("http") for s in script.get("steps", [])
        )
        if base is None and needs_base:
            return {
                "success": False,
                "error": f"No web address known for '{repo}'",
                "suggestions": [
                    "Pass base_url, e.g. base_url='http://127.0.0.1:3080'",
                    f"Known are repos under {config.repos_root} with a fleet-start.config.ps1 "
                    "or an entry in the port registry",
                ],
            }
        script = _resolve_urls(script, base or "")

    video_dir = Path(config.data_dir) / "videos" / repo
    video_dir.mkdir(parents=True, exist_ok=True)

    # Save the narration script alongside the video for rebuild
    import yaml

    script_path = video_dir / "narration.yaml"
    script_path.write_text(
        yaml.dump(script, default_flow_style=False, allow_unicode=True), encoding="utf-8"
    )

    if not desktop_mode:
        # Pre-check the first URL anywhere in the script, not just step 0: a
        # tour can open with a text overlay and navigate later, and then the
        # auto-start never ran (japanophile failed exactly this way).
        first_url = next((s.get("url", "") for s in script.get("steps", []) if s.get("url")), "")
        if first_url:
            if not await _ensure_target_running(repo, first_url):
                return {
                    "success": False,
                    "error": f"Target webapp not reachable at {first_url}",
                    "suggestions": [
                        f"Start the target webapp (frontend) on {first_url}",
                        "The auto-start was attempted but failed - the backend may need a manual start",
                    ],
                }

    stages = {}

    # Voiceover runs FIRST, alone: its true per-segment TTS durations decide
    # how long each page must hold. Recording used to run in parallel on the
    # script's authored `wait` guesses (2-8s), so any line longer than its
    # guess kept speaking over the NEXT page - the fixed-tick desync. Now
    # each narrated step is stretched to narration + pad before the browser
    # ever opens, so the capture advances on end-of-speech, not on a guess.
    # Music/sfx still overlap with recording (music gen can take minutes).
    voice_speed = float(script.get("voice_speed") or 1.0)
    voice_result = await generate_voiceover(
        script, str(video_dir), config.speech_mcp_url, speed=voice_speed
    )

    voice_durations = voice_result.get("segment_durations") or []
    say_count = sum(1 for s in script.get("steps", []) if (s.get("say") or "").strip())
    if voice_result.get("success") and voice_durations:
        if len(voice_durations) != say_count:
            # Partial TTS failure - durations no longer line up 1:1 with say
            # steps, so stretching waits would sync the WRONG lines to the
            # wrong pages (worse than fixed waits). Keep authored waits.
            logger.warning(
                "Skipping wait alignment: %d durations for %d say steps (partial TTS failure)",
                len(voice_durations),
                say_count,
            )
        else:
            align = align_script_waits(script, voice_durations)
            logger.info(
                "Aligned %d/%d narrated steps to TTS (video %.1fs -> %.1fs)",
                align["adjusted"],
                len(voice_durations),
                align["old_total"],
                align["new_total"],
            )
            voice_result["alignment"] = align
            # Persist the aligned script - what was actually recorded.
            script_path.write_text(
                yaml.dump(script, default_flow_style=False, allow_unicode=True), encoding="utf-8"
            )
    # Layout happens AFTER alignment: the gaps between segments are derived
    # from the final page waits, so the audio track and the picture share one
    # timeline instead of drifting apart on a fixed inter-segment silence.
    voice_result = assemble_voiceover(voice_result, script, str(video_dir), min_gap=PAGE_GAP_S)
    stages["voiceover"] = voice_result

    # resolve_all_sfx is a no-op (returns [] immediately, no network calls)
    # when the script has no `action: sfx` steps, so this is always safe to
    # kick off - no separate "sfx enabled" flag needed, the script's own
    # content is the signal. Timestamps derive from the ALIGNED waits.
    sfx_task = asyncio.create_task(
        resolve_all_sfx(script.get("steps", []), str(video_dir), config.sfx_mcp_url)
    )
    music_task = (
        asyncio.create_task(
            generate_background_music(
                script.get("music_prompt") or DEFAULT_MUSIC_PROMPT,
                float(script.get("duration_target", 30)),
                str(video_dir),
                config.songgeneration_mcp_url,
            )
        )
        if script.get("bg_music")
        else None
    )
    if desktop_mode:
        record_task = asyncio.create_task(
            record_desktop(
                script,
                str(video_dir),
                script.get("capture_window", ""),
                script.get("obs_scene", ""),
            )
        )
    else:
        record_task = asyncio.create_task(record(script, str(video_dir), theme=script["theme"]))

    record_result = await record_task
    stages["recording"] = record_result

    music_result = await music_task if music_task else None
    if music_result is not None:
        stages["music"] = music_result

    sfx_results = await sfx_task
    if sfx_results:
        stages["sfx"] = {"success": True, "count": len(sfx_results)}
    else:
        stages["sfx"] = {
            "success": True,
            "count": 0,
            "reason": "no `action: sfx` steps in the script, so nothing was requested",
        }
    stages["vfx"] = {
        "success": True,
        "transitions": bool(record_result.get("transitions")),
        "style": record_result.get("transition_style") or "cut",
        "reason": record_result.get("transition_note")
        or ("plain cuts" if not record_result.get("transitions") else ""),
    }

    if not record_result["success"]:
        return {
            "success": False,
            "error": record_result["error"],
            "stages": stages,
            "suggestions": record_result.get("suggestions")
            or [
                "Check Playwright is installed: npx playwright install chromium",
                "Check the script selectors resolve in the live app",
                "Is the target webapp running on the expected port?",
            ],
        }

    compose_result = await compose(
        script,
        record_result.get("video_path"),
        voice_result.get("audio_path"),
        str(video_dir),
        music_path=(music_result or {}).get("audio_path"),
        sfx_clips=sfx_results,
        voice_durations=voice_result.get("segment_durations"),
    )
    stages["compose"] = compose_result

    if compose_result["success"]:
        return {
            "success": True,
            "message": f"Video generated for {repo}",
            "video_path": compose_result.get("mp4_path"),
            "poster_path": compose_result.get("poster_path"),
            "vtt_path": compose_result.get("vtt_path"),
            "srt_path": compose_result.get("srt_path"),
            "stages": stages,
        }
    return {"success": False, "error": compose_result["error"], "stages": stages}
