from enum import StrEnum


class ProjectRole(StrEnum):
    OWNER = "owner"
    EDITOR = "editor"
    VIEWER = "viewer"


def can_read_project(role: ProjectRole | str) -> bool:
    return role in {ProjectRole.OWNER, ProjectRole.EDITOR, ProjectRole.VIEWER}


def can_manage_project(role: ProjectRole | str) -> bool:
    return role in {ProjectRole.OWNER, ProjectRole.EDITOR}
