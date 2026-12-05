from typing import Annotated

from fastapi import Depends

from .service import ProjectService


def get_project_service() -> ProjectService:
    return ProjectService()


ProjectServiceDep = Annotated[ProjectService, Depends(get_project_service)]
