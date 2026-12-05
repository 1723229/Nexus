"""Expose the conversation-local task tracker to a Codex ACP subprocess."""

import sys
from pathlib import Path
from typing import Literal

from mcp.server.mcpserver import MCPServer
from nexus.sdk_standalone.workbench import TaskItem, load_tasks, save_tasks
from pydantic import BaseModel


class TaskSnapshot(BaseModel):
    command: Literal["view", "plan"]
    task_list: list[TaskItem]


def main(state_dir: Path) -> None:
    server = MCPServer("nexus-workbench-tasks")

    @server.tool(structured_output=True)
    def task_tracker(command: Literal["view", "plan"], task_list: list[TaskItem] | None = None) -> TaskSnapshot:
        """Track a multi-step task in this conversation's workbench when no native plan tool is available.

        Use view to read the saved list. Use plan with the entire list to set
        titles, notes and statuses (todo, in_progress, done). An empty list clears it.
        """
        if state_dir.resolve() != state_dir or not state_dir.is_dir():
            raise ValueError("The conversation state directory is unavailable.")
        if command == "view":
            tasks = load_tasks(state_dir)
        else:
            if task_list is None:
                raise ValueError("Supply the full task_list to update the plan.")
            try:
                save_tasks(state_dir, task_list)
            except OSError as exc:
                raise ValueError("Could not persist the workbench task list.") from exc
            tasks = task_list
        return TaskSnapshot(command=command, task_list=tasks)

    server.run()


if __name__ == "__main__":
    main(Path(sys.argv[1]))
