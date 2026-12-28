# Build Log

Running record of NSIS installer builds for demo-vid-mcp: what was built, what broke, and the fix.

## 2026-12-28 - v0.5.0

Built in a clean clone with `src-tauri/build.ps1` and `mcpb/pack.ps1`, after an audit against
`TAURI_PRODUCTION_PITFALLS.md` sections A to J. Shell, hooks and build script now follow docker-mcp 3.6.0.

Found and fixed before or during the build:

| Finding | Fix |
|---|---|
| `free_port` ended whichever program held port 11134, even with administrator rights | Own port 11355; only a leftover `demo-vid-mcp-backend.exe` is ended, and only when the port is taken |
| Only the PyInstaller launcher was ended on exit, the server stayed (BUG-136) | `taskkill /T` on the child before `kill()` |
| The app needed `VCRUNTIME140.dll` (BUG-139) | `.cargo/config.toml`; the build stops if the text is in the exe |
| A backend beside the app was started before the one in `resources` | Only `resources`; the installer deletes the other |
| The hook called `install-mcp-clients.ps1`, which was not in the installer | Script bundled, with a page that asks first |
| `console=False`: the frozen backend could not speak MCP over stdio | `console=True`; the build does a real stdio handshake |
| The `.mcpb` bundle had no `playwright-capture.js` (`scripts/` is not packed) | The script is part of the Python package |
| Recording from an AI app never ended: `npm`, Node.js and FFmpeg inherited stdin and blocked on the MCP connection. The web page worked, so it did not show there | `stdin=DEVNULL` everywhere, with a test that looks at every call |
| Videos and `.env` were in the program folder | `Videos\demo-vid-mcp`; the first start moves the old ones |

| Installer test 1: no `/api/v1/request-log`, so the test could not prove that the pages reach this backend | `request_log.py` as in docker-mcp |
| Installer test 1: an unchanged 0.3.0 `.env` counted as the user's settings after an update, because the update replaces the `.env.example` it was compared with | Recognised by its hash |
| Installer test 2: no sidebar links found, the entries were buttons | They are links now, also for screen readers |

Installer test 3 in Windows Sandbox passed: update from 0.3.0, start, close, crash start, all 12 pages,
uninstall.

Checked with real recordings (two pages, voice from speech-mcp) through the frozen exe over HTTP and
through the unpacked bundle over stdio.

## 2026-09-04 — v0.3.0 Tauri retrofit completion + first successful NSIS build

**Context:** The Tauri/NSIS scaffold retrofit (commit `0ce5f1f`) had shipped with a
half-finished `backend.rs` (single-layer `free_port`, no TCP health poll) and a webapp
with no `@tauri-apps/api` dependency, so the desktop shell had no way to know when its
own backend was ready. Full assess-and-fix pass (see `reports/assess-2026-09-03.md`)
scored the repo 0/100 against the fleet checklist, driven almost entirely by this
incomplete retrofit plus missing session-context files, a stub MCPB prompt pack, and a
missing CUA-NSIS test harness — not by broken application code (all Python/web gates
were already green).

**Pre-build audit against `TAURI_PRODUCTION_PITFALLS.md` Phase 1 checklist:**

