"""The home of a conversation is given the setting that keeps codex from fetching its plugins."""

import stat

from src.modules.conversation.launch import CODEX_SETTINGS, keep_codex_plugins_off, prepare, session_dirs

SESSION = "5d1f0d5e-6a89-4f8b-9b3e-0c3f6f1d2a11"


def test_preparing_a_conversation_writes_the_setting_where_codex_reads_it(tmp_path):
    dirs = session_dirs(str(tmp_path), SESSION)

    prepare(dirs)

    path = dirs.home / ".codex" / "config.toml"
    assert path.read_text() == CODEX_SETTINGS
    assert "plugins = false" in CODEX_SETTINGS


def test_the_container_user_can_write_there_as_it_does_everywhere_in_the_state(tmp_path):
    dirs = session_dirs(str(tmp_path), SESSION)

    prepare(dirs)

    assert stat.S_IMODE((dirs.home / ".codex").stat().st_mode) == 0o777
    assert stat.S_IMODE((dirs.home / ".codex" / "config.toml").stat().st_mode) == 0o666


def test_a_file_codex_rewrote_without_the_setting_is_put_back(tmp_path):
    dirs = session_dirs(str(tmp_path), SESSION)
    prepare(dirs)
    (dirs.home / ".codex" / "config.toml").write_text('[projects."/workspace"]\ntrust_level = "trusted"\n')

    assert keep_codex_plugins_off(dirs.home)

    assert (dirs.home / ".codex" / "config.toml").read_text() == CODEX_SETTINGS


def test_preparing_twice_changes_nothing(tmp_path):
    dirs = session_dirs(str(tmp_path), SESSION)
    prepare(dirs)
    before = (dirs.home / ".codex" / "config.toml").stat().st_mtime_ns

    prepare(dirs)

    assert (dirs.home / ".codex" / "config.toml").stat().st_mtime_ns == before


def test_a_home_that_cannot_take_the_file_is_left_alone_and_reported_not_raised(tmp_path):
    """A home codex made itself belongs to the container user; here, as in that case, writing to it fails."""
    home = tmp_path / "home"
    home.mkdir()
    (home / ".codex").write_text("this is in the way")

    assert keep_codex_plugins_off(home) is False

    assert (home / ".codex").read_text() == "this is in the way"
