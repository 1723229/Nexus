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
    SANDBOX_RECONCILE_SECONDS: float = config("SANDBOX_RECONCILE_SECONDS", cast=float, default=15.0)
    COSTLY_RATE_LIMIT_LIMIT: int = config("COSTLY_RATE_LIMIT_LIMIT", cast=int, default=30)
    COSTLY_RATE_LIMIT_PERIOD: int = config("COSTLY_RATE_LIMIT_PERIOD", cast=int, default=60)
