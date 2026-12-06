"""Moving everything sealed under one SECRET_KEY to another, on a real Postgres and real files.

The account files and a conversation's persisted secrets are written by the engine's own store, so what is
moved is what the engine really writes, and the engine's own store reads it back afterwards.
"""

import os
import stat
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from nexus.agent_server.persistence.store import FileSecretsStore
from nexus.sdk.utils.cipher import Cipher
from sqlalchemy.ext.asyncio import AsyncSession

from src.modules.conversation.exceptions import PlatformCredentialsUnreadableError
from src.modules.gateway.keys import secret_key
from src.modules.mcp.models import McpServer
from src.modules.mcp.sealing import seal_secrets, unseal_secrets
from src.modules.model.models import ModelProvider
from src.modules.model.personal import SECRETS_FILE, UnreadableSecretsError, personal_key, read_secrets, user_dir
from src.modules.model.rotation import (
    BACKUP_PREFIX,
    CHECK_FILE,
    RotationBlockedError,
    fingerprint,
    reseal,
    verify_secret_key,
)
from src.modules.model.routing import credential
from src.modules.model.sealing import InvalidToken, seal, unseal

pytestmark = pytest.mark.asyncio

OLD = "the-old-secret-key-of-at-least-32-bytes"
NEW = "the-new-secret-key-of-at-least-32-bytes"
ENDPOINT_KEY = "sk-platform-0123456789abcdef"
PERSONAL_VALUE = "sk-personal-0123456789abcdef"
MCP_VALUE = "Bearer mcp-0123456789abcdef"
SESSION_VALUE = "ghp_session_value_0123456789abcdef"
SESSION = "5d1f0d5e-6a89-4f8b-9b3e-0c3f6f1d2a11"


def _account_file(data_dir: Path, user_id: int, master: str, **values: str) -> Path:
    directory = user_dir(str(data_dir), user_id)
    store = FileSecretsStore(persistence_dir=directory, cipher=Cipher(personal_key(master, user_id)))
    for name, value in values.items():
        store.set_secret(name, value)

    return directory


def _conversation_file(data_dir: Path, master: str, **values: str) -> Path:
    directory = data_dir / "sessions" / SESSION / "state" / "persistence"
    store = FileSecretsStore(persistence_dir=directory, cipher=Cipher(secret_key(master, SESSION)))
    for name, value in values.items():
        store.set_secret(name, value)

    return directory


async def _seed(db: AsyncSession, user_id: int) -> tuple[int, int]:
    endpoint = ModelProvider(
        protocol="anthropic-messages",
        owner_id=None,
        name="platform",
        base_url="https://platform.example/v1",
        api_key_ciphertext=seal(OLD, ENDPOINT_KEY),
    )
    server = McpServer(
        name="remote",
        transport="http",
        config={"url": "https://mcp.example/mcp"},
        secrets_ciphertext=seal_secrets(OLD, {"headers": {"Authorization": MCP_VALUE}}),
        created_by=user_id,
    )
    db.add_all([endpoint, server])
    await db.commit()

    return endpoint.id, server.id


async def test_everything_sealed_under_the_old_key_opens_under_the_new_one(db_session: AsyncSession, test_user: dict, tmp_path):
    user = test_user["id"]
    endpoint_id, server_id = await _seed(db_session, user)
    account = _account_file(tmp_path, user, OLD, ANTHROPIC_API_KEY=PERSONAL_VALUE)
    conversation = _conversation_file(tmp_path, OLD, GITHUB_TOKEN=SESSION_VALUE)

    report = await reseal(db_session, str(tmp_path), OLD, NEW)

    assert (report.providers, report.mcp_servers, report.files, report.unreadable) == (1, 1, 2, [])
    db_session.expire_all()
    endpoint = await db_session.get(ModelProvider, endpoint_id)
    server = await db_session.get(McpServer, server_id)
    assert endpoint is not None and server is not None
    assert unseal(NEW, endpoint.api_key_ciphertext) == ENDPOINT_KEY
    assert unseal_secrets(NEW, server.secrets_ciphertext or "") == {"headers": {"Authorization": MCP_VALUE}}
    assert read_secrets(account, personal_key(NEW, user)) == {"ANTHROPIC_API_KEY": PERSONAL_VALUE}
    reopened = FileSecretsStore(persistence_dir=conversation, cipher=Cipher(secret_key(NEW, SESSION)))
    assert reopened.get_secret("GITHUB_TOKEN") == SESSION_VALUE


