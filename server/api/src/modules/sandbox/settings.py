"""Settings for the sandboxes the API starts."""

from pydantic_settings import BaseSettings

from ...infrastructure.config.base import config


class SandboxSettings(BaseSettings):
    """Which image a conversation's container runs, where its directories live, and whose containers these are."""

    SANDBOX_IMAGE: str = config("SANDBOX_IMAGE", default="nexus-sandbox-base:latest")
    SANDBOX_DATA_DIR: str = config("SANDBOX_DATA_DIR", default="/data/nexus")
    SANDBOX_DEPLOYMENT: str = config("SANDBOX_DEPLOYMENT", default="local")
    SANDBOX_NETWORK: str = config("SANDBOX_NETWORK", default="")
    SANDBOX_PLATFORM_API_URL: str = config("SANDBOX_PLATFORM_API_URL", default="")
    SANDBOX_MAX_LIVE: int = config("SANDBOX_MAX_LIVE", cast=int, default=8)
    SANDBOX_MAX_PER_USER: int = config("SANDBOX_MAX_PER_USER", cast=int, default=5)
    SANDBOX_IDLE_MINUTES: int = config("SANDBOX_IDLE_MINUTES", cast=int, default=10)
    SANDBOX_HOST_MAX_MEMORY_MIB: int = config("SANDBOX_HOST_MAX_MEMORY_MIB", cast=int, default=0)
    SANDBOX_HOST_MAX_CPU_MILLICORES: int = config("SANDBOX_HOST_MAX_CPU_MILLICORES", cast=int, default=0)
    SANDBOX_RETAIN_DAYS: int = config("SANDBOX_RETAIN_DAYS", cast=int, default=7)
    COSTLY_RATE_LIMIT_LIMIT: int = config("COSTLY_RATE_LIMIT_LIMIT", cast=int, default=30)
    COSTLY_RATE_LIMIT_PERIOD: int = config("COSTLY_RATE_LIMIT_PERIOD", cast=int, default=60)
