use std::fs::{self, OpenOptions};
use std::io::{BufRead, BufReader, Write};
use std::net::{SocketAddr, TcpListener, TcpStream};
use std::path::PathBuf;
use std::process::{Child, Command, Stdio};
use std::str::FromStr;
use std::sync::Mutex;
use std::thread;
use std::time::Duration;

use tauri::path::BaseDirectory;
use tauri::{AppHandle, Emitter, Manager};

pub struct BackendProcess(pub Mutex<Option<Child>>);

const BACKEND_NAME: &str = "demo-vid-mcp-backend.exe";
// Operator backend port (claimed as demo-vid-mcp-native). Never the dev backend port 11134:
// the installed app and `start.ps1` must run side by side. Keep in sync with
// tauri.conf.json (CSP), webapp/src/lib/api.ts and scripts/cua-nsis-config.json.
const BACKEND_PORT: u16 = 11355;
const BACKEND_TAG: &str = "demo-vid-mcp-backend-x86_64-pc-windows-msvc.exe";
const ENV_PORT: &str = "MCP_PORT";
const ENV_HOST: &str = "HOST";
const ENV_TAURI: &str = "DEMO_VID_MCP_TAURI";
#[cfg(windows)]
const CREATE_NO_WINDOW: u32 = 0x0800_0000;

fn dev_backend_path() -> Option<PathBuf> {
    if !cfg!(debug_assertions) { return None; }
    let path = PathBuf::from(env!("CARGO_MANIFEST_DIR"))
        .join("binaries")
        .join(BACKEND_TAG);
    path.exists().then_some(path)
}

fn log_line(app: &AppHandle, message: &str) {
    eprintln!("[backend] {message}");
    if let Ok(dir) = app.path().app_log_dir() {
        let _ = fs::create_dir_all(&dir);
        let log_path = dir.join("backend-spawn.log");
        if let Ok(mut file) = OpenOptions::new().create(true).append(true).open(log_path) {
            let _ = writeln!(file, "{message}");
        }
    }
}

fn resolve_bundled_backend(app: &AppHandle) -> Result<PathBuf, String> {
    // Only resources/: an old copy beside the app would survive updates and run under a newer app.
    let path = app
        .path()
        .resolve(format!("resources/{BACKEND_NAME}"), BaseDirectory::Resource)
        .map_err(|e| format!("no resource folder: {e}"))?;
    if path.exists() { return Ok(path); }
    Err(format!("bundled backend missing: {}", path.display()))
}

pub fn materialize_backend(app: &AppHandle) -> Result<PathBuf, String> {
    if let Some(dev_path) = dev_backend_path() {
        log_line(app, &format!("using dev backend: {}", dev_path.display()));
        return Ok(dev_path);
    }
    let bundled = resolve_bundled_backend(app)?;
    log_line(app, &format!("using bundled backend: {}", bundled.display()));
    // Strip Windows extended-length prefix
    let s = bundled.to_string_lossy().to_string();
    let clean = s.strip_prefix("\\\\?\\").map(PathBuf::from).unwrap_or(bundled.clone());
    Ok(clean)
}

#[cfg(windows)]
fn taskkill(args: &[&str]) {
    use std::os::windows::process::CommandExt;
    let _ = Command::new("taskkill.exe")
        .args(args)
        .creation_flags(CREATE_NO_WINDOW)
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .status();
}

/// Wait until the port can be bound; if it is taken, kill a leftover backend of this app.
///
/// Image-name only: never kill whoever owns the port (TAURI_PRODUCTION_PITFALLS.md section 15)
/// and never this app's own exe (section 16 #8). Only when the port is taken, because the same
/// exe can be another MCP client's stdio server ("Register in AI tools" in the installer).
fn free_port(port: u16) -> bool {
    for attempt in 0..240 {
        // The same bind the backend is about to do.
        if TcpListener::bind(("127.0.0.1", port)).is_ok() {
            return true;
        }
        if attempt == 0 {
            #[cfg(windows)]
            taskkill(&["/F", "/T", "/IM", BACKEND_NAME]);
        }
        thread::sleep(Duration::from_millis(500));
    }
    false
}

