"""The project's settings: each selected feature's mixin on top of the core.

Written by the generator in `tools/removal_drill.py`, which a test compares this file against. Core
comes last, so a feature can override a core default rather than the other way round.
"""

from ..infrastructure.auth.settings import AccountsSettings
from ..infrastructure.cache.settings import CacheSettings
from ..infrastructure.config.base import CoreSettings
from ..infrastructure.ratelimit.settings import RateLimitSettings
from ..infrastructure.taskiq.settings import TaskiqSettings
from ..interfaces.admin.settings import SQLAdminSettings
from ..modules.api_keys.settings import APIKeySettings
from ..modules.sandbox.settings import SandboxSettings
from ..modules.tier.settings import TierSettings
from ..modules.voice.settings import VoiceSettings


class Settings(
    AccountsSettings,
    RateLimitSettings,
    TierSettings,
    APIKeySettings,
    SandboxSettings,
    VoiceSettings,
    SQLAdminSettings,
    CacheSettings,
    TaskiqSettings,
    CoreSettings,
):
    """The settings of every selected feature, on top of the core."""


settings = Settings()
