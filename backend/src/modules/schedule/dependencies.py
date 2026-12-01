from typing import Annotated

from fastapi import Depends

from .service import ScheduleService


def get_schedule_service() -> ScheduleService:
    return ScheduleService()


ScheduleServiceDep = Annotated[ScheduleService, Depends(get_schedule_service)]
