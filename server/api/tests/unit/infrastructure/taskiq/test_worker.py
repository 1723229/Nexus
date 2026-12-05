"""What the worker entry point registers, in a project of any shape."""

import ast
import os
import subprocess
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[4]

_WORKER_TASKS = """
import src.infrastructure.taskiq.worker as worker

registered = sorted(worker.default_broker.get_all_tasks())

from importlib import import_module

from src.wiring.tasks import TASK_MODULES

declared = set()
for name in TASK_MODULES:
    module = import_module(name)
    declared |= {task.task_name for task in vars(module).values() if hasattr(task, "task_name")}

print("DECLARED", sorted(declared))
print("REGISTERED", registered)
"""


def _cold_worker() -> tuple[list[str], list[str]]:
    """The tasks a ``taskiq worker`` process would find, and the ones the wiring names.

    The registry is read before anything else is imported, because importing a task module
    is what registers its tasks.
    """
    environment = {**os.environ, "PYTHONPATH": str(BACKEND)}

    result = subprocess.run([sys.executable, "-c", _WORKER_TASKS], cwd=BACKEND, env=environment, capture_output=True, text=True)

    assert result.returncode == 0, result.stderr
    reported = {
        label: ast.literal_eval(names)
        for label, _, names in (line.partition(" ") for line in result.stdout.splitlines())
        if label in ("DECLARED", "REGISTERED")
    }
    return reported["DECLARED"], reported["REGISTERED"]


def test_the_worker_registers_every_task_the_wiring_names_and_no_others():
    """Whatever this project selected: a task the worker doesn't know drops its messages."""
    declared, registered = _cold_worker()

    assert registered == declared


_WORKER_FOREIGN_KEYS = """
import src.infrastructure.taskiq.worker  # noqa: F401

from src.infrastructure.database.session import Base

unresolved = []
for table in Base.metadata.tables.values():
    for foreign_key in table.foreign_keys:
        try:
            foreign_key.column
        except Exception:
            unresolved.append(f"{table.name}.{foreign_key.parent.name}")

print("UNRESOLVED", sorted(unresolved))
"""


def test_a_cold_worker_resolves_every_foreign_key_so_its_first_query_does_not_fail():
    """A task whose model points at another module's table must find that table in the worker.

    The scheduled-task poller crashed on every run with ``NoReferencedTableError`` because the worker
    imported the task modules but never the user model its foreign key names.
    """
    environment = {**os.environ, "PYTHONPATH": str(BACKEND)}

    result = subprocess.run(
        [sys.executable, "-c", _WORKER_FOREIGN_KEYS], cwd=BACKEND, env=environment, capture_output=True, text=True
    )

    assert result.returncode == 0, result.stderr
    reported = [line for line in result.stdout.splitlines() if line.startswith("UNRESOLVED ")]
    assert reported, result.stdout
    assert ast.literal_eval(reported[-1].removeprefix("UNRESOLVED ")) == []
