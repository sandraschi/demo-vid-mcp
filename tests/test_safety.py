"""What must never happen: files outside the data folder, foreign programs, lost README text."""

import ast
import asyncio
import hashlib
import json
import os
import socket
import subprocess
import sys
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
import yaml
from fastapi.testclient import TestClient

from demo_vid_mcp import __main__ as main_module
from demo_vid_mcp import app as app_module
from demo_vid_mcp import config as config_module
from demo_vid_mcp.config import config, is_repo_name
from demo_vid_mcp.pipeline.queue import JobQueue
from demo_vid_mcp.pipeline.script import validate_script
from demo_vid_mcp.tools import generate, refine

client = TestClient(app_module.app)

BAD_NAMES = ["..", "../x", "a/b", "a\\b", "C:x", "x; calc", "x..y", "", ".git", "x.", None, "ä b"]


def test_programs_do_not_share_the_mcp_input():
    """On stdio, a child that inherits stdin blocks on the MCP connection: recording hung."""
    calls = []
    for f in Path(main_module.__file__).parent.rglob("*.py"):
        for n in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
            if isinstance(n, ast.Call) and ast.unparse(n.func) in (
                "subprocess.run",
                "subprocess.Popen",
                "asyncio.create_subprocess_exec",
            ):
                calls.append((f"{f.name}:{n.lineno}", {k.arg for k in n.keywords}))
    assert len(calls) >= 10
    assert [where for where, given in calls if "stdin" not in given] == []


@pytest.fixture
def data(tmp_path, monkeypatch):
    """A data folder and a repos folder of our own."""
    (tmp_path / "data" / "videos").mkdir(parents=True)
    (tmp_path / "repos").mkdir()
    monkeypatch.setattr(config, "data_dir", str(tmp_path / "data"))
    monkeypatch.setattr(config, "repos_root", tmp_path / "repos")
    monkeypatch.setattr(app_module, "videos_dir", tmp_path / "data" / "videos")
    return tmp_path


def _video(data: Path, repo: str, name: str = "final") -> Path:
    folder = data / "data" / "videos" / repo
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{name}.mp4").write_bytes(b"mp4")
    (folder / "narration.yaml").write_text(
        yaml.dump({"voice": "heart", "steps": [{"action": "goto", "url": "/", "wait": 3}]})
    )
    return folder


# ── repo names ──────────────────────────────────────────────────────────────


@pytest.mark.parametrize("name", BAD_NAMES)
def test_bad_repo_names(name):
    assert not is_repo_name(name)


@pytest.mark.parametrize("name", ["chitchat", "arxiv-mcp", "meta_mcp", "my.app", "3d"])
def test_good_repo_names(name):
    assert is_repo_name(name)


def test_delete_cannot_leave_the_videos_folder(data):
    _video(data, "keep")
    for name in ("..", "%2e%2e", "..%5c..", "%2e%2e%5cvideos"):
        client.delete(f"/api/videos/{name}")
        client.delete(f"/api/videos/{name}/final")
    assert (data / "data" / "videos" / "keep" / "final.mp4").exists()


def test_bad_names_are_refused_everywhere(data):
    for path in ("/api/generate", "/api/queue", "/api/script-draft"):
        r = client.post(path, json={"repo": "x; calc"}).json()
        assert r["success"] is False and "valid repo name" in r["error"], path


def test_delete_one_video_keeps_the_script_of_the_others(data):
    folder = _video(data, "demo")
    _video(data, "demo", "second")
    assert client.delete("/api/videos/demo/second").json()["success"] is True
    assert (folder / "final.mp4").exists() and (folder / "narration.yaml").exists()
    assert client.delete("/api/videos/demo/second").json()["success"] is False


# ── target webapp ───────────────────────────────────────────────────────────


def test_no_port_known_is_not_another_apps_port(data):
    assert generate._resolve_base_url("unknown-app", None) is None


def test_port_comes_from_the_start_config(data):
    (data / "repos" / "x").mkdir()
    (data / "repos" / "x" / "fleet-start.config.ps1").write_text(
        "@{\n  BackendPort = 1\n  FrontendPort = 12345\n}"
    )
    assert generate._resolve_base_url("x", None) == "http://127.0.0.1:12345"
    assert generate._resolve_base_url("x", "localhost:99/") == "http://localhost:99"


