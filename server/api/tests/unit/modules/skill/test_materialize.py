import multiprocessing
import os
from pathlib import Path

from src.modules.skill.materialize import DONE, _write


def test_relative_data_directory_preserves_parent_permissions(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    private = Path("private")
    private.mkdir(mode=0o700)
    _write(private / "1", [("nested/tool", 0o644, b"ok")])
    assert (private / "1/nested/tool").read_bytes() == b"ok"
    if os.name == "posix":
        assert private.stat().st_mode & 0o777 == 0o700


def _publish(directory, ready):
    ready.wait(timeout=30)
    _write(directory, [("scripts/tool", 0o755, b"published")])


def test_concurrent_publishers_repair_an_incomplete_version_once(tmp_path: Path):
    directory = tmp_path / "42"
    directory.mkdir()
    (directory / "incomplete").touch()
    ctx = multiprocessing.get_context("spawn")
    barrier = ctx.Barrier(3)
    workers = [ctx.Process(target=_publish, args=(directory, barrier)) for _ in range(3)]
    for process in workers:
        process.start()
    for process in workers:
        process.join(timeout=40)
        assert process.exitcode == 0
    marker = directory / DONE
    assert marker.is_file() and not (directory / "incomplete").exists()
    assert (directory / "scripts/tool").read_bytes() == b"published"
    original = directory.stat()
    _write(directory, [("other", 0o444, b"ignored")])
    assert os.path.samestat(directory.stat(), original)
    assert not (directory / "other").exists()
    assert not list(tmp_path.glob("*.tmp"))