/// Stops the backend with its whole process tree: the PyInstaller onefile exe is only a
/// launcher, and killing it alone leaves the real server running (BUG-136).
pub fn stop_managed_child(state: &BackendProcess) {
    if let Some(mut child) = state.0.lock().unwrap().take() {
        // Before kill(): once the launcher is gone, /T cannot find the server through it.
        #[cfg(windows)]
        taskkill(&["/F", "/T", "/PID", &child.id().to_string()]);
        let _ = child.kill();
        let _ = child.wait();
    }
}

pub fn spawn_backend(app: AppHandle, state: &BackendProcess) -> Result<String, String> {
    stop_managed_child(state);
    if !free_port(BACKEND_PORT) {
        let msg = format!("port {BACKEND_PORT} is held by another program");
        log_line(&app, &msg);
        return Err(msg);
    }

    let backend_path = materialize_backend(&app)?;
    // A start folder the user can write to: files with relative names must not land in the install folder.
    let data_dir = app.path().app_data_dir().map_err(|e| format!("no app data folder: {e}"))?;
    fs::create_dir_all(&data_dir).map_err(|e| format!("cannot create {}: {e}", data_dir.display()))?;
    log_line(&app, &format!("spawning {} on port {}", backend_path.display(), BACKEND_PORT));

    let mut command = Command::new(&backend_path);
    command
        .current_dir(&data_dir)
        .env(ENV_PORT, BACKEND_PORT.to_string())
        .env(ENV_HOST, "127.0.0.1")
        .env(ENV_TAURI, "1")
        // A user-wide MCP_TRANSPORT=stdio would start the backend without its web server.
        .env("MCP_TRANSPORT", "http")
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped());

    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        command.creation_flags(CREATE_NO_WINDOW);
    }

    let mut child = command
        .spawn()
        .map_err(|e| format!("Failed to spawn {}: {e}", backend_path.display()))?;

    let stdout = child.stdout.take();
    let stderr = child.stderr.take();
    state.0.lock().unwrap().replace(child);

    if let Some(out) = stdout {
        let handle = app.clone();
        thread::spawn(move || watch_backend_stream(out, handle));
    }
    if let Some(err) = stderr {
        let handle = app.clone();
        thread::spawn(move || watch_backend_stream(err, handle));
    }

    // Second confirmation besides the log-line match: poll the TCP port until it listens.
    let addr = SocketAddr::from_str(&format!("127.0.0.1:{BACKEND_PORT}")).unwrap();
    let app_health = app.clone();
    thread::spawn(move || {
        for attempt in 0..30 {
            thread::sleep(Duration::from_secs(2));
            if TcpStream::connect_timeout(&addr, Duration::from_secs(2)).is_ok() {
                log_line(&app_health, &format!("health check passed on port {BACKEND_PORT} (attempt {})", attempt + 1));
                let _ = app_health.emit("backend-status", "ready");
                return;
            }
        }
        log_line(&app_health, &format!("health check FAILED: nothing listening on port {BACKEND_PORT} after 30 attempts"));
        let _ = app_health.emit("backend-status", "error: backend not reachable");
    });

    Ok(format!("Backend starting on port {BACKEND_PORT}"))
}

fn watch_backend_stream<R: std::io::Read + Send + 'static>(stream: R, app: AppHandle) {
    let reader = BufReader::new(stream);
    let mut ready = false;
    for line in reader.lines().map_while(Result::ok) {
        log_line(&app, &line);
        if !ready && (line.contains("Uvicorn running") || line.contains("Application startup complete")) {
            ready = true;
            let _ = app.emit("backend-status", "ready");
        }
    }
}