def test_a_running_target_is_used_as_it_is(data):
    with (
        patch.object(generate, "_is_reachable", AsyncMock(return_value=True)),
        patch.object(generate, "_stop_hung_webapp") as stop,
    ):
        assert asyncio.run(generate._ensure_target_running("x", "http://127.0.0.1:1")) is True
    stop.assert_not_called()


@pytest.mark.skipif(sys.platform != "win32", reason="uses Windows processes")
def test_only_a_process_of_the_repo_is_stopped(data):
    """A listener started from the repo's folder is stopped, any other is left alone."""
    code = (
        "import socket,time\n"
        "s=socket.socket(); s.bind(('127.0.0.1',0)); s.listen()\n"
        "print(s.getsockname()[1],flush=True); time.sleep(60)\n"
    )
    repo = data / "repos" / "x"
    other = data / "repos" / "x-other"
    procs = {}
    for folder in (repo, other):
        folder.mkdir()
        (folder / "serve.py").write_text(code)
        # the base interpreter: a venv's python.exe is a launcher with a child process
        python = getattr(sys, "_base_executable", sys.executable)
        p = subprocess.Popen([python, str(folder / "serve.py")], stdout=subprocess.PIPE, text=True)
        assert p.stdout is not None
        procs[folder] = (p, int(p.stdout.readline()))
    try:
        for _, port in procs.values():
            generate._stop_hung_webapp(repo, port)
        assert procs[repo][0].wait(timeout=10) is not None
        assert procs[other][0].poll() is None
        with socket.create_connection(("127.0.0.1", procs[other][1]), timeout=5):
            pass
    finally:
        for p, _ in procs.values():
            p.kill()


# ── script values ───────────────────────────────────────────────────────────


def _generate(data, **kwargs) -> dict:
    """Run demo_vid_generate up to the check of the target and return the saved script."""
    with (
        patch.object(generate, "missing_for_recording", AsyncMock(return_value=[])),
        patch.object(generate, "_ensure_target_running", AsyncMock(return_value=False)),
    ):
        asyncio.run(
            generate.demo_vid_generate(repo="demo", base_url="http://127.0.0.1:1", **kwargs)
        )
    path = data / "data" / "videos" / "demo" / "narration.yaml"
    return yaml.safe_load(path.read_text(encoding="utf-8"))


SCRIPT = yaml.dump(
    {
        "voice": "sky",
        "aspect_ratio": "9:16",
        "resolution": "1080p",
        "bg_music": True,
        "steps": [{"action": "goto", "url": "/"}, {"action": "end", "say": "Tschüss"}],
    }
)


def test_the_scripts_own_values_are_kept(data):
    saved = _generate(data, script_yaml=SCRIPT)
    assert (saved["voice"], saved["aspect_ratio"], saved["resolution"]) == ("sky", "9:16", "1080p")
    assert saved["bg_music"] is True
    assert saved["steps"][-1]["wait"] == 2


def test_the_callers_values_win(data):
    saved = _generate(data, script_yaml=SCRIPT, voice="adam", aspect_ratio="16:9")
    assert (saved["voice"], saved["aspect_ratio"]) == ("adam", "16:9")


def test_missing_programs_are_named(data):
    missing = [{"name": "Node.js", "ok": False, "fix": "install node"}]
    with patch.object(generate, "missing_for_recording", AsyncMock(return_value=missing)):
        r = asyncio.run(generate.demo_vid_generate(repo="demo", script_yaml=SCRIPT))
    assert "Node.js" in r["error"] and r["suggestions"] == ["install node"]


@pytest.mark.parametrize(
    "steps",
    [
        "[]",
        "[text]",
        "[{action: goto}]",
        "[{action: hold, wait: long}]",
        "[{action: hold, wait: -1}]",
        "[{action: hold, wait: .nan}]",
        "[{action: hold, say: 5}]",
        "[{action: hold, say: [a]}]",
    ],
)
def test_unusable_steps_are_refused(steps):
    assert validate_script(f"steps: {steps}")["success"] is False


