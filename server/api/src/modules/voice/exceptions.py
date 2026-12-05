"""Errors raised by the internal speech capability."""


class VoiceError(Exception):
    """Base class for expected voice capability errors."""


class VoiceDisabledError(VoiceError):
    """Raised when a capability is disabled by configuration."""


class VoiceInputTooLargeError(VoiceError):
    """Raised when an audio upload exceeds the configured ASR limit."""

    def __init__(self, size: int, maximum: int) -> None:
        self.size = size
        self.maximum = maximum
        super().__init__(f"Voice input is {size} bytes, but the maximum is {maximum} bytes.")


class VoiceTextTooLongError(VoiceError):
    """Raised when TTS input exceeds the configured text limit."""

    def __init__(self, length: int, maximum: int) -> None:
        self.length = length
        self.maximum = maximum
        super().__init__(f"TTS input is {length} characters, but the maximum is {maximum} characters.")


class VoiceUnsupportedVoiceError(VoiceError):
    """Raised when TTS is asked to use a voice outside the configured allow-list."""

    def __init__(self, voice: str, supported: tuple[str, ...]) -> None:
        self.voice = voice
        self.supported = supported
        names = ", ".join(supported)
        super().__init__(f"Unsupported voice {voice!r}. Supported voices: {names}.")


class VoiceProviderError(VoiceError):
    """Raised for provider transport, HTTP, and response-shape failures."""

    def __init__(
        self,
        message: str = "Voice provider request failed.",
        *,
        status_code: int | None = None,
        retry_after: str | None = None,
    ) -> None:
        self.status_code = status_code
        self.retry_after = retry_after
        super().__init__(message)
