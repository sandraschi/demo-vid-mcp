"""Tool: demo_vid_refine - re-generate with tweaks."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Annotated

import yaml
from pydantic import Field

from demo_vid_mcp.config import config
from demo_vid_mcp.server import mcp

_FORMS = [
    "wait to 4 (seconds, for every step that has a wait)",
    "voice to sky",
    "say: New text for the last step",
    "add step: Text of a new narrated step before the end",
]


def _find_repo(video_name: str) -> str | None:
    """The depot folder for a video or repo name: an exact match, or '<repo>-<video>'.

    Never a partial match: 'docker-mcp' used to become 'docker', and the first folder
    with that word in its name was changed and recorded again.
    """
    base = Path(config.data_dir) / "videos"
    if not base.is_dir():
        return None
    repos = [d.name for d in base.iterdir() if (d / "narration.yaml").is_file()]
    name = video_name.strip()
    if name in repos:
        return name
    for repo in repos:
        if (
            name.startswith(f"{repo}-")
            and (base / repo / f"{name.removeprefix(f'{repo}-')}.mp4").is_file()
        ):
            return repo
    return None


def apply_feedback(script: dict, feedback: str) -> list[str]:
    """Change the script as asked. Returns what was changed; empty when nothing was understood."""
    steps = script.get("steps") or []
    changes = []

    # The text after "say:" is for the narrator: do not look for "wait 5" in it.
    text_match = re.search(
        r"\b(say|narrate|add step|append step)\s*:\s*(.+)", feedback, re.I | re.S
    )
    orders = feedback[: text_match.start()] if text_match else feedback

    wait_match = re.search(
        r"\b(?:wait|timing|pause)\s*(?:to|of|=)?\s*(\d+(?:\.\d+)?)", orders, re.I
    )
    if wait_match:
        wait = float(wait_match.group(1))
        for step in steps:
            if "wait" in step:
                step["wait"] = wait
        changes.append(f"wait {wait:g} s")

    voice_match = re.search(r"\bvoice\s*(?:to|=)\s*['\"]?(\w+)", orders, re.I)
    if voice_match:
        script["voice"] = voice_match.group(1).lower()
        changes.append(f"voice {script['voice']}")

    if text_match:
        verb, text = text_match.group(1).lower(), text_match.group(2).strip().strip("'\"")
        if "step" in verb:
            at = len(steps) - 1 if steps and steps[-1].get("action") == "end" else len(steps)
            steps.insert(at, {"action": "hold", "wait": 2, "say": text})
            changes.append("one step added")
        elif steps:
            steps[-1]["say"] = text
            changes.append("text of the last step")

    script["steps"] = steps
    return changes


@mcp.tool()
async def demo_vid_refine(
    video_name: Annotated[
        str,
        Field(
            description="Name of the video or repo to refine (e.g. 'chitchat' or 'chitchat-final')."
        ),
    ],
    feedback: Annotated[
        str,
        Field(
            description="What to change: 'wait to 4', 'voice to sky', 'say: <text>' (last step), "
            "'add step: <text>'. Several can be combined."
        ),
    ],
) -> dict:
    """Change the saved narration script of a video and record it again.

    Understands a fixed set of instructions (see feedback). When none is found, nothing is
    changed or recorded. For anything else, edit the script and pass it to demo_vid_generate.

    ## Return Format
    {"success": bool, "message": str, "changes": list[str], "video_path": str | None, "error": str | None}

    ## Examples
    await demo_vid_refine(video_name="chitchat", feedback="Increase wait to 4 seconds")
    await demo_vid_refine(video_name="chitchat", feedback="voice to sky, say: Thanks for watching.")
    """
    from demo_vid_mcp.tools.generate import demo_vid_generate

    repo = _find_repo(video_name)
    if repo is None:
        return {
            "success": False,
            "error": f"No existing narration script found for '{video_name}'",
            "suggestions": [
                "See demo_vid_list for the names of the produced videos",
                "Run demo_vid_generate first to establish an initial recording and script",
            ],
        }

    script_path = Path(config.data_dir) / "videos" / repo / "narration.yaml"
    try:
        script = yaml.safe_load(script_path.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError) as e:
        return {"success": False, "error": f"Failed to read the narration script: {e}"}

    changes = apply_feedback(script, feedback)
    if not changes:
        return {
            "success": False,
            "error": "The feedback contains no instruction this tool understands. Nothing was changed.",
            "suggestions": _FORMS,
        }

    # demo_vid_generate saves the script once it is valid.
    result = await demo_vid_generate(
        repo=repo, script_yaml=yaml.dump(script, default_flow_style=False, allow_unicode=True)
    )
    result["changes"] = changes
    if result.get("success"):
        result["message"] = f"Recorded {repo} again: {', '.join(changes)}"
    return result
