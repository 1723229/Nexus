"""What a conversation's container starts with and what its engine is asked to create."""

import stat
from pathlib import Path

from src.modules.conversation.launch import (
    PROJECT_MEMORY_TARGET,
    WORKSPACE,
    engine_request,
    launch_spec,
    prepare,
    project_memory_dir,
    session_dirs,
)
from src.modules.gateway.keys import secret_key, session_key

MASTER = "launch-test-master-key-of-at-least-32-bytes"
CONVERSATION = "6f1c2a9e-3b4d-4e5f-8a7b-9c0d1e2f3a4b"
FORBIDDEN = {
    "agent",
    "agent_profile_id",
    "agent_launch_additions",
    "tool_module_qualnames",
    "plugins",
    "hook_config",
    "client_tools",
    "agent_definitions",
    "worktree",
    "parent_conversation_id",
    "security_analyzer",
    "user_id",
}


def _spec(tmp_path: Path, generation: int = 0):
    dirs = session_dirs(str(tmp_path), CONVERSATION)

    return dirs, launch_spec(
        conversation_id=CONVERSATION, image="img:1", dirs=dirs, master_key=MASTER, key_generation=generation
    )


def test_a_conversations_directories_sit_under_its_own_id(tmp_path):
    dirs = session_dirs(str(tmp_path), CONVERSATION)

    assert dirs.root == tmp_path / "sessions" / CONVERSATION
    assert dirs.workspace == dirs.root / "workspace"
    for inside_state in (dirs.conversations, dirs.persistence, dirs.home):
        assert inside_state.parent == dirs.state


def test_two_conversations_never_share_a_directory(tmp_path):
    first = session_dirs(str(tmp_path), CONVERSATION)
    second = session_dirs(str(tmp_path), "0b9e8d7c-6a5f-4e3d-9c2b-1a0f9e8d7c6b")

    assert not first.root.is_relative_to(second.root)
    assert not second.root.is_relative_to(first.root)


def test_prepare_makes_every_directory_writable_for_the_containers_user(tmp_path):
    dirs = session_dirs(str(tmp_path), CONVERSATION)

    prepare(dirs)

    for path in (dirs.state, dirs.conversations, dirs.persistence, dirs.home, dirs.workspace):
        assert path.is_dir(), path
        assert stat.S_IMODE(path.stat().st_mode) == 0o777, path


def test_prepare_twice_keeps_what_the_first_run_left(tmp_path):
    dirs = session_dirs(str(tmp_path), CONVERSATION)
    prepare(dirs)
    (dirs.workspace / "kept.txt").write_text("still here")

    prepare(dirs)

    assert (dirs.workspace / "kept.txt").read_text() == "still here"


def test_the_container_gets_the_keys_derived_for_this_conversation(tmp_path):
    _, spec = _spec(tmp_path, generation=3)

    assert spec.environment["NEXUS_SESSION_API_KEYS_0"] == session_key(MASTER, CONVERSATION, 3)
    assert spec.environment["NEXUS_SECRET_KEY"] == secret_key(MASTER, CONVERSATION)
    assert spec.environment["NEXUS_SANDBOX_LOCAL_LEASE"] == "1"
    assert MASTER not in spec.environment.values()


def test_a_new_generation_changes_the_session_key_and_leaves_the_secret_key(tmp_path):
    _, before = _spec(tmp_path, generation=0)
    _, after = _spec(tmp_path, generation=1)

    assert before.environment["NEXUS_SESSION_API_KEYS_0"] != after.environment["NEXUS_SESSION_API_KEYS_0"]
    assert before.environment["NEXUS_SECRET_KEY"] == after.environment["NEXUS_SECRET_KEY"]


def test_the_engine_is_pointed_at_directories_that_are_mounted(tmp_path):
    dirs, spec = _spec(tmp_path)
    mounted = {mount.target for mount in spec.mounts}

    for name in ("NEXUS_CONVERSATIONS_PATH", "NEXUS_PERSISTENCE_DIR", "HOME"):
        assert Path(spec.environment[name]).is_relative_to(dirs.state), name
    assert str(dirs.state) in mounted
    assert WORKSPACE in mounted