| Check | Before | After |
|---|---|---|
| `free_port()` multi-layer kill | Single `taskkill`-by-port only (the exact pattern that killed Docker Desktop's wslrelay fleet-wide, TRAPS #608) | Fleet canonical: image-name kill + port-holder kill + 240s poll, re-kill at 5s, UAC escalation at 15s |
| TCP health poll | Absent — stdout text-match only | 30x2s `TcpStream::connect_timeout` loop as the authoritative ready signal |
| `@tauri-apps/api` in webapp | Missing entirely | `^2.2.0` added; global Zustand store consumes `listen("backend-status")` + HTTP poll fallback (exponential backoff) |
| "Restart Backend" button | Absent | Added to Dashboard, wired to the existing `start_backend` invoke command |
| `tauri.conf.json` resources | `backend.exe` only | `+ .env.example` |
| `targets` | `["nsis"]` ✓ | unchanged (already correct) |
| `Cargo.toml` plugin deps | ✓ compliant | unchanged |
| `hooks.nsh` PREINSTALL/PREUNINSTALL | ✓ compliant | unchanged |
| CUA-NSIS smoke harness | Absent (`scripts/cua-smoke.py`, config, justfile recipes all missing) | Added (fleet template v3, `CUA_SMOKE_VERSION=3`) |
| `GET /api/v1/diagnostics` | Missing | Added |

**Build toolchain on this machine:** Rust 1.96.0 / cargo 1.96.0, NSIS (makensis) present
under `C:\Program Files (x86)\NSIS`, Node 24.4.1, bun 1.3.14. `@tauri-apps/cli` resolves
via `npx` (not globally installed as a named command). FFmpeg was **not** on PATH at
session start — installed via `winget install ffmpeg` (Gyan.FFmpeg 9.0.1) to unblock
both the real pipeline and a truthful build/test pass. `pywinauto`, `Pillow`,
`pytesseract` were not dev dependencies — added (required by the CUA smoke test
standard); Tesseract OCR was already present at the standard path.

**Build result:** `powershell -File src-tauri/build.ps1` — frontend `tsc -b && vite
build` clean, PyInstaller backend exe 16.97 MB (>5 MB size gate, not a runt build per
`tauri_nsis_building.md` Gate 0), `cargo build --release` for `demo-vid-mcp-native`
finished in 6m46s, NSIS bundle produced successfully:

```
D:\Dev\repos\demo-vid-mcp\src-tauri\target\release\bundle\nsis\Demo Vid MCP_0.3.0_x64-setup.exe
```

**First build attempt failed** with a TypeScript error (`Settings.tsx(3,1): 'useBackendStore' is declared but its value is never read`) — a genuine transient race in this session (an edit landed mid-build), not a repo defect; fixed and rebuilt clean.

**CUA-NSIS smoke test — two real bugs found and fixed via this pass, not environmental
noise:**

1. **Window-detection false negative in the smoke harness itself.** `cua_find_window()`
   did a single immediate lookup right after backend health passed, with no retry — the
   WebView2 window can render a couple seconds after the backend binds. First run
   silently skipped the nav walk entirely while still reporting "11/11 phases passed"
   (the exact false-positive class `cua_nsis_smoke_testing.md` warns about). Fixed with
   a 10s retry loop inside `cua_find_window()`; propagated to the fleet template
   (`CUA_SMOKE_VERSION` 3 -> 4).
2. **The installed backend crashed on every launch** (`ImportError: attempted relative
   import with no known parent package` from `__main__.py`, then after fixing that,
   `ModuleNotFoundError: No module named 'fastapi'`) — this is why "backend not
   reachable after 30s" kept recurring once the window-detection fix surfaced it
   properly instead of masking it. Root causes, both in the PyInstaller entry point:
   - `demo-vid-mcp-backend.spec` froze `src/demo_vid_mcp/__main__.py` directly as the
     entry script, giving it no package context for its `from .config import config`
     relative import. **Fix**: added `run_server.py` at repo root (fleet-standard
     PyInstaller entry point pattern) that imports `demo_vid_mcp.__main__` as a real
     package; spec now points at `run_server.py`.
   - `__main__.py` called `uvicorn.run("demo_vid_mcp.app:app", ...)` — a **string** app
     reference. PyInstaller's static analyzer only traces imports it can see in the
     AST; a string passed to `uvicorn.run()` at runtime is invisible to it, so `app.py`
     (and everything it imports — fastapi, starlette, etc.) was never bundled. **Fix**:
     changed to `from .app import app; uvicorn.run(app, ...)` — a direct object
     reference, matching the fleet standard's own `run_server.py` example exactly.
   Verified directly (bypassing Tauri) after the fix: `dist/demo-vid-mcp-backend.exe`
   with `PORT=11134` now serves `/api/health` and `/api/v1/diagnostics` correctly.

**Final CUA-NSIS run against the fixed installer** — real, fresh install of `Demo Vid
MCP_0.3.0_x64-setup.exe`: backend reported healthy on attempt 9 (~27s, within the
free_port poll's normal range), `GET /api/health` returned 200, `GET
/api/v1/diagnostics` returned the full real tool list/uptime/system payload, no errors
in the app log. This is genuine functional proof the fixed backend works end-to-end
through a real install — not a mock. **The window-detection retry fix (above) did not
fully resolve the gap**: `cua_find_window()` still could not find a window matching
`"Demo Vid MCP"` even with the 10s retry, so the visual nav-walk (Phase 9) and
screenshot (Phase 5) still did not execute; the script reported "11/11 phases passed"
on the strength of the REST-level checks (6, 7, 10) alone, non-fatal skips elsewhere.
**Follow-up needed**: root-cause why pywinauto's `find_elements(title_re=...)` doesn't
match this window — check the actual rendered window title/class via a live
`pywinauto.findwindows.find_elements()` dump next time the app is installed, rather than
assuming the configured title is correct just because it matches `tauri.conf.json`.

## 2026-09-04 (continued) — two more real bugs, found by direct instrumentation

The "follow-up needed" above turned out not to be a pywinauto quirk — the window really
wasn't in a findable state, because the app was crashing/hanging on every real launch.
Root-caused by directly instrumenting the installed app (`Get-Process` lifetime +
`Responding` state, `pywinauto.findwindows.find_elements()` window class dump) instead
of re-running the CUA script blind:

1. **The app self-killed ~1.5s after every launch.** `free_port()`'s image-name kill ran
   `Stop-Process -Name 'demo-vid-mcp-native'` to clear stale zombies — but `free_port()`
   executes *from inside* the currently-running `demo-vid-mcp-native.exe` process itself
   (`spawn_backend` is called from `setup()`, i.e. on the process's own startup), so this
   command matched and killed the caller. Windows process-name matching has no "not me"
   concept. Observed directly: `Get-Process -Id $pid` showed `MainWindowTitle=[Demo Vid
   MCP]` for ~1.5s, then the process vanished — every single launch, deterministically.
   **This is the same bug the fleet canonical `backend.rs.template` and the documented
   example in `tauri_nsis_building.md` both shipped** — not repo-specific drift, a
   template-level defect. **Fix**: exclude the caller's own PID
   (`std::process::id()`) from every native-image kill in `free_port()`.
2. **Even past #1, the window froze on launch** — Windows substituted a `"Demo Vid MCP
   (Not Responding)"` **Ghost**-class placeholder window (confirmed via
   `pywinauto.findwindows.find_elements()`: `class: Ghost`). `main.rs` called the
   blocking `spawn_backend()` directly inside `.setup()`, which runs on the thread also
   responsible for pumping the window's message loop — freezing the UI for however long
   `free_port()` took (several sequential PowerShell subprocess spawns at minimum, up to
   240s worst case). **Also present in `main.rs.template`** (the doc's own example in
   `tauri_nsis_building.md` already used `tauri::async_runtime::spawn` correctly — the
   template had drifted from its own documentation). **Fix**: run `spawn_backend()` on
   its own `std::thread` so `setup()` returns immediately.

**Verified genuinely fixed**, not just "no error reported": relaunched after both fixes,
`Get-Process` showed `Responding=True` from the very first poll (t=0s) and stayed alive
indefinitely; `pywinauto` reported the window's real class as `Tauri Window` (not
`Ghost`), `visible=True`; `curl http://127.0.0.1:11134/api/health` and `/api/v1/diagnostics`
both returned 200 with live data while the app sat on screen, responsive.

