from fastapi import APIRouter

from ..auth.deps import CurrentUserDep
from .providers import default_registry

router = APIRouter(tags=["ACP"])


@router.get("/providers")
async def list_acp_providers(_: CurrentUserDep) -> dict[str, list[dict[str, object]]]:
    return {
        "providers": [
            {"provider": spec.key, "name": spec.display_name, "command": list(spec.command)}
            for spec in default_registry().enabled()
        ]
    }
