# AGENTS.md — demo-vid-mcp

## What this does

Demo video pipeline for fleet repos. Orchestrates Playwright recording, speech-mcp TTS, and FFmpeg/Resolve composition.

## Key files

| File | Purpose |
|------|---------|
| `src/demo_vid_mcp/server.py` | FastMCP server, tool registrations |
| `src/demo_vid_mcp/app.py` | FastAPI REST app (webapp backend) |
| `src/demo_vid_mcp/pipeline/` | Pipeline stages (recorder, voiceover, composer, script) |
| `src/demo_vid_mcp/tools/` | MCP tool implementations |
| `webapp/src/App.tsx` | SPA with 10 nav entries / 12 page components |

## Ports

Backend: 11134, Frontend: 11135

## Quick start

```powershell
just bootstrap
just serve
```


## Fleet rules: line endings and branches

- Line endings are LF only (UTF-8, no BOM); only `.bat` and `.cmd` keep CRLF. The repo's
  `.gitattributes` (`* text=auto eol=lf`) and `.editorconfig` enforce this; do not remove or
  loosen them. If a tool wrote CRLF, convert your own files back to LF before committing, and
  never commit a whole-file line-ending diff.
- One trunk: work on the default branch. Do not leave `agent/*`, feature or WIP branches behind.
  If a risky change needs isolation, use a short-lived branch or worktree, rebase it onto the
  trunk, merge it and delete it before you finish.
- Before pushing, `git fetch` and rebase onto the remote trunk. Never force-push the trunk.
- Full rules: `mcp-central-docs/templates/agent_kit/AGENTS.md` and
  `mcp-central-docs/standards/GIT_AND_GITHUB.md`.
