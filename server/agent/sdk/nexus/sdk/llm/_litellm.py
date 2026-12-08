"""The one place the SDK imports litellm.

Importing litellm takes about two seconds and 110 MiB, and an ACP conversation never calls it: the
adapters make the model calls. So nothing imports it when the SDK loads. The first code that needs it
calls :func:`litellm`, which imports it once with the settings the SDK runs it with. Annotations that
name litellm types are imported under ``TYPE_CHECKING`` instead and cost nothing.
"""

import warnings
from functools import cache
from importlib import import_module
from types import ModuleType
from typing import Any

from nexus.sdk.logger.logger import LITELLM_DEBUG


@cache
def litellm() -> Any:
    """The imported and configured ``litellm`` package."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        import litellm as module

    module.modify_params = True
    module.suppress_debug_info = not LITELLM_DEBUG
    module.set_verbose = LITELLM_DEBUG

    return module


def submodule(name: str) -> ModuleType:
    """A module of the package, such as ``exceptions`` or ``types.utils``, imported after the package is set up."""
    litellm()

    return import_module(f"litellm.{name}")
