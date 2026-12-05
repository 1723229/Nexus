import json
import subprocess
import sys
from importlib.util import find_spec
from pathlib import Path

import pytest
from nexus.sdk_standalone.workbench import TaskItem, load_tasks, save_tasks


def test_workbench_worker_loads_without_the_agent_runtime(tmp_path: Path):
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys; import nexus.sdk_standalone.workbench_mcp; "
            "print([k for k in ('nexus.sdk', 'litellm') if k in sys.modules])",
        ],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=True,
    )
    assert result.stdout.strip() == "[]"


def test_native_and_standalone_tools_share_saved_tasks(tmp_path: Path):
    if find_spec("nexus.tools") is None:
        pytest.skip("The optional native tools package is not installed")
    from nexus.tools.task_tracker import TaskTrackerAction, TaskTrackerExecutor

    task = TaskItem.model_validate({"title": "Review", "status": "pending"})
    save_tasks(tmp_path, [task])
    executor = TaskTrackerExecutor(str(tmp_path))
    assert executor(TaskTrackerAction(command="view")).task_list == [task]

    done = task.model_copy(update={"status": "done"})
    assert not executor(TaskTrackerAction(command="plan", task_list=[done])).is_error
    assert load_tasks(tmp_path) == [done]
    assert json.loads((tmp_path / "TASKS.json").read_text()) == [
        {"title": "Review", "notes": "", "status": "done"}
    ]
