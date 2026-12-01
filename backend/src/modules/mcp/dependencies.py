from typing import Annotated

from fastapi import Depends

from .service import MCPService


def get_mcp_service() -> MCPService:
    return MCPService()


MCPServiceDep = Annotated[MCPService, Depends(get_mcp_service)]
