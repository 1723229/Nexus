from typing import Annotated

from fastapi import Depends

from .service import ConversationService


def get_conversation_service() -> ConversationService:
    return ConversationService()


ConversationServiceDep = Annotated[ConversationService, Depends(get_conversation_service)]
