"""A project's memory read through the full route layer, as members and outsiders, on two real workers."""

import uuid
from pathlib import Path
from typing import Any

import httpx

from src.modules.project.models import ProjectMember, ProjectMemberRole

TOKEN = "project-memory-e2e-token-77"
OUTSIDE = "outside-secret-e2e-88"


async def _project(owner: httpx.AsyncClient, visibility: str = "private") -> int:
    made = await owner.post("/api/v1/projects", json={"name": f"memory-{uuid.uuid4().hex[:8]}", "visibility": visibility})
    assert made.status_code == 201, made.text[:300]

    return int(made.json()["id"])


def _memory(tmp_path: Path, project: int) -> Path:
    directory = tmp_path / "data" / "projects" / str(project) / "memory"
    directory.mkdir(parents=True)

    return directory


async def _join(live: Any, name: str, project: int, role: ProjectMemberRole) -> None:
    async with live.sessions() as db:
        db.add(ProjectMember(project_id=project, user_id=live.users[name], role=role.value))
        await db.commit()


async def test_a_member_lists_and_reads_only_plain_files(live: Any, tmp_path: Path):
    owner = await live.signed_in("owner")
    project = await _project(owner)
    directory = _memory(tmp_path, project)
    outside = tmp_path / "outside.md"
    outside.write_text(OUTSIDE)
    (directory / "MEMORY.md").write_text(f"{TOKEN}\n")
    (directory / "zeta.md").write_text("later")
    (directory / ".hidden").write_text("hidden")
    (directory / "folder.md").mkdir()
    (directory / "link.md").symlink_to(outside)

    for _ in range(6):
        listed = await owner.get(f"/api/v1/projects/{project}/memory")
        assert listed.status_code == 200, listed.text[:300]
        assert [item["name"] for item in listed.json()] == ["MEMORY.md", "zeta.md"]
        assert OUTSIDE not in listed.text

    read = await owner.get(f"/api/v1/projects/{project}/memory/MEMORY.md")

    assert read.status_code == 200, read.text[:300]
    assert read.json()["name"] == "MEMORY.md"
    assert read.json()["content"] == f"{TOKEN}\n"


async def test_a_project_with_no_memory_yet_lists_nothing_and_has_no_file_to_read(live: Any):
    owner = await live.signed_in("owner")
    project = await _project(owner)

    listed = await owner.get(f"/api/v1/projects/{project}/memory")
    read = await owner.get(f"/api/v1/projects/{project}/memory/MEMORY.md")

    assert listed.status_code == 200, listed.text[:300]
    assert listed.json() == []
    assert read.status_code == 404, read.text[:300]


async def test_a_viewer_reads_the_memory_too(live: Any, tmp_path: Path):
    owner = await live.signed_in("owner")
    viewer = await live.signed_in("viewer")
    project = await _project(owner)
    (_memory(tmp_path, project) / "MEMORY.md").write_text(f"{TOKEN}\n")
    await _join(live, "viewer", project, ProjectMemberRole.VIEWER)

    listed = await viewer.get(f"/api/v1/projects/{project}/memory")
    read = await viewer.get(f"/api/v1/projects/{project}/memory/MEMORY.md")

    assert listed.status_code == 200, listed.text[:300]
    assert [item["name"] for item in listed.json()] == ["MEMORY.md"]
    assert read.status_code == 200, read.text[:300]
    assert TOKEN in read.json()["content"]


async def test_someone_outside_a_listed_project_sees_it_but_not_its_memory(live: Any, tmp_path: Path):
    owner = await live.signed_in("owner")
    outsider = await live.signed_in("outsider")
    project = await _project(owner, "listed")
    (_memory(tmp_path, project) / "MEMORY.md").write_text(f"{TOKEN}\n")

    seen = await outsider.get(f"/api/v1/projects/{project}")
    listed = await outsider.get(f"/api/v1/projects/{project}/memory")
    read = await outsider.get(f"/api/v1/projects/{project}/memory/MEMORY.md")

    assert seen.status_code == 200, seen.text[:300]
    assert listed.status_code == 403, listed.text[:300]
    assert read.status_code == 403, read.text[:300]
    assert TOKEN not in listed.text + read.text


async def test_someone_outside_a_private_project_and_a_missing_project_both_answer_404(live: Any, tmp_path: Path):
    owner = await live.signed_in("owner")
    outsider = await live.signed_in("outsider")
    project = await _project(owner, "private")
    (_memory(tmp_path, project) / "MEMORY.md").write_text(f"{TOKEN}\n")

    hidden = await outsider.get(f"/api/v1/projects/{project}/memory")
    hidden_file = await outsider.get(f"/api/v1/projects/{project}/memory/MEMORY.md")
    missing = await outsider.get("/api/v1/projects/999999/memory")

    assert hidden.status_code == 404, hidden.text[:300]
    assert hidden_file.status_code == 404, hidden_file.text[:300]
    assert missing.status_code == 404, missing.text[:300]
    assert hidden.json()["detail"] == missing.json()["detail"]
    assert TOKEN not in hidden.text + hidden_file.text


async def test_names_that_leave_the_directory_or_name_a_link_or_a_folder_read_nothing(live: Any, tmp_path: Path):
    owner = await live.signed_in("owner")
    project = await _project(owner)
    directory = _memory(tmp_path, project)
    outside = tmp_path / "outside.md"
    outside.write_text(OUTSIDE)
    (directory / "link.md").symlink_to(outside)
    (directory / "folder.md").mkdir()
    (directory / ".hidden").write_text("hidden")

    for name in ("link.md", "folder.md", ".hidden", "..%2Foutside.md", "%2e%2e%2foutside.md", "absent.md"):
        answered = await owner.get(f"/api/v1/projects/{project}/memory/{name}")

        assert answered.status_code == 404, (name, answered.status_code, answered.text[:200])
        assert OUTSIDE not in answered.text, name


async def test_nobody_signed_out_reads_a_projects_memory(live: Any):
    async with httpx.AsyncClient(base_url=live.base, timeout=30) as anonymous:
        listed = await anonymous.get("/api/v1/projects/1/memory")
        read = await anonymous.get("/api/v1/projects/1/memory/MEMORY.md")

    assert listed.status_code == 401, listed.text[:300]
    assert read.status_code == 401, read.text[:300]