def test_nothing_but_the_state_and_the_workspace_is_mounted_and_both_are_writable(tmp_path):
    dirs, spec = _spec(tmp_path)

    assert {(mount.source, mount.target) for mount in spec.mounts} == {
        (str(dirs.state), str(dirs.state)),
        (str(dirs.workspace), WORKSPACE),
    }
    assert not any(mount.read_only for mount in spec.mounts)


def test_the_spec_identifies_the_conversation_and_image(tmp_path):
    _, spec = _spec(tmp_path)

    assert spec.conversation_id == CONVERSATION
    assert spec.image == "img:1"


def test_the_engine_request_is_written_wholly_by_the_api():
    body = engine_request(
        conversation_id=CONVERSATION,
        agent_kind="codex",
        model="some-model",
        tags={"acpserver": "codex"},
        secrets={"OPENAI_API_KEY": "sk-x"},
    )

    assert body["conversation_id"] == CONVERSATION
    assert body["workspace"] == {"working_dir": WORKSPACE}
    assert body["agent_settings"] == {"agent_kind": "acp", "acp_server": "codex", "acp_model": "some-model"}
    assert body["tags"] == {"acpserver": "codex"}
    assert body["secrets"] == {"OPENAI_API_KEY": {"kind": "StaticSecret", "value": "sk-x"}}
    assert not FORBIDDEN & set(body)


def test_an_unknown_model_leaves_acp_model_out_rather_than_naming_a_default():
    body = engine_request(conversation_id=CONVERSATION, agent_kind="claude-code", model=None, tags={}, secrets={})

    assert "acp_model" not in body["agent_settings"]
    assert body["secrets"] == {}


def test_every_secret_is_sent_as_a_static_secret_and_none_is_dropped():
    names = {"ANTHROPIC_API_KEY": "a", "ANTHROPIC_BASE_URL": "http://x", "OTHER": "c"}

    body = engine_request(conversation_id=CONVERSATION, agent_kind="claude-code", model=None, tags={}, secrets=names)

    assert {name: sent["value"] for name, sent in body["secrets"].items()} == names
    assert {sent["kind"] for sent in body["secrets"].values()} == {"StaticSecret"}


def _spec_with_memory(tmp_path: Path):
    dirs = session_dirs(str(tmp_path), CONVERSATION)
    memory = tmp_path / "users" / "7" / "memory"

    return (
        dirs,
        memory,
        launch_spec(conversation_id=CONVERSATION, image="img:1", dirs=dirs, master_key=MASTER, key_generation=0, memory=memory),
    )


def test_the_users_memory_is_mounted_where_the_engine_reads_it(tmp_path):
    dirs, memory, spec = _spec_with_memory(tmp_path)
    memory_mounts = [mount for mount in spec.mounts if mount.source == str(memory)]

    assert dirs.memory_mount == dirs.persistence / "memory"
    assert len(memory_mounts) == 1
    assert memory_mounts[0].target == str(dirs.memory_mount)
    assert not memory_mounts[0].read_only
    assert Path(spec.environment["NEXUS_PERSISTENCE_DIR"]) == dirs.persistence


def test_without_the_users_memory_no_memory_directory_is_mounted(tmp_path):
    dirs, spec = _spec(tmp_path)

    assert str(dirs.memory_mount) not in {mount.target for mount in spec.mounts}
    assert len(spec.mounts) == 2


def test_the_users_memory_leaves_the_other_mounts_as_they_were(tmp_path):
    dirs, _, with_memory = _spec_with_memory(tmp_path)
    _, without = _spec(tmp_path)

    assert set(without.mounts) < set(with_memory.mounts)
    assert with_memory.environment == without.environment


