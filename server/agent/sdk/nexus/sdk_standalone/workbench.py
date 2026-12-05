"""Typed workbench plans persisted in one conversation's TASKS.json."""

import json
import logging
import os
import stat
from pathlib import Path
from typing import Literal, get_args

from nexus.sdk_standalone.files import atomic_write_text
from pydantic import BaseModel, Field, ValidationError, field_validator

logger = logging.getLogger(__name__)


# Type alias for task tracker status
TaskTrackerStatusType = Literal["todo", "in_progress", "done"]

# Models trained on other agents' todo tools send these names for our statuses.
_STATUS_ALIASES: dict[str, TaskTrackerStatusType] = {
    "pending": "todo",
    "to_do": "todo",
    "completed": "done",
    "complete": "done",
}


class TaskItem(BaseModel):
    title: str = Field(..., description="A brief title for the task.")
    notes: str = Field("", description="Additional details or notes about the task.")
    status: TaskTrackerStatusType = Field(
        "todo",
        description="The current status of the task. One of 'todo', 'in_progress', or 'done'.",
    )

    @field_validator("status", mode="before")
    @classmethod
    def _normalize_status(cls, value: object) -> object:
        if not isinstance(value, str):
            return value
        normalized = value.strip().lower().replace("-", "_").replace(" ", "_")
        if normalized in get_args(TaskTrackerStatusType):
            return normalized
        return _STATUS_ALIASES.get(normalized, value)


def load_tasks(directory: Path) -> list[TaskItem]:
    """Load tasks from the TASKS.json file if it exists."""
    tasks_file = directory / "TASKS.json"
    if not tasks_file.exists() or tasks_file.is_symlink():
        return []

    try:
        # Read only a regular state file, including when its path changes during open.
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
        with os.fdopen(os.open(tasks_file, flags), encoding="utf-8") as f:
            if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
                return []
            return [TaskItem.model_validate(d) for d in json.load(f)]
    except (OSError, json.JSONDecodeError, TypeError, ValidationError) as e:
        logger.warning(f"Failed to load tasks from {tasks_file}: {e}. Starting with an empty task list.")
        return []


def save_tasks(directory: Path, tasks: list[TaskItem]) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    atomic_write_text(
        directory / "TASKS.json",
        json.dumps([task.model_dump() for task in tasks], indent=2),
    )
