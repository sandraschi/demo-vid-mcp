"""Settings: .env loading, the data folder, and the addresses of the helper servers."""

import hashlib
import logging
import os
import re
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

logger = logging.getLogger("demo-vid-mcp.config")

# The .env that the 0.3.0 installer put in resources: a copy of its .env.example, not settings
# of the user. The update replaces .env.example, so the two can no longer be compared.
_SHIPPED_ENV_SHA256 = "0d232af4b8a13e5a83f79f50c80c8c32b82585ac8bf9d30567171c783a57affd"


def _checkout_root() -> Path | None:
    """The repo folder when running from a git checkout, else None (installed app, .mcpb)."""
    if getattr(sys, "frozen", False):
        return None
    root = Path(__file__).resolve().parents[2]
    return root if (root / ".git").exists() else None


def _home_dir() -> Path:
    """Folder for .env, videos and the queue.

    A checkout keeps them in the repo. The installed app and the .mcpb bundle use the
    user's Videos folder: their own folders are replaced on every update, and what an
    AI app writes to %LOCALAPPDATA% can be invisible to the desktop app.
    """
    return _checkout_root() or Path.home() / "Videos" / "demo-vid-mcp"


def _load_env_file(candidates: list[Path] | None = None) -> None:
    """Load the first existing .env into the process environment.

    Runs before the Config class body: its defaults read the environment once, at import.
    Variables that are already set win over the file.
    """
    if candidates is None:
        candidates = [_home_dir() / ".env"]
    for c in candidates:
        if c.exists():
            load_dotenv(c)
            return


def adopt_old_install(install_dir: Path, home: Path) -> list[str]:
    """Move videos and settings of version 0.3 out of the install folder.

    0.3 kept them beside the program. Existing files in `home` are never overwritten:
    a folder that is already there keeps its content and the old one stays where it is.
    """
    moved = []
    old_data, new_data = install_dir / "data", home / "data"
    old_env, example = (
        install_dir / "resources" / ".env",
        install_dir / "resources" / ".env.example",
    )
    try:
        if old_data.is_dir() and not new_data.exists():
            home.mkdir(parents=True, exist_ok=True)
            shutil.move(str(old_data), str(new_data))
            moved.append("data")
        if old_env.is_file() and not (home / ".env").exists():
            content = old_env.read_bytes()
            shipped = hashlib.sha256(content).hexdigest() == _SHIPPED_ENV_SHA256
            if not shipped and not (example.is_file() and content == example.read_bytes()):
                home.mkdir(parents=True, exist_ok=True)
                shutil.move(str(old_env), str(home / ".env"))
                moved.append(".env")
    except OSError as e:
        logger.warning("Could not move the files of an older version from %s: %s", install_dir, e)
    return moved


if getattr(sys, "frozen", False):  # <install dir>/resources/demo-vid-mcp-backend.exe
    adopt_old_install(Path(sys.executable).resolve().parent.parent, _home_dir())
_load_env_file()


def _data_dir() -> str:
    """DEMO_VID_DATA_DIR; a relative path starts at the home folder, not at the current one."""
    return str(_home_dir() / os.getenv("DEMO_VID_DATA_DIR", "data"))


def _service(name: str, default: str) -> str | None:
    """Address of an optional helper server. An empty value in .env switches it off."""
    return os.getenv(name, default).rstrip("/") or None


_REPO_NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*")


def is_repo_name(name: object) -> bool:
    """True for a plain folder name. Repo names become paths, so no separators and no '..'."""
    return (
        isinstance(name, str)
        and bool(_REPO_NAME.fullmatch(name))
        and ".." not in name
        and not name.endswith(".")
    )


def bad_repo_name(name: object) -> dict:
    """The answer to a name that is_repo_name() refuses."""
    return {
        "success": False,
        "error": f"'{name}' is not a valid repo name",
        "suggestions": [
            "Use the folder name only, e.g. 'chitchat': letters, digits, '-', '_', '.'"
        ],
    }


@dataclass
class Config:
    host: str = os.getenv("HOST", "127.0.0.1")
    backend_port: int = int(os.getenv("PORT", "11134"))
    log_level: str = os.getenv("DEMO_VID_LOG_LEVEL", "info")
    data_dir: str = _data_dir()
    repos_root: Path = Path(os.getenv("DEMO_VID_REPOS_ROOT", "D:/Dev/repos"))

    # All *_mcp_url fields below must be the target server's FULL MCP endpoint
    # URL (e.g. "http://127.0.0.1:10793/mcp"), not just host:port - they're
    # used with fastmcp.Client, which speaks the real MCP protocol, since
    # fleet servers do NOT share a uniform REST tool-call shortcut.
    # speech_mcp_url and songgeneration_mcp_url are exceptions to the "full
    # MCP endpoint" rule above - both are called over their plain REST APIs
    # (httpx directly), not fastmcp.Client, so these are just the REST base
    # (e.g. "http://127.0.0.1:10909", no /mcp suffix).
    speech_mcp_url: str | None = _service("SPEECH_MCP_URL", "http://127.0.0.1:10909")
    songgeneration_mcp_url: str | None = _service(
        "SONGGENERATION_MCP_URL", "http://127.0.0.1:10885"
    )
    sfx_mcp_url: str | None = _service("SFX_MCP_URL", "http://127.0.0.1:11120/mcp")
    vfx_mcp_url: str | None = _service("VFX_MCP_URL", "http://127.0.0.1:11122/mcp")
    blender_mcp_url: str | None = os.getenv("BLENDER_MCP_URL")
    gimp_mcp_url: str | None = os.getenv("GIMP_MCP_URL")
    resolve_mcp_url: str | None = os.getenv("DAVINCI_RESOLVE_MCP_URL")
    stems_mcp_url: str | None = os.getenv("STEMS_MCP_URL")
    resonite_mcp_url: str | None = os.getenv("RESONITE_MCP_URL")

    # Desktop-capture mode (native app driven live by its MCP server, e.g. Blender/Resonite)
    windows_computer_use_mcp_url: str | None = os.getenv("WINDOWS_COMPUTER_USE_MCP_URL")
    obs_mcp_url: str | None = os.getenv("OBS_MCP_URL")


config = Config()
