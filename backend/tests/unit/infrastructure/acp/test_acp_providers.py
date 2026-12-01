"""Provider records: pinned default commands, the allow-list, and what is refused."""

import re

import pytest

from src.infrastructure.acp.providers import (
    DSH_PATCH,
    ProviderRegistry,
    ProviderSpec,
    build_providers,
    default_registry,
)
from src.infrastructure.config.settings import get_settings

PINNED = re.compile(r"@?[\w./-]+@\d+\.\d+\.\d+(-[\w.]+)?")
NPX = ("npx", "-y", "--prefer-offline")


def by_key(specs):
    return {spec.key: spec for spec in specs}


@pytest.mark.parametrize("key", ["codex", "claude-code", "dsh"])
def test_each_default_command_runs_one_exact_package_version(key):
    command = by_key(build_providers("", {}, platform_model=False))[key].command

    assert command[:3] == NPX
    assert len([token for token in command if PINNED.fullmatch(token)]) == 1


def test_dsh_uses_its_acp_profile_and_the_platform_patch_only_with_a_platform_model():
    with_model = by_key(build_providers("", {}, platform_model=True))["dsh"].command
    without = by_key(build_providers("", {}, platform_model=False))["dsh"].command

    assert with_model[with_model.index("--profile") + 1] == "acp"
    assert with_model[-2:] == ("--patch", str(DSH_PATCH))
    assert DSH_PATCH.is_file()
    assert "--patch" not in without


def test_a_configured_command_replaces_the_default_and_is_split_like_a_shell_line():
    specs = by_key(build_providers("codex", {"codex": 'my-codex --flag "two words"'}, platform_model=False))

    assert specs["codex"].command == ("my-codex", "--flag", "two words")
    assert specs["claude-code"].command[:3] == NPX


def test_a_blank_configured_command_means_the_default():
    spec = by_key(build_providers("", {"dsh": "   "}, platform_model=False))["dsh"]

    assert spec.command[:3] == NPX


def test_only_the_platform_provider_is_enabled_by_default():
    specs = build_providers("", {}, platform_model=False)

    assert [(spec.key, spec.enabled) for spec in specs] == [("codex", False), ("claude-code", False), ("dsh", True)]


def test_the_allow_list_is_comma_separated_and_trimmed():
    specs = build_providers(" codex , dsh,", {}, platform_model=False)

    assert {spec.key for spec in specs if spec.enabled} == {"codex", "dsh"}


def test_a_name_in_the_allow_list_that_is_no_provider_fails_at_once_and_is_named():
    with pytest.raises(ValueError, match="codx") as error:
        build_providers("dsh,codx", {}, platform_model=False)

    assert "claude-code" in str(error.value)


def test_the_registry_returns_an_enabled_provider_and_lists_only_enabled_ones():
    registry = ProviderRegistry(build_providers("codex,dsh", {}, platform_model=False))

    assert registry.get("codex").display_name == "Codex"
    assert [spec.key for spec in registry.enabled()] == ["codex", "dsh"]


def test_a_disabled_provider_is_refused_with_that_reason():
    registry = ProviderRegistry(build_providers("dsh", {}, platform_model=False))

    with pytest.raises(KeyError, match="disabled"):
        registry.get("codex")


def test_an_unknown_provider_is_refused():
    with pytest.raises(KeyError, match="unknown"):
        ProviderRegistry([]).get("unknown")


def test_a_duplicate_provider_and_one_without_a_command_are_rejected():
    spec = ProviderSpec("x", "X", ("x",))

    with pytest.raises(ValueError, match="Duplicate"):
        ProviderRegistry([spec, spec])
    with pytest.raises(ValueError, match="no command"):
        ProviderRegistry([ProviderSpec("y", "Y", ())])


def test_the_default_registry_follows_the_real_settings_and_its_default_provider_is_usable():
    settings = get_settings()
    wanted = {item.strip() for item in settings.ACP_ENABLED_PROVIDERS.split(",") if item.strip()} or {"dsh"}

    registry = default_registry()

    assert {spec.key for spec in registry.enabled()} == wanted
    assert registry.get(settings.ACP_DEFAULT_PROVIDER).enabled
