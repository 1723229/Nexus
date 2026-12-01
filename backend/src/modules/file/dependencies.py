from typing import Annotated

from fastapi import Depends

from ...infrastructure.object_storage import get_object_storage
from .service import FileService

_storage = get_object_storage()


def get_file_service() -> FileService:
    return FileService(_storage)


FileServiceDep = Annotated[FileService, Depends(get_file_service)]
