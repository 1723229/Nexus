"""Knowing that the platform's SECRET_KEY changed, and changing it without losing what it seals.

Everything an account or the administrator saved is sealed under keys derived from ``SECRET_KEY``: the
model endpoints and MCP secrets in the database, each account's files on the data volume, and the secrets a
conversation's engine stores. Replace the key and none of it opens, with no error until somebody starts a
conversation. Two things prevent that. The API records a fingerprint of the key on the volume and refuses to
start under a different one, and ``reseal`` moves everything from the old key to the new in one run.
"""

import base64
import hashlib
import hmac
import json
import os
import secrets
import shutil
import tempfile
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, TypeVar

from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..gateway.keys import secret_key
from ..mcp.models import McpAuthorization, McpServer, McpVersion
from ..mcp.sealing import seal_secrets, unseal_secrets
from .models import ModelProvider
from .personal import FERNET_TOKEN_PREFIX, personal_key
from .sealing import seal, unseal

CHECK_FILE = ".secret-key-check"
CHECK_LABEL = b"secret-key-check"
BACKUP_PREFIX = ".rotation-backup-"
STATE_DIRS = ("conversations", "persistence", "home")
"""The parts of a conversation directory the engine writes its sealed secrets into; its workspace is the user's."""
McpRecord = TypeVar("McpRecord", McpServer, McpVersion, McpAuthorization)
_CHANGED = (
    "SECRET_KEY is not the key this data volume was written under. Everything sealed with the old key "
    "(model keys, MCP secrets, accounts' saved secrets) cannot be opened with this one. Start with the "
    "old SECRET_KEY, or move the data to the new key with scripts/rotate_secret_key.py."
)


class SecretKeyChangedError(RuntimeError):
    """The data volume was written under a different SECRET_KEY than the one the API was started with."""


class RotationBlockedError(RuntimeError):
    """Something could not be opened or read with the old key, and the run was not told to leave it behind."""


def fingerprint(master: str) -> str:
    """A value that tells two keys apart and reveals nothing of either."""
    return hmac.new(master.encode(), CHECK_LABEL, hashlib.sha256).hexdigest()


def verify_secret_key(data_dir: str, master: str) -> str:
    """Record this key's fingerprint on the volume, or check it against the one recorded.

    Answers ``"skipped"`` when there is no volume to record on, ``"recorded"`` the first time and ``"ok"`` after.
    Two processes starting together agree: the record is made whole before it appears.

    Raises:
        SecretKeyChangedError: The volume was last used with a different key.
    """
    root = Path(data_dir)
    if not root.is_dir():
        return "skipped"

    path = root / CHECK_FILE
    wanted = fingerprint(master)
    try:
        recorded = path.read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        recorded = None
    if recorded is not None:
        if recorded != wanted:
            raise SecretKeyChangedError(_CHANGED)
        return "ok"

    staged = root / f"{CHECK_FILE}.{secrets.token_hex(8)}.tmp"
    staged.write_text(wanted, encoding="utf-8")
    staged.chmod(0o600)
    try:
        os.link(staged, path)
    except FileExistsError:
        if path.read_text(encoding="utf-8").strip() != wanted:
            raise SecretKeyChangedError(_CHANGED) from None
        return "ok"
    finally:
        staged.unlink(missing_ok=True)

    return "recorded"


def file_cipher(key: str) -> Fernet:
    """The cipher the engine's stores use for a string key."""
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(key.encode()).digest()))


@dataclass
class Report:
    """What a run did, in counts: never a name, never a value."""

    providers: int = 0
    mcp_servers: int = 0
    files: int = 0
    secrets: int = 0
    unreadable: list[str] = field(default_factory=list)


def _reseal_value(value: Any, old: Fernet, new: Fernet, report: Report, where: str) -> Any:
    if isinstance(value, str) and value.startswith(FERNET_TOKEN_PREFIX):
        try:
            opened = old.decrypt(value.encode())
        except InvalidToken:
            report.unreadable.append(where)
            return value
        report.secrets += 1
        return new.encrypt(opened).decode()
    if isinstance(value, dict):
        return {key: _reseal_value(item, old, new, report, where) for key, item in value.items()}
    if isinstance(value, list):
        return [_reseal_value(item, old, new, report, where) for item in value]
    return value


def _json_files(root: Path) -> Iterator[Path]:
    if root.is_dir():
        yield from (path for path in sorted(root.rglob("*.json")) if path.is_file() and not path.is_symlink())


def _plan_tree(root: Path, old_key: str, new_key: str, report: Report, where: str) -> dict[Path, str]:
    """The new text of every JSON file under ``root`` that holds something sealed under ``old_key``."""
    old, new = file_cipher(old_key), file_cipher(new_key)
    changes: dict[Path, str] = {}
    for path in _json_files(root):
        try:
            text = _read(path)
        except PermissionError:
            report.unreadable.append(f"{where}: no permission to read {path.name}")
            continue
        if text is None or FERNET_TOKEN_PREFIX not in text:
            continue
        try:
            loaded = json.loads(text)
        except ValueError:
            continue
        before = report.secrets
        resealed = _reseal_value(loaded, old, new, report, where)
        if report.secrets != before:
            changes[path] = json.dumps(resealed, indent=2, ensure_ascii=False)

    return changes