async def test_nothing_opens_under_the_old_key_afterwards(db_session: AsyncSession, test_user: dict, tmp_path):
    user = test_user["id"]
    endpoint_id, server_id = await _seed(db_session, user)
    account = _account_file(tmp_path, user, OLD, ANTHROPIC_API_KEY=PERSONAL_VALUE)

    await reseal(db_session, str(tmp_path), OLD, NEW)

    db_session.expire_all()
    endpoint = await db_session.get(ModelProvider, endpoint_id)
    server = await db_session.get(McpServer, server_id)
    assert endpoint is not None and server is not None
    with pytest.raises(InvalidToken):
        unseal(OLD, endpoint.api_key_ciphertext)
    with pytest.raises(InvalidToken):
        unseal_secrets(OLD, server.secrets_ciphertext or "")
    with pytest.raises(UnreadableSecretsError):
        read_secrets(account, personal_key(OLD, user))
    assert ENDPOINT_KEY not in endpoint.api_key_ciphertext
    assert PERSONAL_VALUE not in (account / SECRETS_FILE).read_text()


async def test_the_default_credential_is_readable_with_the_new_key_only(db_session: AsyncSession, test_user: dict, tmp_path):
    provider_id, _ = await _seed(db_session, test_user["id"])
    provider = await db_session.get(ModelProvider, provider_id)
    assert provider is not None
    with pytest.raises(PlatformCredentialsUnreadableError):
        credential(provider, "test-model", NEW)
    await reseal(db_session, str(tmp_path), OLD, NEW)
    assert credential(provider, "test-model", NEW).api_key == ENDPOINT_KEY
    with pytest.raises(PlatformCredentialsUnreadableError):
        credential(provider, "test-model", OLD)


async def test_the_volume_then_accepts_the_new_key_and_refuses_the_old(db_session: AsyncSession, tmp_path):
    verify_secret_key(str(tmp_path), OLD)

    await reseal(db_session, str(tmp_path), OLD, NEW)

    assert (tmp_path / CHECK_FILE).read_text() == fingerprint(NEW)
    assert verify_secret_key(str(tmp_path), NEW) == "ok"


async def test_a_value_the_old_key_cannot_open_stops_the_run_and_changes_nothing(
    db_session: AsyncSession, test_user: dict, tmp_path
):
    user = test_user["id"]
    endpoint_id, _ = await _seed(db_session, user)
    account = _account_file(tmp_path, user, OLD, ANTHROPIC_API_KEY=PERSONAL_VALUE)
    stranger = _account_file(tmp_path, user + 1, "some-other-key-that-nobody-has-0123456789", ANTHROPIC_API_KEY="sk-lost")
    before = {path: path.read_text() for path in (account / SECRETS_FILE, stranger / SECRETS_FILE)}
    sealed_before = (await db_session.get(ModelProvider, endpoint_id)).api_key_ciphertext  # type: ignore[union-attr]

    with pytest.raises(RotationBlockedError) as blocked:
        await reseal(db_session, str(tmp_path), OLD, NEW)

    assert "account" in str(blocked.value) and "sk-lost" not in str(blocked.value)
    assert {path: path.read_text() for path in before} == before
    db_session.expire_all()
    assert (await db_session.get(ModelProvider, endpoint_id)).api_key_ciphertext == sealed_before  # type: ignore[union-attr]
    assert not list(tmp_path.glob(f"{BACKUP_PREFIX}*"))
    assert not (tmp_path / CHECK_FILE).exists()


async def test_the_run_can_be_told_to_carry_on_past_what_is_lost(db_session: AsyncSession, test_user: dict, tmp_path):
    user = test_user["id"]
    await _seed(db_session, user)
    account = _account_file(tmp_path, user, OLD, ANTHROPIC_API_KEY=PERSONAL_VALUE)
    stranger = _account_file(tmp_path, user + 1, "some-other-key-that-nobody-has-0123456789", ANTHROPIC_API_KEY="sk-lost")
    lost = (stranger / SECRETS_FILE).read_text()

    report = await reseal(db_session, str(tmp_path), OLD, NEW, leave_unreadable=True)

    assert len(report.unreadable) == 1
    assert read_secrets(account, personal_key(NEW, user)) == {"ANTHROPIC_API_KEY": PERSONAL_VALUE}
    assert (stranger / SECRETS_FILE).read_text() == lost