# ── refine ──────────────────────────────────────────────────────────────────


def test_refine_finds_only_the_named_video(data):
    for repo in ("docker-mcp", "arxiv-mcp"):
        _video(data, repo)
    assert refine._find_repo("docker-mcp") == "docker-mcp"
    assert refine._find_repo("docker-mcp-final") == "docker-mcp"
    for name in ("docker", "mcp", "docker-mcp-other", "../videos/docker-mcp"):
        assert refine._find_repo(name) is None, name


def test_refine_changes_nothing_it_does_not_understand(data):
    folder = _video(data, "demo")
    before = (folder / "narration.yaml").read_text()
    with patch.object(generate, "demo_vid_generate", AsyncMock()) as run:
        r = asyncio.run(refine.demo_vid_refine(video_name="demo", feedback="make it nicer"))
    assert r["success"] is False and r["suggestions"]
    run.assert_not_called()
    assert (folder / "narration.yaml").read_text() == before


def test_refine_instructions():
    def script() -> dict:
        return {
            "voice": "heart",
            "steps": [{"action": "goto", "wait": 3, "say": "a"}, {"action": "end", "say": "b"}],
        }

    s = script()
    assert refine.apply_feedback(s, "Wait to 4.5, voice to Sky") == ["wait 4.5 s", "voice sky"]
    assert s["steps"][0]["wait"] == 4.5 and s["voice"] == "sky"

    s = script()
    refine.apply_feedback(s, "say: Please wait 9 seconds: voice to adam")
    assert s["steps"][-1]["say"] == "Please wait 9 seconds: voice to adam"
    assert s["steps"][0]["wait"] == 3 and s["voice"] == "heart"

    s = script()
    refine.apply_feedback(s, "add step: One more thing.")
    assert [x["action"] for x in s["steps"]] == ["goto", "hold", "end"]
    assert s["steps"][1]["say"] == "One more thing."
    assert refine.apply_feedback(script(), "the voice is too loud") == []


# ── README ──────────────────────────────────────────────────────────────────

README = "# App\r\n\r\nIntro.\r\n\r\n```\r\n## no heading\r\n```\r\n\r\n## Preview\r\n\r\nMine.\r\n"


def test_readme_keeps_everything_else():
    out = app_module.readme_with_videos(README, ["docs/final.mp4"], "docs/p.jpg")
    block = (
        "<!-- demo-vid:start -->\r\n[![Demo video](docs/p.jpg)](docs/final.mp4)\r\n"
        "<!-- demo-vid:end -->\r\n\r\n"
    )
    assert out.replace(block, "") == README
    assert out.index("demo-vid:start") < out.index("## Preview")
    assert app_module.readme_with_videos(out, ["docs/final.mp4"], "docs/p.jpg") == out
    assert "x.mp4" in app_module.readme_with_videos("# Only a title", ["x.mp4"], None)


def test_insert(data):
    _video(data, "demo")
    assert client.post("/api/videos/demo/insert").json()["success"] is False  # no such repo
    assert not (data / "repos" / "demo").exists()
    (data / "repos" / "demo").mkdir()
    (data / "repos" / "demo" / "README.md").write_bytes(README.encode())
    assert client.post("/api/videos/demo/insert").json()["success"] is True
    assert (data / "repos" / "demo" / "docs" / "screenshots" / "final.mp4").exists()
    assert b"\r\nMine.\r\n" in (data / "repos" / "demo" / "README.md").read_bytes()


# ── lists ───────────────────────────────────────────────────────────────────


def test_videos_and_scripts_are_listed(data):
    _video(data, "demo")
    own = data / "repos" / "tool" / "docs" / "demo-vid"
    own.mkdir(parents=True)
    (own / "narration.yaml").write_text("title: Tour\nsteps: [{action: end}]")
    videos = client.get("/api/videos").json()["videos"]
    assert [(v["repo"], v["path"]) for v in videos] == [("demo", "/videos/demo/final.mp4")]
    scripts = client.get("/api/scripts").json()["scripts"]
    assert [(s["repo"], s["source"], s["title"]) for s in scripts] == [
        ("demo", "video", "demo"),
        ("tool", "repo", "Tour"),
    ]