def test_prepare_makes_the_users_memory_directory_and_its_mount_point_writable(tmp_path):
    dirs = session_dirs(str(tmp_path), CONVERSATION)
    memory = tmp_path / "users" / "7" / "memory"

    prepare(dirs, memory)

    for path in (memory, dirs.memory_mount):
        assert path.is_dir(), path
        assert stat.S_IMODE(path.stat().st_mode) == 0o777, path


def test_prepare_without_memory_makes_no_memory_directory(tmp_path):
    dirs = session_dirs(str(tmp_path), CONVERSATION)

    prepare(dirs)

    assert not dirs.memory_mount.exists()


def test_a_projects_memory_sits_under_the_project_on_the_data_volume(tmp_path):
    assert project_memory_dir(str(tmp_path), 12) == tmp_path / "projects" / "12" / "memory"
    assert project_memory_dir(str(tmp_path), 12) != project_memory_dir(str(tmp_path), 13)


def test_the_projects_memory_is_mounted_where_the_engine_reads_the_project_index(tmp_path):
    dirs = session_dirs(str(tmp_path), CONVERSATION)
    project = project_memory_dir(str(tmp_path), 12)

    spec = launch_spec(
        conversation_id=CONVERSATION, image="img:1", dirs=dirs, master_key=MASTER, key_generation=0, project_memory=project
    )
    mounts = [mount for mount in spec.mounts if mount.source == str(project)]

    assert PROJECT_MEMORY_TARGET == f"{WORKSPACE}/.nexus/memory"
    assert len(mounts) == 1
    assert mounts[0].target == PROJECT_MEMORY_TARGET
    assert not mounts[0].read_only
    assert dirs.project_memory_mount == dirs.workspace / ".nexus" / "memory"


def test_without_a_project_no_project_memory_is_mounted(tmp_path):
    _, spec = _spec(tmp_path)

    assert PROJECT_MEMORY_TARGET not in {mount.target for mount in spec.mounts}


def test_the_projects_memory_leaves_the_other_mounts_as_they_were(tmp_path):
    dirs = session_dirs(str(tmp_path), CONVERSATION)
    _, without = _spec(tmp_path)
    with_project = launch_spec(
        conversation_id=CONVERSATION,
        image="img:1",
        dirs=dirs,
        master_key=MASTER,
        key_generation=0,
        project_memory=project_memory_dir(str(tmp_path), 12),
    )

    assert set(without.mounts) < set(with_project.mounts)
    assert with_project.environment == without.environment


def test_the_user_and_the_project_memory_are_mounted_side_by_side(tmp_path):
    dirs = session_dirs(str(tmp_path), CONVERSATION)
    user = tmp_path / "users" / "7" / "memory"
    project = project_memory_dir(str(tmp_path), 12)

    spec = launch_spec(
        conversation_id=CONVERSATION,
        image="img:1",
        dirs=dirs,
        master_key=MASTER,
        key_generation=0,
        memory=user,
        project_memory=project,
    )

    assert {(mount.source, mount.target) for mount in spec.mounts} >= {
        (str(user), str(dirs.memory_mount)),
        (str(project), PROJECT_MEMORY_TARGET),
    }
    assert len(spec.mounts) == 4


def test_prepare_makes_the_projects_memory_and_every_parent_of_its_mount_point_writable(tmp_path):
    dirs = session_dirs(str(tmp_path), CONVERSATION)
    project = project_memory_dir(str(tmp_path), 12)

    prepare(dirs, None, project)

    for path in (project, dirs.workspace / ".nexus", dirs.project_memory_mount):
        assert path.is_dir(), path
        assert stat.S_IMODE(path.stat().st_mode) == 0o777, path


def test_prepare_without_a_project_leaves_the_workspace_free_of_a_nexus_directory(tmp_path):
    dirs = session_dirs(str(tmp_path), CONVERSATION)

    prepare(dirs)

    assert not (dirs.workspace / ".nexus").exists()
