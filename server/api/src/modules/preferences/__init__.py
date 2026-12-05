"""A signed-in account's own settings, profiles, secrets and provider connections, kept in its own directory.

The engine's routers do the work. This package gives each request the engine context of the account that
made it, so nothing is shared between accounts.
"""

import os

# litellm, which the engine imports, loads backend/.env into os.environ unless it runs in production mode.
os.environ.setdefault("LITELLM_MODE", "PRODUCTION")
