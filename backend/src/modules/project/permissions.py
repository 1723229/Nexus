from enum import StrEnum

from ...infrastructure.permissions import register_permissions


@register_permissions("project")
class ProjectPermissionName(StrEnum):
    READ = "project.read"
    CREATE = "project.create"
    UPDATE = "project.update"
    DELETE = "project.delete"
    MANAGE_MEMBERS = "project.manage_members"
