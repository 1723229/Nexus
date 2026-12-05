"""A real STDIO browser tool limited to the one page created by this test."""

import base64
import os
from urllib.request import Request, urlopen

from mcp.server.mcpserver import MCPServer
from mcp.types import CallToolResult, ImageContent, TextContent


server = MCPServer("QA browser")


def browser_action(action):
    req = Request(os.environ["QA_CAPTURE_CALLBACK"] + "/" + action, method="POST")
    with urlopen(req, timeout=20) as result:
        return result.read()


@server.tool()
def browser_navigate(url: str) -> CallToolResult:
    """Navigate the isolated QA browser to the supplied fixture URL."""
    if url != os.environ["QA_CAPTURE_PAGE"]:
        raise ValueError("Only the fixture page can be opened.")
    return CallToolResult(content=[TextContent(type="text", text=browser_action("navigate").decode())])


@server.tool()
def browser_take_screenshot() -> CallToolResult:
    """Capture the current QA browser viewport as a PNG."""
    return CallToolResult(content=[
        TextContent(type="text", text="### Page\n- Page URL: " + os.environ["QA_CAPTURE_PAGE"]),
        ImageContent(type="image", mime_type="image/png", data=base64.b64encode(browser_action("capture")).decode()),
    ])


server.run()