def test_repos_are_those_on_this_computer(data):
    for name in ("chitchat", "zebra"):
        (data / "repos" / name / "webapp").mkdir(parents=True)
        (data / "repos" / name / "webapp" / "package.json").write_text("{}")
    (data / "repos" / "no-webapp").mkdir()
    r = client.get("/api/repos").json()
    assert r["categories"] == [
        {"name": "Communication", "repos": ["chitchat"]},
        {"name": "Other", "repos": ["zebra"]},
    ]


def test_no_repos_folder(data, monkeypatch):
    monkeypatch.setattr(config, "repos_root", data / "missing")
    r = client.get("/api/repos").json()
    assert r["categories"] == [] and "missing" in r["message"]
    assert client.get("/api/prerequisites").json()["repos_root_exists"] is False


# ── queue, start, settings ──────────────────────────────────────────────────


def test_a_job_that_ran_during_a_crash_is_failed(tmp_path):
    file = tmp_path / "queue.json"
    jobs = {s: {"id": s, "repo": "x", "status": s, "created_at": 1} for s in ("running", "pending")}
    file.write_text(json.dumps(jobs))
    q = JobQueue(file)
    assert q.get_job("running")["status"] == "running"  # reading alone changes nothing

    async def start() -> None:
        with patch.object(q, "_process_queue", AsyncMock()):
            await q.start_worker()

    asyncio.run(start())
    assert q.get_job("running")["status"] == "failed"
    assert q.get_job("pending")["status"] == "pending"
    assert q._work_queue.qsize() == 1


def test_port_alone_does_not_start_the_web_server(monkeypatch):
    for name in ("MCP_TRANSPORT", "MCP_PORT"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("PORT", "11134")
    assert main_module._parse_args([]).serve is False
    args = main_module._parse_args(["--serve", "--host", "0.0.0.0", "--port", "5"])
    assert (args.serve, args.host, args.port) == (True, "0.0.0.0", 5)
    monkeypatch.setenv("MCP_TRANSPORT", "http")
    monkeypatch.setenv("MCP_PORT", "77")
    args = main_module._parse_args([])
    assert (args.serve, args.port) == (True, 77)
    assert main_module._parse_args(["--stdio"]).serve is False


def test_old_install_is_moved_once(tmp_path):
    install, home = tmp_path / "app", tmp_path / "home"
    (install / "data" / "videos").mkdir(parents=True)
    (install / "data" / "videos" / "a.mp4").write_text("a")
    (install / "resources").mkdir()
    (install / "resources" / ".env").write_text("X=1")
    (install / "resources" / ".env.example").write_text("X=1")
    assert config_module.adopt_old_install(install, home) == ["data"]  # .env is the example
    assert (home / "data" / "videos" / "a.mp4").exists()

    (install / "data").mkdir()
    (install / "data" / "b.mp4").write_text("b")
    (install / "resources" / ".env").write_text("X=2")
    assert config_module.adopt_old_install(install, home) == [".env"]
    assert (install / "data" / "b.mp4").exists()  # never merged, never deleted
    assert (home / ".env").read_text() == "X=2"


def test_settings_file_of_the_old_installer_is_not_adopted(tmp_path, monkeypatch):
    """The update has replaced .env.example, so only the hash tells it from the user's file."""
    install, home = tmp_path / "app", tmp_path / "home"
    (install / "resources").mkdir(parents=True)
    (install / "resources" / ".env.example").write_text("NEW=1")
    old_env = install / "resources" / ".env"
    old_env.write_text("PORT=11134")
    digest = hashlib.sha256(old_env.read_bytes()).hexdigest()
    monkeypatch.setattr(config_module, "_SHIPPED_ENV_SHA256", digest)
    assert config_module.adopt_old_install(install, home) == []
    assert not (home / ".env").exists()


def test_empty_setting_switches_a_service_off(monkeypatch):
    monkeypatch.delenv("X_URL", raising=False)
    assert config_module._service("X_URL", "http://a/") == "http://a"
    monkeypatch.setenv("X_URL", "")
    assert config_module._service("X_URL", "http://a") is None
    assert os.path.isabs(config_module._data_dir())
