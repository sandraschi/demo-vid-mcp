"""Test that all MCP tools are properly registered."""

import asyncio

import demo_vid_mcp.server as s


def test_all_tools_registered():
    """Verify the side-effect imports in server.py registered all tools.

    Without this test, ruff --fix silently removes the noqa: F401 imports
    in server.py, causing tools to disappear. This test catches that.
    """
    tools = asyncio.run(s.mcp.list_tools())
    names = {t.name for t in tools}
    expected = {
        "demo_vid_generate",
        "demo_vid_list",
        "demo_vid_refine",
        "demo_vid_script_draft",
        "demo_vid_list_pages",
        "demo_vid_script_validate",
        "demo_vid_help",
        "demo_vid_shutdown",
    }
    missing = expected - names
    assert not missing, f"Tool imports stripped by ruff --fix: missing {missing}"


def test_help_and_diagnostics_name_every_tool():
    from demo_vid_mcp.app import _TOOL_NAMES
    from demo_vid_mcp.tools.help import demo_vid_help

    names = {t.name for t in asyncio.run(s.mcp.list_tools())}
    listed = asyncio.run(demo_vid_help())["tools"]
    assert {t["name"] for t in listed} == names == set(_TOOL_NAMES)
    assert all(t["description"] for t in listed)
