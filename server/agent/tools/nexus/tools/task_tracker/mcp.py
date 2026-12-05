"""Compatibility entry point for saved Codex workbench configurations."""

import sys
from pathlib import Path

from nexus.sdk_standalone.workbench_mcp import TaskSnapshot as TaskSnapshot
from nexus.sdk_standalone.workbench_mcp import main

if __name__ == "__main__":
    main(Path(sys.argv[1]))
