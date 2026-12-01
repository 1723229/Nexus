from src.modules.mcp.policy import allowed_stdio_commands, can_manage_mcp_binding


def test_project_editor_can_manage_mcp_binding() -> None:
    assert can_manage_mcp_binding("owner")
    assert can_manage_mcp_binding("editor")
    assert not can_manage_mcp_binding("viewer")


def test_the_stdio_allow_list_is_comma_separated_trimmed_and_matched_whole() -> None:
    allowed = allowed_stdio_commands(" python , /usr/bin/node,, ")

    assert allowed == {"python", "/usr/bin/node"}
    assert "pyth" not in allowed
    assert allowed_stdio_commands("") == frozenset()
