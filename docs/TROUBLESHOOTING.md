# Troubleshooting

## Backend won't start
**Cause:** Port 11134 (from source) or 11355 (installed app) already in use
**Fix:** Close the program on that port. From source you can also change PORT in .env.
The installed app writes its start log to `%LOCALAPPDATA%\com.sandraschi.demo-vid-mcp\logs\backend-spawn.log`.

## "Cannot record yet, missing: ..."
**Cause:** Node.js, Playwright, its Chromium browser or FFmpeg is not installed
**Fix:** The message and the Dashboard name the command for each one

## Voiceover fails
**Cause:** speech-mcp not running
**Fix:** Start speech-mcp, or set SPEECH_MCP_URL in .env
Check: `curl http://localhost:10909/api/health`

## Recording fails
**Cause:** Playwright browsers not installed
**Fix:** `npx playwright install chromium`

**Cause:** the webapp to record does not answer
**Fix:** Start it yourself, or give its address (`base_url`, or the address field on the Generate page)

## Composition fails
**Cause:** FFmpeg not installed
**Fix:** `winget install Gyan.FFmpeg`

## Empty Gallery
**Cause:** No videos generated yet
**Fix:** Use `demo_vid_generate` tool to produce a video
