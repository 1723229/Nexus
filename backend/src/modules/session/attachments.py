"""The files a user message attaches, put into the session's workspace for the agent to use.

Rescued from the old run executor (_materialize_message_files).  Who may attach what is still decided by
FileService.get: a file is the user's own, or belongs to a project the user is a member of; a file of another
project than the conversation's is refused.  Changed: the files go through Workspace.write_file (exclusive
creation, so nothing is replaced and two writers never share a name), and everything is fetched and checked
before the first byte is written, so a refusal leaves the workspace as it was.  An error names a file by its id
and never says anything about what it holds.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from ...infrastructure.acp.workspace import Workspace
from ...infrastructure.object_storage import ObjectStorage
from ..common.exceptions import ResourceNotFoundError
from ..conversation.models import Conversation, ConversationMessage
from ..file.service import FileService


class AttachmentError(ValueError):
    """An attachment that cannot be given to the agent; the message is safe to show."""


@dataclass(frozen=True, slots=True)
class Materialized:
    file_id: int
    filename: str
    path: str
    size: int

    def as_event(self) -> dict[str, Any]:
        """The record of it in a session event: the name the user gave, the name in the workspace, the size."""
        return {"file_id": str(self.file_id), "filename": self.filename, "path": self.path, "bytes": self.size}


def _entries(message: ConversationMessage) -> list[Any]:
    entries: list[Any] = []
    for field in (message.files_json, message.attachments_json):
        if not field:
            continue
        try:
            value = json.loads(field)
        except json.JSONDecodeError as error:
            raise AttachmentError("the attachment metadata of the message is invalid") from error
        if isinstance(value, list):
            entries.extend(value)
    return entries


def requested_file_ids(message: ConversationMessage) -> list[int]:
    """The file ids the message names, each once, in the order they are listed."""
    ids: list[int] = []
    for entry in _entries(message):
        if not isinstance(entry, Mapping):
            continue
        raw = entry.get("file_id") or entry.get("fileId") or entry.get("id")
        if raw is None:
            continue
        try:
            file_id = int(str(raw))
        except ValueError as error:
            raise AttachmentError("an attachment has an invalid file id") from error
        if file_id > 0 and file_id not in ids:
            ids.append(file_id)
    return ids


async def materialize(
    db: AsyncSession,
    storage: ObjectStorage,
    workspace: Workspace,
    conversation: Conversation,
    message: ConversationMessage,
) -> list[Materialized]:
    """Write the files the message names into the workspace; AttachmentError, with nothing written, when one cannot be."""
    ids = requested_file_ids(message)
    if not ids:
        return []
    files = FileService(storage)
    fetched: list[tuple[int, str, bytes]] = []
    for file_id in ids:
        try:
            asset = await files.get(file_id, conversation.created_by, db)
        except ResourceNotFoundError as error:
            raise AttachmentError(f"attachment {file_id} was not found") from error
        if asset.project_id not in (None, conversation.project_id):
            raise AttachmentError(f"attachment {file_id} does not belong to the conversation project")
        try:
            content = await storage.get(asset.object_key)
        except Exception as error:
            raise AttachmentError(f"attachment {file_id} could not be read from storage") from error
        fetched.append((asset.id, asset.filename, content))
    written: list[Materialized] = []
    for file_id, filename, content in fetched:
        try:
            name = await workspace.write_file(filename, content)
        except ValueError as error:
            raise AttachmentError(f"attachment {file_id} has a file name that cannot be used") from error
        written.append(Materialized(file_id, filename, name, len(content)))
    return written
