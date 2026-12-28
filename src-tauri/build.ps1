$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$RepoName = "demo-vid-mcp"
$Triple = "x86_64-pc-windows-msvc"
$ResourceDir = "$PSScriptRoot\resources"
$DevDir = "$PSScriptRoot\binaries"
New-Item -ItemType Directory -Force -Path $ResourceDir, $DevDir | Out-Null

Write-Host "=== ${RepoName} Tauri Release Build ===" -ForegroundColor Cyan

# Step 1: frontend (tsc runs in the build script). The page finds the backend port by itself,
# see webapp/src/lib/api.ts: 11355 in the installed app.
Write-Host "-> [1/4] Building frontend..." -ForegroundColor Yellow
$env:Path = "$env:USERPROFILE\.bun\bin;$env:USERPROFILE\.cargo\bin;$env:Path"
Push-Location "$Root\webapp"
bun install --frozen-lockfile
if ($LASTEXITCODE -ne 0) { throw "bun install failed" }
bun run build
if ($LASTEXITCODE -ne 0) { throw "Frontend build failed" }
Pop-Location

# Step 2: PyInstaller backend (onefile)
Write-Host "-> [2/4] PyInstaller backend..." -ForegroundColor Yellow
# Project venv pyinstaller only: `uv run pyinstaller` can resolve to the global uv tool
# env, which has none of the project deps and freezes a binary that crashes on import.
$pyiExe = "$Root\.venv\Scripts\pyinstaller.exe"
if (-not (Test-Path $pyiExe)) { throw "pyinstaller missing from project venv - run: uv sync --group dev" }
$src = "$Root\dist\${RepoName}-backend.exe"
Remove-Item $src -Force -ErrorAction SilentlyContinue
Push-Location $Root
& $pyiExe "$Root\${RepoName}-backend.spec" --clean --noconfirm
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed with exit code $LASTEXITCODE" }
Pop-Location

# Step 3: start the frozen exe for real, over HTTP and over stdio, then embed it
Write-Host "-> [3/4] Testing and embedding backend..." -ForegroundColor Yellow
if (-not (Test-Path $src)) { throw "Backend exe not found at $src - PyInstaller step failed" }
$sizeMB = [math]::Round((Get-Item $src).Length / 1MB, 1)
if ($sizeMB -lt 5) { throw "Backend exe is only $sizeMB MB at $src - broken binary" }
Write-Host "  Backend exe: $sizeMB MB"

# A free port: with a fixed one, another repo's build answered in our place. A data folder of its
# own, so the test never touches the videos of the person who builds.
$listener = [System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Loopback, 0)
$listener.Start(); $testPort = $listener.LocalEndpoint.Port; $listener.Stop()
$testData = Join-Path $Root "dist\smoke-data"
$saved = @{ MCP_PORT = $env:MCP_PORT; MCP_TRANSPORT = $env:MCP_TRANSPORT; DEMO_VID_DATA_DIR = $env:DEMO_VID_DATA_DIR }
$env:MCP_PORT = "$testPort"; $env:MCP_TRANSPORT = "http"; $env:DEMO_VID_DATA_DIR = $testData
$testProc = Start-Process -FilePath $src -NoNewWindow -PassThru -RedirectStandardError "$Root\dist\pyi-crash.log"
try {
    $healthy = $false
    for ($i = 0; $i -lt 40 -and -not $testProc.HasExited; $i++) {
        Start-Sleep -Seconds 3
        try {
            if ((Invoke-WebRequest "http://127.0.0.1:$testPort/api/health" -UseBasicParsing -TimeoutSec 5).StatusCode -eq 200) { $healthy = $true; break }
        } catch { }
    }
    if ($testProc.HasExited) {
        throw "Frozen binary crashed on launch (exit $($testProc.ExitCode)):`n$(Get-Content "$Root\dist\pyi-crash.log" -Raw)"
    }
    if (-not $healthy) { throw "Frozen binary runs but /api/health does not answer on port $testPort after 120s" }
    foreach ($route in @("/api/v1/diagnostics", "/api/prerequisites", "/api/scripts")) {
        $resp = Invoke-WebRequest "http://127.0.0.1:$testPort$route" -UseBasicParsing -TimeoutSec 20
        if ($resp.StatusCode -ne 200) { throw "GET $route -> $($resp.StatusCode)" }
        Write-Host "  GET $route -> 200" -ForegroundColor Green
    }
} finally {
    if (-not $testProc.HasExited) { taskkill.exe /F /T /PID $testProc.Id | Out-Null }  # a onefile exe is two processes
    foreach ($name in $saved.Keys) { [Environment]::SetEnvironmentVariable($name, $saved[$name]) }
}

# What an AI app registration runs. Fails if anything but JSON-RPC reaches stdout.
$env:DEMO_VID_DATA_DIR = $testData
& "$Root\.venv\Scripts\python.exe" "$Root\scripts\smoke_stdio.py" $src --stdio
$stdioExit = $LASTEXITCODE
[Environment]::SetEnvironmentVariable("DEMO_VID_DATA_DIR", $saved.DEMO_VID_DATA_DIR)
if ($stdioExit -ne 0) { throw "Frozen binary stdio MCP handshake failed (see output above)" }
Write-Host "  Frozen binary works over HTTP and stdio" -ForegroundColor Green

Copy-Item $src "$ResourceDir\${RepoName}-backend.exe" -Force
Copy-Item $src "$DevDir\${RepoName}-backend-$Triple.exe" -Force
# .env.example only: a developer's real .env can hold personal values and must never ship.
Remove-Item "$ResourceDir\.env" -Force -ErrorAction SilentlyContinue
Copy-Item "$Root\.env.example" "$ResourceDir\.env.example" -Force

# Installer helpers: the script that registers the server in AI apps, and the template with the
# page that asks first. Without the template the installer registers without asking.
Copy-Item "$Root\scripts\install-mcp-clients.ps1" "$ResourceDir\install-mcp-clients.ps1" -Force
Push-Location $PSScriptRoot
$cliVersion = ((npx --yes @tauri-apps/cli --version) -split ' ')[-1]  # the CLI that builds; its template must match
Pop-Location
& "$(Split-Path -Parent $Root)\mcp-central-docs\scripts\patch-nsis-template.ps1" -OutFile "$PSScriptRoot\windows\installer.nsi" -CliVersion $cliVersion

# Step 4: NSIS installer
Write-Host "-> [4/4] Tauri NSIS bundle..." -ForegroundColor Yellow
Push-Location $PSScriptRoot
npx --yes @tauri-apps/cli build --bundles nsis
if ($LASTEXITCODE -ne 0) { throw "Tauri build failed with exit code $LASTEXITCODE" }
Pop-Location
$shellExe = "$PSScriptRoot\target\release\$RepoName-native.exe"
if ([Text.Encoding]::ASCII.GetString([IO.File]::ReadAllBytes($shellExe)).Contains("VCRUNTIME140.dll")) {
    throw "$shellExe needs VCRUNTIME140.dll and would not start on a clean PC (see .cargo/config.toml)"
}
Remove-Item "$PSScriptRoot\target\release\$RepoName-backend.exe" -Force -ErrorAction SilentlyContinue

$version = (Get-Content "$PSScriptRoot\tauri.conf.json" -Raw | ConvertFrom-Json).version
$setup = "$Root\dist\${RepoName}-${version}-setup.exe"
Copy-Item "$PSScriptRoot\target\release\bundle\nsis\*_${version}_x64-setup.exe" $setup -Force

Write-Host "=== Build complete ===" -ForegroundColor Green
Write-Host "Ship: $setup"
