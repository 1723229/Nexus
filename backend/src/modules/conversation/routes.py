from fastapi import APIRouter

from ...infrastructure.auth.deps import CurrentPrincipalDep
from ...infrastructure.dependencies import AsyncSessionDep
from ..common.pagination import IntIdDep, ItemsPerPageDep, PageDep
from .dependencies import ConversationServiceDep
from .schemas import ConversationCreate, ConversationRead, MessageCreate, MessageRead

router = APIRouter(tags=["Conversations"])


@router.get("/", response_model=list[ConversationRead])
async def list_conversations(
    principal: CurrentPrincipalDep,
    db: AsyncSessionDep,
    service: ConversationServiceDep,
    page: PageDep = 1,
    items_per_page: ItemsPerPageDep = 100,
) -> list[ConversationRead]:
    return [
        ConversationRead.model_validate(conversation, from_attributes=True)
        for conversation in await service.list_for_user(principal.user_id, db)
    ]


@router.post("/", response_model=ConversationRead, status_code=201)
async def create_conversation(
    values: ConversationCreate, principal: CurrentPrincipalDep, db: AsyncSessionDep, service: ConversationServiceDep
) -> ConversationRead:
    return ConversationRead.model_validate(await service.create(values, principal.user_id, db), from_attributes=True)


@router.get("/{conversation_id}", response_model=ConversationRead)
async def get_conversation(
    conversation_id: IntIdDep, principal: CurrentPrincipalDep, db: AsyncSessionDep, service: ConversationServiceDep
) -> ConversationRead:
    return ConversationRead.model_validate(
        await service.get_for_user(conversation_id, principal.user_id, db), from_attributes=True
    )


@router.get("/{conversation_id}/messages", response_model=list[MessageRead])
async def list_messages(
    conversation_id: IntIdDep, principal: CurrentPrincipalDep, db: AsyncSessionDep, service: ConversationServiceDep
) -> list[MessageRead]:
    return [
        MessageRead.model_validate(message, from_attributes=True)
        for message in await service.messages(conversation_id, principal.user_id, db)
    ]


@router.post("/{conversation_id}/messages", response_model=MessageRead, status_code=201)
async def add_message(
    conversation_id: IntIdDep,
    values: MessageCreate,
    principal: CurrentPrincipalDep,
    db: AsyncSessionDep,
    service: ConversationServiceDep,
) -> MessageRead:
    return MessageRead.model_validate(
        await service.add_message(conversation_id, values, principal.user_id, db), from_attributes=True
    )
