"""Tool: demo_vid_help - documentation."""

from demo_vid_mcp.server import mcp


@mcp.tool(name="demo_vid_help")
async def demo_vid_help() -> dict:
    """List all available demo-vid-mcp tools and their purpose.

    ## Return Format
    {"success": bool, "tools": [{"name": str, "description": str}], "message": str}
    """
    tools = sorted(await mcp.list_tools(), key=lambda t: t.name)
    return {
        "success": True,
        "tools": [
            {"name": t.name, "description": (t.description or "").strip().split("\n")[0]}
            for t in tools
        ],
        "message": f"{len(tools)} tools available. Use demo_vid_generate to produce a video.",
    }
