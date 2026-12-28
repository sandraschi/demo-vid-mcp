# -*- mode: python ; coding: utf-8 -*-
# PyInstaller spec: demo-vid-mcp-backend.exe for the desktop installer.
# Built by src-tauri/build.ps1 (from the project venv, never a global pyinstaller).
#
# The entry point is run_server.py, not src/demo_vid_mcp/__main__.py: a frozen __main__.py has no
# package context, so its relative imports fail ("attempted relative import with no known parent
# package").
from PyInstaller.utils.hooks import copy_metadata

datas = [("src/demo_vid_mcp", "demo_vid_mcp")]  # includes pipeline/playwright-capture.js
# Read at run time through importlib.metadata
for pkg in ("fastmcp", "mcp", "prefab_ui", "opentelemetry-api", "email-validator"):
    try:
        datas += copy_metadata(pkg, recursive=pkg == "opentelemetry-api")
    except Exception as e:
        print(f"no metadata for {pkg}: {e}")

a = Analysis(
    ["run_server.py"],
    pathex=["src"],
    binaries=[],
    datas=datas,
    hiddenimports=[
        "uvicorn.logging",
        "uvicorn.loops",
        "uvicorn.loops.asyncio",
        "uvicorn.protocols",
        "uvicorn.protocols.http",
        "uvicorn.protocols.http.httptools_impl",
        "uvicorn.protocols.http.h11_impl",
        "uvicorn.lifespan",
        "uvicorn.lifespan.on",
        "h11",
        "beartype",
        "websockets",
        "sqlite3",
        "_strptime",
        "_datetime",
        "cachetools",
        "pytz",
        "jsonschema",
        "joserfc",
        "joserfc.jwk",
        "joserfc.jwt",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "setuptools", "pip", "wheel", "_distutils_hack", "PIL", "pywinauto", "numpy"],
    noarchive=True,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="demo-vid-mcp-backend",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    # AI apps start this exe with --stdio, and a windowed exe has no stdout. The desktop app
    # starts it without a window.
    console=True,
)
