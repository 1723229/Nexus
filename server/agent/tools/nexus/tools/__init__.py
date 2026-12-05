"""Runtime tools package.

This is the primary import surface for the published ``tools``
distribution.

Most tool implementations live in explicit submodules (e.g.
``nexus.tools.terminal``). However, we also provide a small set of
convenience re-exports here for the most common tools and presets.

The curated public surface is tracked via ``__all__`` so CI can detect breaking
changes.
"""

from importlib.metadata import PackageNotFoundError, version

from nexus.tools.file_editor import FileEditorTool
from nexus.tools.preset.default import (
    get_default_agent,
    get_default_tools,
    register_builtins_agents,
    register_default_tools,
)
from nexus.tools.task_tracker import TaskTrackerTool
from nexus.tools.terminal import TerminalTool


try:
    __version__ = version("tools")
except PackageNotFoundError:
    __version__ = "0.0.0"  # fallback for editable/unbuilt environments


__all__ = [
    "__version__",
    "FileEditorTool",
    "TaskTrackerTool",
    "TerminalTool",
    "get_default_agent",
    "get_default_tools",
    "register_default_tools",
    "register_builtins_agents",
]