def _write_atomically(path: Path, text: str) -> None:
    """Replace the file whole, keeping its owner and mode: a sandbox's files belong to the sandbox's user."""
    before = path.stat()
    handle, staged = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as sink:
            sink.write(text)
        os.chmod(staged, before.st_mode & 0o777)
        if (before.st_uid, before.st_gid) != (os.getuid(), os.getgid()):
            os.chown(staged, before.st_uid, before.st_gid)
        os.replace(staged, path)
    except BaseException:
        Path(staged).unlink(missing_ok=True)
        raise


def _read(path: Path) -> str | None:
    """The file's text, or ``None`` for one that is not text; a file this user may not read is an error."""
    try:
        return path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return None


def _account_dirs(root: Path) -> Iterator[tuple[str, Path]]:
    users = root / "users"
    if users.is_dir():
        yield from ((entry.name, entry) for entry in sorted(users.iterdir()) if entry.is_dir() and entry.name.isdigit())


def _conversation_dirs(root: Path) -> Iterator[tuple[str, Path]]:
    sessions = root / "sessions"
    if sessions.is_dir():
        for entry in sorted(sessions.iterdir()):
            if entry.is_dir():
                yield entry.name, entry


async def reseal(
    db: AsyncSession, data_dir: str, old_master: str, new_master: str, *, leave_unreadable: bool = False
) -> Report:
    """Move everything sealed under ``old_master`` to ``new_master``, or change nothing.

    The database changes are made in one transaction and the files are replaced one at a time with their
    originals kept until the end, so a failure part way puts every file back and rolls the database back.

    Raises:
        RotationBlockedError: Something could not be opened with the old key and ``leave_unreadable`` is false.
    """
    report = Report()
    root = Path(data_dir)

    providers = await db.scalars(select(ModelProvider).where(ModelProvider.revoked.is_(False)))
    for endpoint in providers:
        try:
            plain = unseal(old_master, endpoint.api_key_ciphertext)
        except InvalidToken:
            report.unreadable.append(f"model provider {endpoint.id}")
            continue
        endpoint.api_key_ciphertext = seal(new_master, plain)
        report.providers += 1

    async def reseal_mcp_rows(table: type[McpRecord], *fields: str) -> None:
        rows = await db.scalars(select(table))
        for row in rows:
            for name in fields:
                value = getattr(row, name)
                if value is None:
                    continue
                try:
                    opened = unseal_secrets(old_master, value)
                except InvalidToken:
                    report.unreadable.append(f"{table.__tablename__} {row.id} {name}")
                    continue
                setattr(row, name, seal_secrets(new_master, opened))
                report.mcp_servers += 1

    await reseal_mcp_rows(McpServer, "secrets_ciphertext")
    await reseal_mcp_rows(McpVersion, "secrets_ciphertext")
    await reseal_mcp_rows(McpAuthorization, "active", "staged", "verifier")

    changes: dict[Path, str] = {}
    for name, directory in _account_dirs(root):
        old_key, new_key = personal_key(old_master, int(name)), personal_key(new_master, int(name))
        changes |= _plan_tree(directory, old_key, new_key, report, f"account {name}")
    for name, directory in _conversation_dirs(root):
        old_key, new_key = secret_key(old_master, name), secret_key(new_master, name)
        for part in STATE_DIRS:
            changes |= _plan_tree(directory / "state" / part, old_key, new_key, report, f"conversation {name}")

    if report.unreadable and not leave_unreadable:
        await db.rollback()
        raise RotationBlockedError(
            f"{len(report.unreadable)} sealed values cannot be opened with the old key: " + ", ".join(report.unreadable[:20])
        )

    backup = root / f"{BACKUP_PREFIX}{datetime.now(UTC):%Y%m%dT%H%M%S}"
    written: list[Path] = []
    try:
        for path, text in changes.items():
            target = backup / path.relative_to(root)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, target)
            _write_atomically(path, text)
            written.append(path)
        await db.commit()
    except BaseException:
        for path in written:
            shutil.copy2(backup / path.relative_to(root), path)
        await db.rollback()
        shutil.rmtree(backup, ignore_errors=True)
        raise

    report.files = len(changes)
    shutil.rmtree(backup, ignore_errors=True)
    _record(root, new_master)

    return report


def _record(root: Path, master: str) -> None:
    """Write the key's fingerprint where the API will read it, which is not as the user running this.

    The move runs as root to reach what the sandboxes wrote, so a record it created would be root's alone and the
    API could not start. An existing record keeps its owner and mode; a new one takes the volume's group, which
    is the group the API runs with.
    """
    path = root / CHECK_FILE
    if path.exists():
        _write_atomically(path, fingerprint(master))
        return

    path.write_text(fingerprint(master), encoding="utf-8")
    if os.getuid() == 0:
        path.chmod(0o660)
        os.chown(path, -1, root.stat().st_gid)
    else:
        path.chmod(0o600)
