import json

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ...infrastructure.acp.providers import ProviderRegistry, default_registry
from ...infrastructure.secrets import encrypt_secret
from ..common.exceptions import ResourceNotFoundError, ValidationError
from .models import AgentDefinition, AgentVersion, ProviderCredential
from .schemas import AgentCreate, AgentUpdate, AgentVersionCreate, ProviderCredentialCreate, ProviderCredentialUpdate


class AgentService:
    def __init__(self, registry: ProviderRegistry | None = None) -> None:
        self.registry = registry or default_registry()

    async def create(self, values: AgentCreate, user_id: int, db: AsyncSession) -> AgentDefinition:
        try:
            self.registry.get(values.provider)
        except KeyError as error:
            raise ValidationError("Unknown ACP provider") from error
        agent = AgentDefinition(
            created_by=user_id,
            name=values.name,
            description=values.description,
            provider=values.provider,
        )
        db.add(agent)
        await db.flush()
        config = dict(values.config)
        if values.model_extra:
            config.update(values.model_extra)
        version = AgentVersion(
            agent_id=agent.id,
            version=1,
            config_json=json.dumps(config, ensure_ascii=False),
            published=True,
        )
        db.add(version)
        await db.commit()
        await db.refresh(agent)
        return agent

    async def list_agents(self, user_id: int, db: AsyncSession) -> list[AgentDefinition]:
        result = await db.execute(
            select(AgentDefinition).where(AgentDefinition.created_by == user_id).order_by(AgentDefinition.id)
        )
        return list(result.scalars().all())

    async def update(self, agent_id: int, values: AgentUpdate, user_id: int, db: AsyncSession) -> AgentDefinition:
        agent = await self._agent(agent_id, user_id, db)
        if values.provider is not None:
            try:
                self.registry.get(values.provider)
            except KeyError as error:
                raise ValidationError("Unknown ACP provider") from error
            agent.provider = values.provider
        if values.name is not None:
            agent.name = values.name
        if values.description is not None:
            agent.description = values.description

        current = await db.scalar(
            select(AgentVersion)
            .where(AgentVersion.agent_id == agent.id, AgentVersion.published.is_(True))
            .order_by(AgentVersion.version.desc())
        )
        config: dict[str, object] = {}
        if current is not None:
            try:
                loaded = json.loads(current.config_json)
                if isinstance(loaded, dict):
                    config = loaded
            except json.JSONDecodeError:
                config = {}
        if values.config is not None:
            config.update(values.config)
        if values.model_extra:
            config.update(values.model_extra)

        next_version = (current.version if current is not None else 0) + 1
        if current is not None:
            current.published = False
        db.add(
            AgentVersion(
                agent_id=agent.id,
                version=next_version,
                config_json=json.dumps(config, ensure_ascii=False),
                published=True,
            )
        )
        await db.commit()
        await db.refresh(agent)
        return agent

    async def delete(self, agent_id: int, user_id: int, db: AsyncSession) -> None:
        agent = await self._agent(agent_id, user_id, db)
        await db.delete(agent)
        await db.commit()

    async def versions(self, agent_id: int, user_id: int, db: AsyncSession) -> list[AgentVersion]:
        await self._agent(agent_id, user_id, db)
        result = await db.execute(select(AgentVersion).where(AgentVersion.agent_id == agent_id).order_by(AgentVersion.version))
        return list(result.scalars().all())

    async def create_version(self, agent_id: int, values: AgentVersionCreate, user_id: int, db: AsyncSession) -> AgentVersion:
        await self._agent(agent_id, user_id, db)
        current = await db.scalar(select(func.max(AgentVersion.version)).where(AgentVersion.agent_id == agent_id))
        version = AgentVersion(
            agent_id=agent_id,
            version=(current or 0) + 1,
            config_json=json.dumps(values.config, ensure_ascii=False),
            published=False,
        )
        db.add(version)
        await db.commit()
        await db.refresh(version)
        return version

    async def publish_version(self, agent_id: int, version_id: int, user_id: int, db: AsyncSession) -> AgentVersion:
        await self._agent(agent_id, user_id, db)
        version = await db.scalar(select(AgentVersion).where(AgentVersion.id == version_id, AgentVersion.agent_id == agent_id))
        if version is None:
            raise ResourceNotFoundError("Agent version not found")
        await db.execute(
            update(AgentVersion).where(AgentVersion.agent_id == agent_id, AgentVersion.id != version_id).values(published=False)
        )
        version.published = True
        await db.commit()
        await db.refresh(version)
        return version

    async def test(self, agent_id: int, user_id: int, db: AsyncSession) -> dict[str, object]:
        agent = await self._agent(agent_id, user_id, db)
        try:
            spec = self.registry.get(agent.provider)
        except KeyError as error:
            raise ValidationError("ACP provider is unavailable") from error
        return {"provider": spec.key, "name": spec.display_name}

    async def add_credential(self, values: ProviderCredentialCreate, user_id: int, db: AsyncSession) -> ProviderCredential:
        try:
            self.registry.get(values.provider)
        except KeyError as error:
            raise ValidationError("Unknown ACP provider") from error
        credential = ProviderCredential(
            user_id=user_id,
            provider=values.provider,
            label=values.label,
            secret_ciphertext=encrypt_secret(values.token),
            env_var=values.env_var or f"{values.provider.upper().replace('-', '_')}_API_KEY",
        )
        db.add(credential)
        try:
            await db.commit()
        except IntegrityError as error:
            await db.rollback()
            raise ValidationError("A credential with this label already exists") from error
        await db.refresh(credential)
        return credential

    async def credentials(self, user_id: int, db: AsyncSession) -> list[ProviderCredential]:
        result = await db.execute(
            select(ProviderCredential).where(ProviderCredential.user_id == user_id).order_by(ProviderCredential.id)
        )
        return list(result.scalars().all())

    async def upsert_credential(self, values: ProviderCredentialUpdate, user_id: int, db: AsyncSession) -> ProviderCredential:
        try:
            self.registry.get(values.provider)
        except KeyError as error:
            raise ValidationError("Unknown ACP provider") from error
        credential = await db.scalar(
            select(ProviderCredential).where(
                ProviderCredential.user_id == user_id,
                ProviderCredential.provider == values.provider,
                ProviderCredential.label == values.label,
            )
        )
        env_var = values.env_var or f"{values.provider.upper().replace('-', '_')}_API_KEY"
        if credential is None:
            credential = ProviderCredential(
                user_id=user_id,
                provider=values.provider,
                label=values.label,
                secret_ciphertext=encrypt_secret(values.token),
                env_var=env_var,
            )
            db.add(credential)
        else:
            credential.secret_ciphertext = encrypt_secret(values.token)
            credential.env_var = env_var
        await db.commit()
        await db.refresh(credential)
        return credential

    async def _agent(self, agent_id: int, user_id: int, db: AsyncSession) -> AgentDefinition:
        agent = await db.scalar(
            select(AgentDefinition).where(
                AgentDefinition.id == agent_id,
                AgentDefinition.created_by == user_id,
            )
        )
        if agent is None:
            raise ResourceNotFoundError("Agent not found")
        return agent
