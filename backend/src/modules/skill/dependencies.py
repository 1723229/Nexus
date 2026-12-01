from typing import Annotated

from fastapi import Depends

from ...infrastructure.object_storage import get_object_storage
from .service import SkillService

_storage = get_object_storage()


def get_skill_service() -> SkillService:
    return SkillService(_storage)


SkillServiceDep = Annotated[SkillService, Depends(get_skill_service)]
