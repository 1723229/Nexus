"""A project's memory is read as plain files from one directory, and nothing outside it."""

import os
from pathlib import Path

import pytest

from src.modules.project.memory import MAX_BYTES, MAX_FILES, list_files, read_file


def test_a_missing_directory_lists_nothing(tmp_path: Path):
    assert list_files(tmp_path / "absent") == []


def test_the_index_comes_first_and_the_rest_by_name(tmp_path: Path):
    for name in ("zeta.md", "alpha.md", "MEMORY.md"):
        (tmp_path / name).write_text("x")

    assert [item.name for item in list_files(tmp_path)] == ["MEMORY.md", "alpha.md", "zeta.md"]


def test_only_plain_regular_files_are_listed(tmp_path: Path):
    (tmp_path / "kept.md").write_text("x")
    (tmp_path / ".hidden").write_text("x")
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "inner.md").write_text("x")
    outside = tmp_path.parent / f"{tmp_path.name}-outside.md"
    outside.write_text("secret")
    (tmp_path / "link.md").symlink_to(outside)

    assert [item.name for item in list_files(tmp_path)] == ["kept.md"]


def test_a_listing_is_capped(tmp_path: Path):
    for number in range(MAX_FILES + 5):
        (tmp_path / f"n{number:04d}.md").write_text("x")

    assert len(list_files(tmp_path)) == MAX_FILES


def test_a_file_is_read_with_its_text_size_and_revision(tmp_path: Path):
    (tmp_path / "MEMORY.md").write_text("remembered\n")

    found = read_file(tmp_path, "MEMORY.md")

    assert found is not None
    described, text = found
    assert text == "remembered\n"
    assert described.size == len("remembered\n")
    assert described.name == "MEMORY.md"
    assert described.updated_at.tzinfo is not None


def test_the_revision_moves_when_the_file_changes(tmp_path: Path):
    path = tmp_path / "note.md"
    path.write_text("one")
    first = read_file(tmp_path, "note.md")
    path.write_text("three")
    os.utime(path, ns=(1, 2_000_000_000))
    second = read_file(tmp_path, "note.md")

    assert first is not None and second is not None
    assert first[0].revision != second[0].revision


@pytest.mark.parametrize(
    "name",
    ["", ".", "..", "../escape.md", "a/b.md", "/etc/passwd", ".hidden", "note.md\n", "na\x00me.md", "a" * 201, "sp ace.md"],
)
def test_a_name_that_is_not_a_plain_file_name_reads_nothing(tmp_path: Path, name: str):
    (tmp_path / "note.md").write_text("x")

    assert read_file(tmp_path, name) is None


def test_a_link_is_not_followed_even_when_its_name_is_plain(tmp_path: Path):
    outside = tmp_path.parent / f"{tmp_path.name}-outside.md"
    outside.write_text("secret")
    (tmp_path / "MEMORY.md").symlink_to(outside)

    assert read_file(tmp_path, "MEMORY.md") is None


def test_a_directory_a_missing_file_a_big_file_and_binary_content_read_nothing(tmp_path: Path):
    (tmp_path / "folder.md").mkdir()
    (tmp_path / "big.md").write_bytes(b"a" * (MAX_BYTES + 1))
    (tmp_path / "binary.md").write_bytes(b"\xff\xfe\x00\x80")
    (tmp_path / "exact.md").write_bytes(b"a" * MAX_BYTES)

    assert read_file(tmp_path, "folder.md") is None
    assert read_file(tmp_path, "absent.md") is None
    assert read_file(tmp_path, "big.md") is None
    assert read_file(tmp_path, "binary.md") is None
    assert read_file(tmp_path, "exact.md") is not None


def test_a_named_pipe_with_a_plain_name_reads_nothing_and_does_not_block(tmp_path: Path):
    os.mkfifo(tmp_path / "pipe.md")

    assert read_file(tmp_path, "pipe.md") is None
    assert [item.name for item in list_files(tmp_path)] == []
