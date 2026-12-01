import json
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ...infrastructure.acp.providers import ProviderRegistry, default_registry
from ..agent.models import AgentDefinition
from ..common.exceptions import ResourceExistsError, ResourceNotFoundError, ValidationError
from ..project.models import Project, ProjectMember
from ..project.service import ProjectService
from .models import Conversation, ConversationMessage
from .schemas import ConversationCreate, MessageCreate


class ConversationService:
    def __init__(
        self,
        projects: ProjectService | None = None,
        registry: ProviderRegistry | None = None,
    ) -> None:
        self.projects = projects or ProjectService()
        self.registry = registry or default_registry()

    async def create(self, values: ConversationCreate, user_id: int, db: AsyncSession) -> Conversation:
        await self.projects.get_for_user(values.project_id, user_id, db)
        provider = values.provider
        agent_id: int | None
        if isinstance(values.agent_id, str):
            raw_agent_id = values.agent_id.removeprefix("agent_")
            if not raw_agent_id.isdigit() or int(raw_agent_id) < 1:
                raise ValidationError("agent_id must be a positive integer or agent_<id>")
            agent_id = int(raw_agent_id)
        else:
            agent_id = values.agent_id
        if agent_id is not None:
            agent = await db.scalar(
                select(AgentDefinition).where(
                    AgentDefinition.id == agent_id,
                    AgentDefinition.created_by == user_id,
                )
            )
            if agent is None:
                raise ResourceNotFoundError("Agent not found")
            provider = agent.provider
        try:
            self.registry.get(provider)
        except KeyError as error:
            raise ValidationError("ACP provider not found") from error
        conversation = Conversation(
            project_id=values.project_id,
            created_by=user_id,
            title=values.title,
            agent_id=agent_id,
            provider=provider,
        )
        db.add(conversation)
        await db.commit()
        await db.refresh(conversation)
        return conversation

    async def list_for_user(self, user_id: int, db: AsyncSession) -> list[Conversation]:
        result = await db.execute(
            select(Conversation)
            .join(Project, Project.id == Conversation.project_id)
            .join(ProjectMember, ProjectMember.project_id == Conversation.project_id)
            .where(ProjectMember.user_id == user_id)
            .order_by(Conversation.id)
        )
        return list(result.scalars().all())

    async def get_for_user(self, conversation_id: int, user_id: int, db: AsyncSession) -> Conversation:
        conversation = await db.get(Conversation, conversation_id)
        if conversation is None:
            raise ResourceNotFoundError("Conversation not found")
        await self.projects.get_for_user(conversation.project_id, user_id, db)
        return conversation

    async def add_message(
        self, conversation_id: int, values: MessageCreate, user_id: int, db: AsyncSession, *, commit: bool = True
    ) -> ConversationMessage:
        """Store a user message.  With ``commit=False`` it is only flushed, in a savepoint, and the caller commits."""
        await self.get_for_user(conversation_id, user_id, db)
        for attempt in range(3):
            sequence = (
                await db.scalar(
                    select(func.max(ConversationMessage.sequence)).where(ConversationMessage.conversation_id == conversation_id)
                )
                or 0
            ) + 1
            identity: dict[str, Any] = {"message_id": values.message_id} if values.message_id else {}
            message = ConversationMessage(
                conversation_id=conversation_id,
                sequence=sequence,
                role="user",
                content=values.content,
                created_by=user_id,
                idempotency_key=values.idempotency_key,
                parent_message_id=values.parent_message_id,
                sender="user",
                is_created_by_user=True,
                **identity,
                endpoint=values.endpoint,
                model=values.model,
                content_json=json.dumps([{"type": "text", "text": values.content}], ensure_ascii=False),
                reasoning_override_json=(
                    json.dumps(values.reasoning_override, ensure_ascii=False) if values.reasoning_override is not None else None
                ),
                artifacts_mode=values.artifacts_mode,
                attachments_json=json.dumps(values.attachments, ensure_ascii=False),
                files_json=json.dumps(values.files, ensure_ascii=False),
            )
            if not commit:
                try:
                    async with db.begin_nested():
                        db.add(message)
                        await db.flush()
                except IntegrityError as error:
                    if attempt == 2:
                        raise ResourceExistsError("Message sequence collision") from error
                    continue
                return message
            db.add(message)
            try:
                await db.commit()
            except IntegrityError as error:
                await db.rollback()
                if attempt == 2:
                    raise ResourceExistsError("Message sequence collision") from error
                continue
            await db.refresh(message)
            return message

        raise ResourceExistsError("Message sequence collision")

    async def add_assistant_message(
        self,
        conversation_id: int,
        content: str,
        user_id: int,
        db: AsyncSession,
        *,
        parent_message_id: str | None = None,
        endpoint: str | None = None,
        model: str | None = None,
        artifacts_mode: str | None = None,
        error: str | None = None,
    ) -> ConversationMessage:
        """Persist an assistant turn using the same message tree as user turns."""
        await self.get_for_user(conversation_id, user_id, db)
        sequence = (
            await db.scalar(
                select(func.max(ConversationMessage.sequence)).where(ConversationMessage.conversation_id == conversation_id)
            )
            or 0
        ) + 1
        message = ConversationMessage(
            conversation_id=conversation_id,
            sequence=sequence,
            role="assistant",
            content=content,
            created_by=user_id,
            parent_message_id=parent_message_id,
            sender="assistant",
            is_created_by_user=False,
            endpoint=endpoint,
            model=model,
            artifacts_mode=artifacts_mode,
            content_json=json.dumps([{"type": "text", "text": content}], ensure_ascii=False),
            attachments_json="[]",
            files_json="[]",
            error=error,
        )
        db.add(message)
        await db.commit()
        await db.refresh(message)
        return message

    async def get_message(self, message_id: str, user_id: int, db: AsyncSession) -> ConversationMessage:
        message = await db.scalar(select(ConversationMessage).where(ConversationMessage.message_id == message_id))
        if message is None:
            raise ResourceNotFoundError("Message not found")
        await self.get_for_user(message.conversation_id, user_id, db)
        return message

    async def update_message(self, message_id: str, content: str, user_id: int, db: AsyncSession) -> ConversationMessage:
        message = await self.get_message(message_id, user_id, db)
        if not message.is_created_by_user:
            raise ValidationError("Only user messages can be edited")
        message.content = content
        message.content_json = json.dumps([{"type": "text", "text": content}], ensure_ascii=False)
        await db.commit()
        await db.refresh(message)
        return message

    async def rename(self, conversation_id: int, title: str, user_id: int, db: AsyncSession) -> Conversation:
        conversation = await self.get_for_user(conversation_id, user_id, db)
        conversation.title = title
        await db.commit()
        await db.refresh(conversation)
        return conversation

    async def delete(self, conversation_id: int, user_id: int, db: AsyncSession) -> None:
        conversation = await self.get_for_user(conversation_id, user_id, db)
        await db.delete(conversation)
        await db.commit()

    async def messages(self, conversation_id: int, user_id: int, db: AsyncSession) -> list[ConversationMessage]:
        await self.get_for_user(conversation_id, user_id, db)
        result = await db.execute(
            select(ConversationMessage)
            .where(ConversationMessage.conversation_id == conversation_id)
            .order_by(ConversationMessage.sequence)
        )
        return list(result.scalars().all())
