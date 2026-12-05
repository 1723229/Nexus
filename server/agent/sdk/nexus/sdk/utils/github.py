"""Utility functions for GitHub integrations."""

import re


# Zero-width joiner character (U+200D)
# We use ZWJ instead of ZWSP (U+200B) because:
# - ZWJ is semantically more appropriate (joins characters without adding space)
# - ZWJ has better support in modern renderers
# - ZWJ is invisible and doesn't affect text rendering or selection
ZWJ = "\u200d"


def sanitize_nexus_mentions(text: str) -> str:
    """Sanitize @Nexus mentions in text to prevent self-mention loops.

    This function inserts a zero-width joiner (ZWJ) after the @ symbol in
    @Nexus mentions, making them non-clickable in GitHub comments while
    preserving readability. The original case of the mention is preserved.

    Args:
        text: The text to sanitize

    Returns:
        Text with sanitized @Nexus mentions (e.g., "@Nexus" -> "@‍Nexus")

    Examples:
        >>> sanitize_nexus_mentions("Thanks @Nexus for the help!")
        'Thanks @\\u200dNexus for the help!'
        >>> sanitize_nexus_mentions("Check @nexus and @Nexus")
        'Check @\\u200dnexus and @\\u200dNexus'
        >>> sanitize_nexus_mentions("No mention here")
        'No mention here'
    """
    # Pattern to match @Nexus mentions at word boundaries
    # Uses re.IGNORECASE so we don't need [Oo]pen[Hh]ands
    # Capture group preserves the original case
    pattern = r"@(Nexus)\b"

    # Replace @ with @ + ZWJ while preserving the original case
    # The \1 backreference preserves the matched case
    sanitized = re.sub(pattern, f"@{ZWJ}\\1", text, flags=re.IGNORECASE)

    return sanitized
