"""Security helpers for ACP process boundaries."""

from collections.abc import Iterable
from typing import Any

REDACTED = "[REDACTED]"
_MIN_SECRET_LENGTH = 4  # a shorter value would mangle ordinary text


class SecretMasker:
    """Replaces known secret values in text and in JSON-like values.

    A secret can arrive split across two streamed chunks, so ``stream()`` returns a mask that holds back the
    tail of the text for as long as it could still become the start of a secret.
    """

    def __init__(self, secrets: Iterable[str] = ()) -> None:
        unique = {value for value in secrets if len(value) >= _MIN_SECRET_LENGTH}
        self._secrets = tuple(sorted(unique, key=len, reverse=True))  # longest first, so a prefix never wins

    def mask(self, text: str) -> str:
        for secret in self._secrets:
            if secret in text:
                text = text.replace(secret, REDACTED)
        return text

    def mask_value(self, value: Any) -> Any:
        """Mask every string inside nested dicts, lists and tuples."""
        if isinstance(value, str):
            return self.mask(value)
        if isinstance(value, dict):
            return {key: self.mask_value(item) for key, item in value.items()}
        if isinstance(value, list):
            return [self.mask_value(item) for item in value]
        if isinstance(value, tuple):
            return tuple(self.mask_value(item) for item in value)
        return value

    def stream(self) -> "StreamMask":
        return StreamMask(self)

    def pending_prefix_length(self, text: str) -> int:
        """Length of the longest suffix of ``text`` that is a proper prefix of some secret."""
        longest = 0
        for secret in self._secrets:
            for size in range(min(len(secret) - 1, len(text)), longest, -1):
                if text.endswith(secret[:size]):
                    longest = size
                    break
        return longest


class StreamMask:
    """Masks one stream of text chunks."""

    def __init__(self, masker: SecretMasker) -> None:
        self._masker = masker
        self._held = ""

    def feed(self, chunk: str) -> str:
        """The part of the text that can be released now."""
        text = self._masker.mask(self._held + chunk)
        keep = self._masker.pending_prefix_length(text)
        self._held = text[len(text) - keep :]
        return text[: len(text) - keep]

    def flush(self) -> str:
        """Release what is still held, at the end of the stream."""
        held, self._held = self._held, ""
        return held