Both template-level fixes propagated to `mcp-central-docs/templates/tauri-native/src/{backend.rs,main.rs}.template`
and the documented `free_port()` example in `standards/rules/tauri_nsis_building.md`.
Every repo that scaffolded a Tauri shell from this template before 2026-09-04 likely
inherited both bugs and should be re-audited.

**Known gaps not addressed in this pass** (deferred, tracked in
`reports/assess-2026-09-03.md`): webapp font-size/contrast sweep (`text-xs`/
`text-slate-400` etc., ~150+ occurrences across the SPA), full loading/error-state
coverage on 4 pages, GPU-detection prompt in `/api/llm/discover`, real streaming on
`/api/llm/chat` (currently buffers the full response), Chat page skill-first wiring
(`GET /api/skills` exists but isn't called by the Chat page on mount).

## 2026-09-04 (continued) — two more real bugs from actually using the packaged app

**All /api/ fetches were relative paths, unreachable in the packaged app.** The whole
webapp (11 files) called `fetch("/api/...")`. In dev mode (`bun run dev`) Vite's proxy
makes relative paths reach the backend; in the **packaged Tauri app**, the frontend is
served from the `tauri://localhost` origin, and a relative fetch resolves against
*that* origin (Tauri's asset protocol, no `/api/*` route) instead of
`http://127.0.0.1:11134` - the request never left the WebView. This is why Settings/Chat
showed "No provider detected" even though `/api/llm/discover` correctly reported both
Ollama and LM Studio online when hit directly - the frontend never actually called it.
`tauri.conf.json`'s CSP already whitelisted `http://127.0.0.1:11134` in `connect-src`,
confirming this was the intended design, just never implemented. Fixed with
`webapp/src/lib/api.ts`'s `apiUrl()` helper (absolute origin inside Tauri, relative
otherwise) applied to every fetch call and every `<video>/<img>/<track>` `src` built
from a backend-returned path.

**Video recording failed in the packaged app**: `"Capture script not found at
C:\Users\...\Temp\scripts\playwright-capture.js"`. Two causes: (1)
`recorder.py` resolved the script path via `Path(__file__).resolve().parents[3]`, valid
only for a dev-repo checkout - inside the PyInstaller-frozen backend, `__file__`
resolves under a temp extraction dir with no `scripts/` sibling. (2)
`scripts/playwright-capture.js` was never added to the PyInstaller spec's `datas` or to
`tauri.conf.json`'s `bundle.resources` - the file didn't exist anywhere in the
installed app. Fixed: bundled `resources/playwright-capture.js` (build.ps1 now copies
it), and `recorder.py` tries three candidate locations matching the existing
`_find_ffmpeg()` pattern, including `Path.cwd() / "resources"` (Tauri sets the
backend's cwd to the install dir). Also added a best-effort `NODE_PATH` (via `npm root
-g`) so `require("playwright")` can still find a **global** Playwright install from the
installed `resources/` folder, which has no local `node_modules` ancestor to walk up to
the way a dev checkout does.

**Verified both fixes directly**, not by re-running the full pipeline blind (an earlier
attempt at this got confused by a self-referential test - pointing `demo_vid_generate`
at `repo="demo-vid-mcp"` triggers the tool's own auto-start logic against the
already-running instance, causing a port collision with a symptomatically identical but
unrelated "connection forcibly closed" error). Isolated `recorder.record()` calls
against a trivial static test server, once with `cwd` at the repo root (dev-mode
resolution branch) and once with `cwd` set to the real
`%LOCALAPPDATA%\Demo Vid MCP` install directory (packaged-mode resolution branch, exact
match for what `backend.rs::spawn_backend` sets), both produced real, playable
`.webm` files.

**Still an open architectural question, not resolved in this pass**: the packaged app's
video recording depends on Node.js + a reachable Playwright install as an external
prerequisite (same category as FFmpeg) - `NODE_PATH` finds a *global* npm install if one
exists, but nothing bundles Playwright/Chromium (~300MB+) into the installer for a
truly zero-setup experience on a machine with neither. That remains a deliberate
packaging-size decision for whoever owns the release, not something to decide silently.

## 2026-09-04 update 4 — auto-drafted videos too short, no way to steer per-page depth

User feedback after watching a generated `arxiv-mcp` video: 15s total was too short, and
the most important pages (search, depot) got the same throwaway one-liner as every other
page - no way to tell the auto-drafter "linger here, this page matters."

Root cause: `default_script()` gave every page a flat 2-4s visit regardless of
importance, and `duration_target` was `min(len(steps) * 15, 90)` - a step-count guess
disconnected from what was actually being narrated.

Fixed:
- `default_page_level()` classifies each page as skip/show/detail from keyword matching
  (log/swagger/apidocs/settings -> skip; search/depot/dashboard/chat/generate -> detail),
  overridable per-page via a new `page_config` param threaded through
  `default_script()`, `demo_vid_script_draft`, `demo_vid_generate`, and the background
  job queue (`enqueue()` / `_process_queue()`).
- "detail" pages get real dwell time (6-8s) and substantive narration even when the
  target repo's README has no `## Webapp` purpose table to pull from - previously fell
  back to the same bare 2-3s "The X page." as everything else. (arxiv-mcp's actual
  per-feature docs live in `docs/WEBAPP.md` with fleet-inconsistent structure, not the
  `## Webapp` table convention `_read_webapp_table` targets - building a parser for
  arbitrary doc formats was out of scope; the generic detail fallback covers this case
  without depending on a specific doc file existing.)
- `duration_target` is now `max(30, sum(step waits) + 5)` instead of a step-count guess,
  so it reflects actual narrated content with a 30s floor.
- New `demo_vid_list_pages` tool + `GET /api/repos/{repo}/pages` exposes each page's
  purpose and default level for a page-selection UI.
- Generate.tsx now shows a Skip/Show/Detail checklist per page, defaulted from the
  backend heuristic, sending only the overrides that differ from default as
  `page_config`.
- Found in passing while wiring `page_config` through the queue: `enqueue()` stored
  `aspect_ratio`/`resolution` on the job but `_process_queue()` never passed them to
  `demo_vid_generate` - the Generate page's aspect-ratio/resolution selectors were
  silently no-ops for anything sent to the background queue. Fixed alongside.

**Verified end-to-end in the rebuilt installer**, not just via unit tests: reinstalled,
confirmed a single healthy backend+native process pair, hit
`GET /api/repos/arxiv-mcp/pages` directly against the packaged backend (correct
skip/show/detail defaults for all 15 pages), then drove the actual Tauri window via
`pywinauto` (screenshot-verified, since the packaged webview is `tauri://localhost` and
not reachable from a normal browser) - selected arxiv-mcp on the Generate page, saw the
checklist render with the same defaults, clicked Draft script, and confirmed the output
JSON had `duration_target: 55` (up from the previous ~15s) with the intro `text_overlay`
step carrying the README's actual first line, em-dash included, rendering correctly in
the live webview.

## 2026-09-04 update 5 — capture timeout regression + .env never actually loaded

Two more bugs surfaced from real usage after update 4 shipped.

**Bug 1: `recorder.py`'s capture subprocess had a flat 45s timeout.** Fine when scripts
totaled ~15s of wait time; once detail-level pages started producing 50s+ of narrated
content, a genuinely-still-running capture got killed and reported as `"Playwright
capture timed out after 45s"` - the very first real generation attempt after update 4.
`_capture_timeout()` now scales with the script's own content
(`sum(wait times) + 60s` buffer for browser launch/navigation), extracted as a small
pure function (`recorder.py`) with direct unit tests instead of computed inline.

Verified with a real, non-mocked capture: 54.5s elapsed against arxiv-mcp (would have
hit the old 45s cap and failed exactly as reported), producing a genuine 3.7MB `.webm`.

**Bug 2: `.env` was never actually loaded, anywhere, ever.** Every fleet-service URL
(`SPEECH_MCP_URL` etc.) is read via `os.getenv()` in `config.py`, and the app's own
error message says `"Set SPEECH_MCP_URL in .env"` - but nothing in the codebase called
`load_dotenv()`. The dev repo's `.env` had `SPEECH_MCP_URL` correctly set the entire
time; it was simply never read, so voiceover always failed with `"speech-mcp not
configured"` even with speech-mcp healthy and running on port 10909. Compounding this,
the packaged app's `resources/` only ever got `.env.example` copied into it, never a
real `.env` - so even with the loading bug fixed, a fresh install would have found
nothing to load.

Fixed both: `_load_env_file()` in `config.py` calls `load_dotenv()` against the first
existing candidate (dev repo root, then `Path.cwd()` - Tauri's cwd is the install dir -
then `cwd/resources`), called before `class Config` so it runs ahead of the dataclass
field defaults being evaluated (those run once at import time). `build.ps1` now also
seeds `resources/.env` from `.env.example` on build, but only if one doesn't already
exist there, so a customized `.env` from a prior install is never clobbered on upgrade -
same non-clobber pattern as the `.mcpbignore` fix in `mcp-central-docs`. Added
`resources/.env` to `tauri.conf.json`'s bundle list so it actually ships.

**Verified end-to-end in the rebuilt, reinstalled packaged app**: ran a real generation
via the exact `POST /api/generate` call the Generate page's button makes.
`stages.voiceover` came back `{"success": true, "message": "Voiceover generated: 14
segments"}` (previously `"speech-mcp not configured"` on every attempt), and the final
`.mp4` in the app's own `data/videos/arxiv-mcp/` carries a real AAC audio stream
alongside the h264 video (`ffprobe` confirmed both), running 66.3s with full narration -
not a silent video with subtitles as a fallback, an actually-spoken one.

## 2026-09-04 update 7 — real background music, dedicated Speech/Music pages

User feedback: the "Desktop" checkbox on Choreography also had no effect (found
alongside the speech fix - `options.desktop_capture` was tracked in state and rendered
as a checkbox but never written into `generateYaml()`'s output, so
`_is_desktop_capture()` in `generate.py` never saw it). Fixed with one line.

User also asked how background music generation should work - `songgeneration-mcp` was
the right answer, not a separate Lyria integration: it already aggregates Lyria 3 Pro
(Vertex AI), ACE-Step 1.5, Stable Audio 3 and SongGeneration-Studio behind one REST API,
trying each in order. `stems-mcp` (what Choreography's music checkbox was previously
wired to, as `{source: "stems", ...}`) does audio *separation*, not generation - the
wrong tool entirely, and also never actually read by `composer.py` either way. The
"Background Audio Bed... with voiceover ducking" release-note bullet from earlier in
this log described a feature that plain didn't exist until this pass.

Built for real, not stubbed:

- `pipeline/music.py`: `generate_background_music()` calls songgeneration-mcp's
  `POST /api/generate` with a text prompt, copies back the resulting file (it returns a
  local path, not streamed bytes - fine, since fleet servers are all localhost).
  Degrades gracefully and non-fatally when unconfigured or no backend produces audio,
  same pattern as voiceover.
- `composer.py`: `compose()` takes an optional `music_path`. `_build_audio_graph()`
  builds the ffmpeg `-filter_complex` for four cases - neither/voice-only (unchanged),
  music-only (fixed low volume), and **both** (music ducked under voice via
  `sidechaincompress`, then mixed in via `amix`) - the actual ducking this log's own
  release notes always claimed. Verified against real ffmpeg runs and real audio files
  for all four cases, not just command construction.
- `demo_vid_generate` gains `voice`/`music_enabled`/`music_prompt` params (same
  always-overrides-script contract as the existing `aspect_ratio`/`resolution`), with
  music generation running concurrently with voiceover/recording via `asyncio` tasks
  since it can take up to two minutes. Threaded through the job queue too.
- `GET /api/health/music` (mirrors `/api/health/speech` - also fixed that one to read
  `config.speech_mcp_url` instead of a hardcoded port), `GET /api/speech/preview` and
  `POST /api/music/preview` back two new pages: **Speech** (voice picker, health,
  text-to-preview) and **Music** (enable toggle, mood/style prompt, health,
  generate-and-preview with the backend that produced it shown). Settings persist to
  `localStorage`, matching the existing LLM-provider pattern in `Settings.tsx`, and
  Generate/Choreography both read them at request time so a change takes effect without
  a reload.
- Fixed Choreography's own generate call to explicitly pass `voice`/`music_enabled`/
  `music_prompt` as REST params alongside its `script_yaml` - since those params always
  override the script (see above), leaving them unset would have silently reset its own
  music checkbox to off, the exact class of bug just fixed for Desktop.

**Verified in the rebuilt, reinstalled packaged app**: `GET /api/health/speech` and
`GET /api/health/music` both respond correctly (speech connected, music correctly
"not detected" since songgeneration-mcp isn't running - no crash either way). The Speech
and Music pages render with correct state in the live Tauri window (screenshot-verified).
`GET /api/speech/preview` verified twice - once directly (95KB real WAV, HTTP 200,
`audio/wav`), once by running the *exact* fetch-blob-audio JS pattern used in
`Speech.tsx` against the live backend from a real browser context (`duration=2.16s`
resolved correctly) - the packaged Tauri window's own click-driven UI test was
inconclusive (WebView2 content isn't well exposed to `pywinauto`'s UIA tree, so
coordinate-based clicks there couldn't be confirmed as landing precisely), but both the
backend and the exact interaction code are independently proven correct via more
reliable means. A full `POST /api/generate` call with `voice: "sky"` afterward
completed successfully end-to-end (voiceover, recording, composition all green) and the
saved `narration.yaml` confirmed the override took effect - no regression from any of
this wiring.

**Still untested**: the actual music-generation path itself (`generate_background_music`
+ the ducking mix), since no songgeneration-mcp backend was running locally to generate
a real track against. The failure path (unconfigured/unreachable) is verified; the
success path is verified only with a stand-in audio file, not a real generated track.

## 2026-09-04 update 8 — CSP had no media-src, silently blocking all audio/video

User report: "in the speech page, it says connected, but the generate button does
nothing." Root cause, once tracked down: `tauri.conf.json`'s CSP declared `connect-src`
and `img-src` but never `media-src`, which falls back to `default-src 'self'` -
`'self'` is the document's own origin (`tauri://localhost`), which covers neither the
`blob:` URLs the Speech/Music previews create nor `http://127.0.0.1:11134` (used by
Depot/Detail's `<video>` player). Both were silently broken in the packaged app this
whole time - CSP blocks a media element's `src` assignment with no JS exception and no
console output visible without devtools, so it just looked like the button did nothing.

Diagnosed by reproducing the *exact* fetch→blob→`audio.src`→`play()` flow used in
`Speech.tsx` from a real browser (via the webapp's own dev server, proxied to the live
packaged backend) - it worked perfectly there, proving the JS logic was correct and
pointing squarely at something packaged-app-specific. That ruled out my first instinct
(a `pywinauto` click-coordinate miss, which is genuinely a real limitation of testing
WebView2 content that way - but not the actual bug here).

Fixed: `media-src 'self' blob: http://127.0.0.1:11134` added to the CSP. Also added
`onError` handlers to both pages' `<audio>` elements so a future media-load failure
surfaces as a visible error instead of silently doing nothing like this one did.

**Verified in the rebuilt, reinstalled packaged app**: clicked Preview on the Speech
page for real - audio now plays through to completion (`0:03 / 0:03`, progress bar
filled), confirmed via screenshot. This also fixes Depot/Detail's `<video>` player,
which was silently affected by the identical CSP gap the whole time (not separately
re-verified after the fix, since the mechanism is provably identical, but worth a real
click-through next time that page is touched).

## 2026-09-04 update 9 — "let's get fancy": real transitions + sound effects

User asked to integrate `sfx-mcp` (sound effects) and `vfx-mcp` (video transitions),
picking the ambitious option for both when asked: real clip-per-page recording with
crossfade transitions between pages (not just intro/outro polish), and real sfx
resolution built now rather than deferred until a FreeSound API key exists.

**SFX**: Choreography's "Sound Effect" step type has existed in the UI since before
this session but was never implemented - `pipeline/sfx.py`'s `resolve_all_sfx()` finds
every `action: sfx` step, computes its timestamp from cumulative wait durations, and
resolves it via sfx-mcp (FreeSound CC0 wrapper, real MCP protocol). `composer.py`'s
audio graph generalized to accept N timed sfx clips (delayed via `adelay`, mixed in
alongside voice/music) - verified with a real 4-input ffmpeg run.

**VFX**: `playwright-capture.js` now records one clip per page-visit segment (opening a
fresh Playwright page per `goto`, closing the previous one finalizes its own .webm)
instead of one continuous capture - single-page scripts still get exactly one clip,
byte-for-byte the same as before. `pipeline/vfx.py`'s `stitch_clips()` joins them via
vfx-mcp's real crossfade/wipe/slide transitions when available, falling back to a plain
hard-cut concat (no re-encode) otherwise - `recorder.py`'s own return contract never
changed, so `compose()`/`generate.py` needed no changes for this at all.

**The real debugging story** (this took five rounds to actually nail down, each one
revealing the next): connecting to vfx-mcp at all first required two fixes in that
repo's own `server.py` (`/mcp` was completely unreachable - wrong `http_app()` path arg,
and no `lifespan=mcp_app.lifespan` wired into the FastAPI app, so FastMCP's session
manager never started). Once connected, the "crossfade" transition itself was broken -
not a real FFmpeg filter name (fixed to `xfade=transition=fade`), and every xfade-based
transition was missing its `offset` parameter, so the blend started at frame 0 instead
of the actual clip boundary (fixed via `ffprobe`-based duration probing). Then a
generic-looking "transition failed" turned out to be *my own* bug reading the wrong
JSON key (`error` vs. vfx-mcp's actual `message` field) - once fixed, the real error
was still hidden behind a `[:500]` truncation that only ever showed FFmpeg's static
version banner (fixed to keep the *last* 1000 chars, where the actual error lives).
That finally revealed the true root cause: `config.data_dir` defaults to the bare
relative string `"data"`, which resolves fine for every file operation this process
does itself, but vfx-mcp/sfx-mcp are *separate processes* with their own cwd - handing
them a relative path over MCP resolved it against the wrong directory entirely. Fixed
by resolving every path to absolute before it leaves this process (both `vfx.py` and
`sfx.py` had this bug; `music.py` was already safe since songgeneration-mcp returns its
own file path rather than accepting a destination).

Also fixed while here: `.env.example`'s `SFX_MCP_URL`/`VFX_MCP_URL` (and `STEMS_MCP_URL`
in passing) pointed at the wrong ports entirely (frontend instead of backend, no `/mcp`
suffix) - copy-paste errors that predate this session, never caught because nothing had
ever actually tried to connect through them until now.

**Verified end-to-end in the rebuilt, reinstalled packaged app, for real**: a generation
with a `sfx` step and three page transitions came back `"Stitched 4 clips
(transitions=True)"` in the backend's own logs - no fallback, real crossfades all the
way through. The API response's own `recording.video_path` field visibly changed from a
relative to an absolute path between runs, independently confirming the fix. sfx-mcp
itself wasn't running (no FreeSound key configured yet), so the sfx step correctly
degraded to a skipped-with-warning, exactly as designed - the graceful-degrade path was
exercised for real, not just unit-tested. Also found and fixed 3 real bugs in vfx-mcp
itself along the way (its own commits), meaning any other fleet consumer of vfx-mcp's
`/mcp` endpoint was equally broken before this and is now fixed fleet-wide, not just for
demo-vid-mcp.

**Not yet built this round**: dedicated SFX/VFX settings pages (mirroring Speech/Music) -
sfx/vfx currently only reachable via Choreography's raw script fields
(`action: sfx`, `transition_style`), no Generate-page toggle or checklist UI yet.

## 2026-09-11 update 10 — every voice pick was ignored; narration/video desync fixed

Found sitting uncommitted in the working tree from an untracked prior session: a real
bug fix and a substantial feature, both complete and passing but never shipped.

22. **speech-mcp's real TTS param is `voice_id`, not `voice`.** Confirmed at the
    source (`speech_mcp/server.py:994`'s `api_tts_wav` signature takes no `voice`
    parameter at all - only `voice_id`, defaulting to `"default"`). Every voice
    selection made anywhere in this app - the Speech page, Generate's `voice` param,
    Choreography's picker - was silently ignored by FastAPI's query-param binding
    (no error, no 4xx, just an unmatched param and a fallback to speech-mcp's own
    default) since the day voice selection was added. Fixed in `voiceover.py`'s TTS
    call and the Speech page's preview request; `/api/speech/preview` accepts both
    names for backward compat.
23. **Narration and video no longer desync on long lines.** Recording and voiceover
    used to run in parallel against the script's authored `wait` guesses (2-8s) - any
    line whose real TTS length exceeded its guess kept speaking over whatever page
    came next. Voiceover now runs first, alone; `wav_duration_s()` probes each
    segment's true length (stdlib `wave` module, no FFmpeg needed) and
    `align_script_waits()` stretches every narrated step to
    `max(authored, narration + 0.8s pad, 1.0s floor)` before the browser ever opens -
    the capture advances on end-of-speech, not a guess. Skips alignment entirely
    (keeps authored waits) on partial TTS failure, since misaligned durations would
    sync narration to the wrong pages, worse than the original desync. Subtitles now
    end at true speech-end instead of the full stretched wait block, via the same
    `segment_durations` threaded into `generate_subtitles()`.

**Verified for real, twice** - once as a standalone pipeline test, once through the
fully rebuilt and reinstalled packaged app hitting its real `/api/generate` endpoint:
a script with one short line (guessed 2s, real 1.53s) and one long line (guessed 2s,
real 7.71s) came back `"alignment":{"adjusted":3,"old_total":5.0,"new_total":12.6}` -
every step stretched correctly, and the produced `.vtt` showed captions ending at
1.529s/10.008s/11.834s (true speech-end) with page boundaries holding through the
0.8s pad, exactly as designed. Confirmed the `voice_id` fix changes actual output too:
identical text against real speech-mcp produced measurably different file sizes for
`voice_id=heart` (70794 bytes) vs `voice_id=adam` (68812 bytes) vs the old broken
`voice=heart` request (83534 bytes, silently using speech-mcp's own default instead).

Added test coverage for both fixes (0% covered before this): `wav_duration_s`,
`align_script_waits` (stretching, floor, non-say-step skipping, partial-duration
exhaustion, `duration_target` recompute), and a regression guard asserting
`generate_voiceover` sends `voice_id` in its request, not `voice`.
