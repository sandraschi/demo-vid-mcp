"""Entry point - dual transport: stdio (MCP) or HTTP (FastAPI + webapp)."""

import argparse
import asyncio
import logging
import os

from .config import config


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="demo-vid-mcp", allow_abbrev=False)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--serve", action="store_true", help="Start the HTTP server")
    mode.add_argument("--stdio", action="store_true", help="Speak MCP over stdio (default)")
    parser.add_argument("--port", type=int, help="HTTP port")
    parser.add_argument("--host", default=config.host, help="HTTP host")
    parser.add_argument("--log-level", default=config.log_level, help="Log level")
    args = parser.parse_args(argv)

    # PORT alone does not start the web server: it is a line of .env.example, and with it
    # an AI app that expects MCP on stdio got an HTTP server instead.
    transport = os.environ.get("MCP_TRANSPORT", "").lower()
    if args.stdio or (transport == "stdio" and not args.serve):
        args.serve = False
    elif transport in ("http", "streamable-http", "sse") or os.environ.get("MCP_PORT"):
        args.serve = True
    if args.port is None:
        args.port = int(os.environ.get("MCP_PORT") or config.backend_port)
    return args


def main() -> None:
    args = _parse_args()
    # stderr: on stdio, stdout belongs to the MCP protocol
    logging.basicConfig(level=getattr(logging, args.log_level.upper(), logging.INFO))

    if args.serve:
        import uvicorn

        from .app import app

        uvicorn.run(app, host=args.host, port=args.port, log_level=args.log_level.lower())
    else:
        from .server import mcp

        asyncio.run(mcp.run_stdio_async(show_banner=False))


if __name__ == "__main__":
    main()
