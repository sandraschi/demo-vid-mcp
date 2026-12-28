# Configuration

`.env` is optional; everything has a default. It is read from the repo folder when run from
source, and from `Videos\demo-vid-mcp` in your user folder by the installed app and the
`.mcpb` extension. A template lives at `.env.example`. Variables that are already set win over
the file. Restart the backend after a change.

Versions up to 0.3.0 kept `.env` and `data` in the program folder; the installed app moves them
to `Videos\demo-vid-mcp` once, unless that folder already has its own.

## Environment Variables

| Variable | Default | Description |
|----------|---------|-------------|
| `HOST` | `127.0.0.1` | Backend bind address |
| `PORT` | `11134` | Backend port with `--serve`. The installed app always uses 11355 |
| `MCP_TRANSPORT` | `stdio` | `http` starts the web server, like `--serve`; `--stdio` always wins |
| `MCP_PORT` | (none) | Backend port; also starts the web server. Wins over `PORT` |
| `DEMO_VID_DATA_DIR` | `data` | Videos, scripts and the queue. A relative path starts at the folder of `.env` |
| `DEMO_VID_LOG_LEVEL` | `info` | Logging level |
| `DEMO_VID_REPOS_ROOT` | `D:/Dev/repos` | Fleet repos root, for README-aware script drafting |
| `SPEECH_MCP_URL` | `http://127.0.0.1:10909` | speech-mcp endpoint (REST base) - voiceover narration |
| `SONGGENERATION_MCP_URL` | `http://127.0.0.1:10885` | songgeneration-mcp endpoint (REST base) - background music generation. Aggregates Lyria 3 Pro/ACE-Step/Stable Audio/Studio SG2, tried in order |
| `SFX_MCP_URL` | `http://127.0.0.1:11120/mcp` | sfx-mcp `/mcp` endpoint - timed sound effects via FreeSound CC0. Requires sfx-mcp's own `FREESOUND_API_KEY` |
| `VFX_MCP_URL` | `http://127.0.0.1:11122/mcp` | vfx-mcp `/mcp` endpoint - real crossfade/wipe/slide transitions between recorded pages |
| `BLENDER_MCP_URL` | (optional) | blender-mcp `/mcp` endpoint - desktop-capture mode |
| `GIMP_MCP_URL` | (optional) | gimp-mcp `/mcp` endpoint |
| `DAVINCI_RESOLVE_MCP_URL` | (optional) | davinci-resolve-mcp `/mcp` endpoint |
| `STEMS_MCP_URL` | (optional) | stems-mcp `/mcp` endpoint - audio stem *separation*, not generation (not currently wired into any pipeline stage) |
| `RESONITE_MCP_URL` | (optional) | resonite-mcp `/mcp` endpoint - desktop-capture mode |
| `WINDOWS_COMPUTER_USE_MCP_URL` | (optional) | windows-computer-use-mcp `/mcp` endpoint - window focus for desktop-capture mode |
| `OBS_MCP_URL` | (optional) | obs-mcp `/mcp` endpoint - desktop-capture mode recording |

The first four are used when they answer; an empty value switches the service off.
`SPEECH_MCP_URL`/`SONGGENERATION_MCP_URL` are called over plain REST (no `/mcp` suffix); every other
`*_MCP_URL` is called via the real MCP protocol (`fastmcp.Client`) and needs the full `/mcp` endpoint URL.