async def test_a_failure_part_way_puts_every_file_and_the_database_back(db_session: AsyncSession, test_user: dict, tmp_path):
    user = test_user["id"]
    endpoint_id, _ = await _seed(db_session, user)
    first = _account_file(tmp_path, user, OLD, ANTHROPIC_API_KEY=PERSONAL_VALUE)
    second = _account_file(tmp_path, user + 1, OLD, ANTHROPIC_API_KEY="sk-second")
    first_dir, second_dir = sorted((first, second), key=lambda directory: directory.name)
    before = {path: path.read_text() for path in (first_dir / SECRETS_FILE, second_dir / SECRETS_FILE)}
    sealed_before = (await db_session.get(ModelProvider, endpoint_id)).api_key_ciphertext  # type: ignore[union-attr]
    # A real filesystem failure on the second file: where its original would be kept is a file, not a directory.
    # The run names its backup by the second, so every second it could be started in is prepared.
    now = datetime.now(UTC)
    for ahead in range(-1, 6):
        blocked = tmp_path / f"{BACKUP_PREFIX}{now + timedelta(seconds=ahead):%Y%m%dT%H%M%S}" / "users"
        blocked.mkdir(parents=True)
        (blocked / second_dir.name).write_text("in the way")

    with pytest.raises(OSError):  # noqa: PT011
        await reseal(db_session, str(tmp_path), OLD, NEW)

    assert {path: path.read_text() for path in before} == before
    db_session.expire_all()
    assert (await db_session.get(ModelProvider, endpoint_id)).api_key_ciphertext == sealed_before  # type: ignore[union-attr]
    assert not (tmp_path / CHECK_FILE).exists()


async def test_a_conversations_workspace_is_never_touched(db_session: AsyncSession, test_user: dict, tmp_path):
    await _seed(db_session, test_user["id"])
    workspace = tmp_path / "sessions" / SESSION / "workspace"
    workspace.mkdir(parents=True)
    note = workspace / "notes.json"
    note.write_text('{"token": "gAAAAAnot-really-a-token-the-user-just-wrote-this"}')

    await reseal(db_session, str(tmp_path), OLD, NEW)

    assert note.read_text() == '{"token": "gAAAAAnot-really-a-token-the-user-just-wrote-this"}'


async def test_a_run_repeated_with_the_old_key_is_refused_rather_than_silently_repeated(
    db_session: AsyncSession, test_user: dict, tmp_path
):
    user = test_user["id"]
    await _seed(db_session, user)
    _account_file(tmp_path, user, OLD, ANTHROPIC_API_KEY=PERSONAL_VALUE)
    await reseal(db_session, str(tmp_path), OLD, NEW)

    with pytest.raises(RotationBlockedError):
        await reseal(db_session, str(tmp_path), OLD, NEW)


async def test_a_file_keeps_its_mode_and_its_owner(db_session: AsyncSession, test_user: dict, tmp_path):
    """A sandbox's files are private to its user, so the new file must not become more or less private."""
    user = test_user["id"]
    await _seed(db_session, user)
    account = _account_file(tmp_path, user, OLD, ANTHROPIC_API_KEY=PERSONAL_VALUE)
    path = account / SECRETS_FILE
    path.chmod(0o640)
    before = path.stat()

    await reseal(db_session, str(tmp_path), OLD, NEW)

    after = path.stat()
    assert stat.S_IMODE(after.st_mode) == 0o640
    assert (after.st_uid, after.st_gid) == (before.st_uid, before.st_gid)
    assert os.access(path, os.R_OK)
    assert not [entry.name for entry in account.iterdir() if entry.name.startswith(f".{SECRETS_FILE}.")]


async def test_an_existing_record_keeps_its_mode_through_the_move(db_session: AsyncSession, tmp_path):
    """The API user made the record; a move run as another user must leave it readable to the API."""
    verify_secret_key(str(tmp_path), OLD)
    record = tmp_path / CHECK_FILE
    record.chmod(0o640)
    before = record.stat()

    await reseal(db_session, str(tmp_path), OLD, NEW)

    after = record.stat()
    assert stat.S_IMODE(after.st_mode) == 0o640
    assert (after.st_uid, after.st_gid) == (before.st_uid, before.st_gid)
    assert record.read_text() == fingerprint(NEW)
    assert not [entry.name for entry in tmp_path.iterdir() if entry.name.startswith(f".{CHECK_FILE}.")]


async def test_a_move_on_a_volume_with_no_record_leaves_one_the_api_can_read(db_session: AsyncSession, tmp_path):
    await reseal(db_session, str(tmp_path), OLD, NEW)

    assert os.access(tmp_path / CHECK_FILE, os.R_OK)
    assert verify_secret_key(str(tmp_path), NEW) == "ok"
