"""Building a sandbox profile without a daemon: what a Dockerfile may start from, the image name, the context."""

import io
import tarfile
from unittest.mock import Mock

import pytest
from pydantic import ValidationError
from requests.exceptions import ReadTimeout

from src.modules.sandbox.build import (
    PROBE_TIMEOUT_SECONDS,
    BuildFailedError,
    build,
    build_context,
    check_dockerfile,
    content_hash,
    image_tag,
)
from src.modules.sandbox.exceptions import InvalidDockerfileError
from src.modules.sandbox.profile_schemas import SandboxProfileCreate, SandboxProfileUpdate

BASE = "nexus-sandbox-base:latest"


@pytest.mark.parametrize(
    "text",
    [
        f"FROM {BASE}\nRUN echo hi\n",
        f"# a comment first\n\nFROM {BASE}\nENV A=1\n",
        f"from {BASE}",
        f"FROM {BASE}\nCOPY <<'END' /tmp/example\nFROM another AS docs\nEND\n",
        f"FROM {BASE}\nRUN cat <<-END\n\tFROM --platform=linux/amd64 example\n\tEND\n",
        f"FROM {BASE}\nRUN echo \\\n# continued argument\nFROM another AS docs\n",
        f"# escape=`\nFROM {BASE}\nRUN echo `\nFROM another AS docs\n",
    ],
)
def test_a_dockerfile_from_the_sandbox_base_is_accepted(text: str) -> None:
    check_dockerfile(text, BASE)


@pytest.mark.parametrize(
    "text",
    [
        "",
        "# nothing but a comment\n",
        "FROM ubuntu:24.04\nRUN echo hi\n",
        f"RUN echo hi\nFROM {BASE}\n",
        f"FROM {BASE}:other\n",
        f"FROM {BASE}\nRUN echo hi\nFROM ubuntu\n",
        f"FROM {BASE}\nfRoM --platform=linux/amd64 {BASE} AS final\n",
        f"FROM {BASE}\nFROM {BASE} AS final\n",
        f"FROM {BASE}\nFR\\\nOM {BASE}\n",
        f"# escape=`\nFROM {BASE}\nFR`\nOM {BASE}\n",
        f"FROM {BASE}\nCOPY <<END /tmp/example\nFROM docs\nEND\nFR\\\nOM --platform=linux/amd64 {BASE} AS final\n",
        f"FROM {BASE}\nRUN echo '<<END'\nFROM {BASE} AS final\n",
        f"FROM {BASE}\nRUN echo \\\nFROM text\nFROM {BASE} AS final\n",
        f"FROM {BASE} AS build\n",
    ],
)
def test_a_dockerfile_from_anything_else_or_in_several_stages_is_refused(text: str) -> None:
    with pytest.raises(InvalidDockerfileError):
        check_dockerfile(text, BASE)


def test_a_probe_that_times_out_is_failed_and_removed() -> None:
    client = Mock()
    client.api.build.return_value = []
    probe = client.containers.create.return_value
    probe.wait.side_effect = ReadTimeout()

    with pytest.raises(BuildFailedError) as failure:
        build(client, "profile:tag", b"context")

    assert "timed out" in failure.value.log
    assert 0 < probe.wait.call_args.kwargs["timeout"] <= PROBE_TIMEOUT_SECONDS
    probe.remove.assert_called_once_with(force=True, v=True)
    client.images.get.assert_not_called()


def test_a_daemon_timeout_during_cleanup_reports_the_probe_id() -> None:
    client = Mock()
    client.api.build.return_value = []
    probe = client.containers.create.return_value
    probe.id = "test-probe"
    probe.wait.side_effect = ReadTimeout()
    probe.remove.side_effect = ReadTimeout("daemon unavailable")

    with pytest.raises(BuildFailedError) as failure:
        build(client, "profile:tag", b"context")

    assert "probe timed out" in failure.value.log
    assert "could not remove probe container test-probe" in failure.value.log
    client.images.get.assert_not_called()


