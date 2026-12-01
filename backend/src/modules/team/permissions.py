from enum import StrEnum

from ...infrastructure.permissions import register_permissions


@register_permissions("team")
class TeamPermissionName(StrEnum):
    READ = "team.read"
    CREATE = "team.create"
    UPDATE = "team.update"
    DELETE = "team.delete"
    MANAGE_MEMBERS = "team.manage_members"
