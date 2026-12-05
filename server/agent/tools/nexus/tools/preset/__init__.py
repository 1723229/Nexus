"""
Agent presets for Nexus SDK.

This package provides predefined agent configurations (tool bundles)
that can be used out of the box. Presets are intended as starting points
for common use cases, such as a default production agent with shell access,
file editing, task tracking, and selected MCP integrations.

Usage:
    from nexus.tools.preset.default import default_tools

    tools = default_tools()

Notes:
- Presets are simple collections of tools and configuration, not a
  replacement for custom agents.
- They are stable entry points meant to reduce boilerplate for typical
  setups.
"""

from .default import (
    discover_builtin_agents,
    get_default_agent,
    register_builtins_agents,
)
from .task_outcome import (
    TaskOutcome,
    TaskOutcomeStatus,
)


__all__ = [
    "discover_builtin_agents",
    "get_default_agent",
    "register_builtins_agents",
    "TaskOutcome",
    "TaskOutcomeStatus",
]
