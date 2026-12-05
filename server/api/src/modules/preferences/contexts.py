"""The engine context of one account: its own cipher, its own directory, and nothing of anybody else's.

The engine's routers reach their stores through a ``ServerContext``. Each account gets one whose cipher is
the account's own key (the one ``model.personal`` reads the secrets file with) and whose stores sit under
the account's directory on the data volume. Contexts are cheap to build and hold no file open, so the
cache only bounds memory: the least recently used one is dropped when the limit is reached.
"""

from collections import OrderedDict

from nexus.agent_server.config import Config
from nexus.agent_server.conversation_registry import create_conversation_registry
from nexus.agent_server.persistence import ServerStores
from nexus.agent_server.server_context import ServerContext

from ..model.personal import personal_key, user_dir

MAX_CONTEXTS = 256
"""How many accounts' contexts one worker keeps at once."""


def build_context(master_key: str, data_dir: str, user_id: int) -> ServerContext:
    """A context for one account. The key is passed explicitly, or the engine would read the environment."""
    directory = user_dir(data_dir, user_id)
    config = Config(
        session_api_keys=[],
        secret_key=personal_key(master_key, user_id),
        conversations_path=directory / "conversations",
        workspace_path=directory / "workspace",
    )
    stores = ServerStores(cipher=config.cipher, profile_dir=directory, workspace_dir=directory / "workspaces")

    return ServerContext(config=config, stores=stores, conversation_registry=create_conversation_registry(config, stores))


class ContextCache:
    """The contexts of the accounts this worker has served lately."""

    def __init__(self, master_key: str, data_dir: str, limit: int = MAX_CONTEXTS) -> None:
        self._master_key = master_key
        self._data_dir = data_dir
        self._limit = limit
        self._contexts: OrderedDict[int, ServerContext] = OrderedDict()

    def get(self, user_id: int) -> ServerContext:
        found = self._contexts.get(user_id)
        if found is not None:
            self._contexts.move_to_end(user_id)
            return found

        built = build_context(self._master_key, self._data_dir, user_id)
        self._contexts[user_id] = built
        while len(self._contexts) > self._limit:
            self._contexts.popitem(last=False)

        return built

    def __len__(self) -> int:
        return len(self._contexts)
