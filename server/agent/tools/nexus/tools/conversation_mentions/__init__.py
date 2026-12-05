"""Tools of the ``conversation_mentions`` experimental feature.

``find_conversations`` lists the user's conversations with a mention link for
each, and ``read_conversation`` reads one of them. A mention is a markdown link
``[Title](conversation:<id hex>)`` that UIs show as a way to open that
conversation (see :func:`nexus.sdk.conversation.types.conversation_mention`).
"""

from nexus.tools.conversation_mentions.definition import (
    ConversationMentionsObservation,
    FindConversationsAction,
    FindConversationsTool,
    ReadConversationAction,
    ReadConversationTool,
)


__all__ = [
    "ConversationMentionsObservation",
    "FindConversationsAction",
    "FindConversationsTool",
    "ReadConversationAction",
    "ReadConversationTool",
]
