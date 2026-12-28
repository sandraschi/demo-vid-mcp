# Installing demo-vid-mcp

> **First time?** Complete [docs/ONBOARDING.md](docs/ONBOARDING.md) before expecting live
> recording/compose calls to succeed — it covers FFmpeg, Playwright Chromium, and the
> optional speech-mcp/Ollama integrations.

## Prerequisites

| Tool | Purpose | Install |
|------|---------|---------|
| Node.js | Recording | `winget install OpenJS.NodeJS.LTS` |
| Playwright + Chromium | Recording | `npm install -g playwright`, then `npx playwright install chromium` |
| FFmpeg | Video composition | `winget install Gyan.FFmpeg` |
| uv | Options B and C only | `winget install astral-sh.uv` |
| speech-mcp | Voiceover, optional | [speech-mcp](https://github.com/sandraschi/speech-mcp) on port 10909 |

The Dashboard page shows which of these are missing.

## Option A - Desktop app (Windows)

1. Go to [Releases](https://github.com/sandraschi/demo-vid-mcp/releases/latest)
2. Download and run `demo-vid-mcp-<version>-setup.exe`

The installer is not signed. If Windows SmartScreen says "Windows protected your PC", choose
"More info", then "Run anyway". The SHA-256 of the file is in the release notes.

The installer offers to register the server in the AI apps it finds (Claude Desktop, Cursor and
others). It never changes an entry of that name that points somewhere else, and uninstalling
removes only its own entry. Silent installation: `/S`, without registration: `/S /NOMCP`.

Your videos, scripts and settings are in `Videos\demo-vid-mcp` in your user folder. Updates and
uninstalling leave them there. Version 0.3.0 kept them in the program folder; the first start of a
newer version moves them.

## Option B - Claude Desktop extension

1. Go to [Releases](https://github.com/sandraschi/demo-vid-mcp/releases/latest)
2. Download `demo-vid-mcp-<version>.mcpb`
3. Open Claude Desktop → drag the file onto the window

## Option C - From source

```bash
git clone https://github.com/sandraschi/demo-vid-mcp
cd demo-vid-mcp
uv sync
uv run python -m demo_vid_mcp --serve
```

Add to `claude_desktop_config.json`:
```json
{
  "mcpServers": {
    "demo-vid-mcp": {
      "command": "uv",
      "args": ["--directory", "C:\\path\\to\\demo-vid-mcp", "run", "python", "-m", "demo_vid_mcp"],
      "env": { "PYTHONUNBUFFERED": "1" }
    }
  }
}
```

## Verify

Ask Claude: "List all demo videos" — should return `demo_vid_list`.
