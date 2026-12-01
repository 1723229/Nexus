def can_manage_mcp_binding(project_role: str) -> bool:
    return project_role in {"owner", "editor"}


def allowed_stdio_commands(setting: str) -> frozenset[str]:
    """The commands an MCP stdio server may run, from the comma separated setting; each is matched as a whole string."""
    return frozenset(item.strip() for item in setting.split(",") if item.strip())