def test_the_image_name_follows_what_the_build_reads() -> None:
    dockerfile = f"FROM {BASE}\n"
    first = image_tag("Tools", dockerfile, {"a.sh": "echo a"})

    assert first.startswith("nexus-sandbox-profile-tools:")
    assert first == image_tag("Tools", dockerfile, {"a.sh": "echo a"})
    assert first != image_tag("Tools", dockerfile + "RUN true\n", {"a.sh": "echo a"})
    assert first != image_tag("Tools", dockerfile, {"a.sh": "echo b"})
    assert first != image_tag("Tools", dockerfile, {"b.sh": "echo a"})
    assert len(content_hash(dockerfile, {})) == 12


def test_the_hash_does_not_depend_on_the_order_of_the_files() -> None:
    files = {"a": "1", "b": "2"}

    assert content_hash("x", files) == content_hash("x", dict(reversed(files.items())))


def test_a_file_cannot_pose_as_another_by_moving_the_boundary() -> None:
    assert content_hash("x", {"a": "b\x00c"}) != content_hash("x", {"a\x00b": "c"})


def test_the_context_carries_the_dockerfile_and_every_file() -> None:
    archive = tarfile.open(fileobj=io.BytesIO(build_context("FROM x\n", {"bin/run.sh": "echo run"})))
    names = archive.getnames()

    assert sorted(names) == ["Dockerfile", "bin/run.sh"]
    extracted = archive.extractfile("bin/run.sh")
    assert extracted is not None
    assert extracted.read() == b"echo run"


def test_a_profile_asks_for_a_plain_name_and_sane_limits() -> None:
    SandboxProfileCreate(name="data-science_2", dockerfile=f"FROM {BASE}\n")

    for bad in ({"name": "has space"}, {"name": ""}, {"cpu_millicores": 10}, {"memory_mib": 64}, {"pids_limit": 1}):
        with pytest.raises(ValidationError):
            SandboxProfileCreate(**{"name": "ok", "dockerfile": f"FROM {BASE}\n", **bad})


@pytest.mark.parametrize(
    "files",
    [
        {"../escape": "x"},
        {"/abs": "x"},
        {"a//b": "x"},
        {"Dockerfile": "x"},
        {"a b": "x"},
        {"./a": "x"},
    ],
)
def test_build_files_must_be_plain_relative_paths(files: dict[str, str]) -> None:
    with pytest.raises(ValidationError):
        SandboxProfileCreate(name="p", dockerfile=f"FROM {BASE}\n", build_files=files)


def test_there_are_limits_on_how_much_a_profile_carries() -> None:
    with pytest.raises(ValidationError):
        SandboxProfileCreate(name="p", dockerfile=f"FROM {BASE}\n", build_files={f"f{n}": "x" for n in range(33)})
    with pytest.raises(ValidationError):
        SandboxProfileCreate(name="p", dockerfile=f"FROM {BASE}\n", build_files={"big": "x" * (256 * 1024 + 1)})
    with pytest.raises(ValidationError):
        SandboxProfileCreate(name="p", dockerfile="x" * (64 * 1024 + 1))


@pytest.mark.parametrize("key", ["NEXUS_SECRET_KEY", "HOME", "1BAD", "has-dash", ""])
def test_a_profile_cannot_set_the_variables_the_platform_owns(key: str) -> None:
    with pytest.raises(ValidationError):
        SandboxProfileCreate(name="p", dockerfile=f"FROM {BASE}\n", environment={key: "x"})


def test_an_update_leaves_out_what_it_does_not_send_and_refuses_null_where_a_value_is_needed() -> None:
    assert SandboxProfileUpdate(description="d").model_fields_set == {"description"}
    assert SandboxProfileUpdate(description=None).description is None

    for field in ("name", "dockerfile", "build_files", "environment", "cpu_millicores", "is_default"):
        with pytest.raises(ValidationError):
            SandboxProfileUpdate(**{field: None})
