"""Workspace files on a real filesystem: where they land, name safety and concurrent writers."""

import asyncio
from pathlib import Path

import pytest

from src.infrastructure.acp.workspace import LocalWorkspace


def test_a_relative_path_is_refused_and_creates_nothing():
    with pytest.raises(ValueError, match="absolute"):
        LocalWorkspace(Path("relative-workspace-dir"))

    assert not Path("relative-workspace-dir").exists()


def test_the_directory_exists_once_the_workspace_does(tmp_path):
    workspace = LocalWorkspace(tmp_path / "a" / "b")

    assert workspace.path == tmp_path / "a" / "b"
    assert workspace.path.is_dir()


def test_a_conversation_workspace_has_a_fixed_layout(tmp_path):
    workspace = LocalWorkspace.for_conversation(tmp_path, 3, 7)

    assert workspace.path == tmp_path / "project-3" / "conversation-7"
    assert workspace.path.is_dir()


async def test_a_written_file_lands_in_the_workspace_with_its_bytes(tmp_path):
    workspace = LocalWorkspace(tmp_path / "ws")

    name = await workspace.write_file("notes.txt", b"hello")

    assert name == "notes.txt"
    assert (workspace.path / "notes.txt").read_bytes() == b"hello"


async def test_the_same_name_never_replaces_an_existing_file(tmp_path):
    workspace = LocalWorkspace(tmp_path / "ws")
    (workspace.path / "report.pdf").write_bytes(b"old")

    names = [await workspace.write_file("report.pdf", b"new-%d" % index) for index in range(2)]

    assert names == ["report (2).pdf", "report (3).pdf"]
    assert (workspace.path / "report.pdf").read_bytes() == b"old"
    assert (workspace.path / "report (2).pdf").read_bytes() == b"new-0"
    assert (workspace.path / "report (3).pdf").read_bytes() == b"new-1"


@pytest.mark.parametrize("name", ["../evil.txt", "..\\evil.txt", "/abs/evil.txt", "C:\\evil.txt"])
async def test_a_name_with_directories_is_reduced_to_its_last_part(tmp_path, name):
    workspace = LocalWorkspace(tmp_path / "ws")

    stored = await workspace.write_file(name, b"x")

    assert stored == "evil.txt"
    assert (workspace.path / "evil.txt").read_bytes() == b"x"
    assert not (tmp_path / "evil.txt").exists()


@pytest.mark.parametrize("name", ["", ".", "..", "dir/..", "../", "a\x00b"])
async def test_a_name_that_is_empty_or_unsafe_is_refused(tmp_path, name):
    workspace = LocalWorkspace(tmp_path / "ws")

    with pytest.raises(ValueError, match="invalid"):
        await workspace.write_file(name, b"x")

    assert list(workspace.path.iterdir()) == []


async def test_concurrent_writers_of_one_name_each_get_their_own_file(tmp_path):
    workspace = LocalWorkspace(tmp_path / "ws")

    names = await asyncio.gather(*(workspace.write_file("a.txt", str(index).encode()) for index in range(20)))

    assert len(set(names)) == 20
    assert {(workspace.path / name).read_bytes() for name in names} == {str(index).encode() for index in range(20)}
