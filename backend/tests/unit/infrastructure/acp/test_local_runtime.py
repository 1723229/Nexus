"""The local runtime on real child processes: environment, working directory, stderr, and ending the whole tree."""

import asyncio
import json
import os
import sys
import time
from collections.abc import Callable

import pytest
from acp.transports import default_environment

from src.infrastructure.acp.local import STDERR_TAIL_BYTES, LocalRuntime, LocalTransport

ENV_NAMES = "import json, os; print(json.dumps(sorted(os.environ)), flush=True)"
CWD = "import os; print(os.getcwd(), flush=True)"
ECHO = "import sys; print(sys.stdin.readline().strip().upper(), flush=True)"
NOISY = 'import sys; sys.stderr.write("x" * 2_000_000 + "END"); sys.stderr.flush(); print("done", flush=True)'
SLEEP = 'import time; print("up", flush=True); time.sleep(600)'
IGNORES_SIGTERM = 'import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); print("up", flush=True); time.sleep(600)'
GRANDCHILD = (
    "import os, time\n"
    'path = os.environ["HEARTBEAT"]\n'
    "while True:\n"
    '    with open(path, "w") as handle:\n'
    "        handle.write(str(time.time()))\n"
    "    time.sleep(0.05)\n"
)
PARENT = (
    "import subprocess, sys, time\n"
    f'subprocess.Popen([sys.executable, "-c", {GRANDCHILD!r}])\n'
    'print("up", flush=True)\n'
    "time.sleep(600)\n"
)


def python(code: str) -> list[str]:
    return [sys.executable, "-c", code]


async def read_line(transport: LocalTransport, timeout: float = 20.0) -> str:
    line = await asyncio.wait_for(transport.reader.readline(), timeout)
    return line.decode().strip()


async def eventually(check: Callable[[], bool], timeout: float = 10.0) -> None:
    deadline = time.monotonic() + timeout
    while not check():
        assert time.monotonic() < deadline, "the condition was not reached in time"
        await asyncio.sleep(0.02)


async def test_the_agent_gets_the_default_environment_and_what_was_passed_and_nothing_else(tmp_path):
    transport = await LocalRuntime().launch(python(ENV_NAMES), {"AGENT_TOKEN": "abc"}, tmp_path)
    try:
        names = set(json.loads(await read_line(transport)))
    finally:
        await transport.close()

    host_only = set(os.environ) - set(default_environment()) - {"AGENT_TOKEN"}
    assert host_only, "the host has no variable outside the default set, so this would prove nothing"
    assert "AGENT_TOKEN" in names
    assert not host_only & names


async def test_the_agent_starts_in_the_given_directory(tmp_path):
    transport = await LocalRuntime().launch(python(CWD), {}, tmp_path)
    try:
        reported = await read_line(transport)
    finally:
        await transport.close()

    assert os.path.samefile(reported, tmp_path)


async def test_the_streams_are_real_asyncio_streams_and_carry_bytes_both_ways(tmp_path):
    transport = await LocalRuntime().launch(python(ECHO), {}, tmp_path)
    try:
        # The ACP SDK checks for exactly these classes and refuses anything else.
        assert isinstance(transport.reader, asyncio.StreamReader)
        assert isinstance(transport.writer, asyncio.StreamWriter)
        transport.writer.write(b"hello\n")
        await transport.writer.drain()
        assert await read_line(transport) == "HELLO"
    finally:
        await transport.close()


async def test_stderr_is_drained_so_a_chatty_agent_never_blocks_and_only_the_tail_is_kept(tmp_path):
    transport = await LocalRuntime().launch(python(NOISY), {}, tmp_path)
    try:
        assert await read_line(transport) == "done"
        await eventually(lambda: transport.stderr_tail().endswith("END"))
        tail = transport.stderr_tail()
    finally:
        await transport.close()

    assert len(tail.encode()) <= STDERR_TAIL_BYTES


async def test_an_agent_that_exits_on_its_own_reports_its_exit_code(tmp_path):
    transport = await LocalRuntime().launch(python("import sys; sys.exit(3)"), {}, tmp_path)

    assert await asyncio.wait_for(transport.wait(), 20) == 3
    assert transport.returncode == 3
    await transport.close()


async def test_closing_lets_an_agent_that_leaves_when_stdin_closes_exit_by_itself(tmp_path):
    transport = await LocalRuntime().launch(python("import sys; sys.stdin.read()"), {}, tmp_path)

    await transport.close(grace=10.0)

    assert transport.returncode == 0


async def test_closing_ends_an_agent_that_ignores_stdin_closing(tmp_path):
    transport = await LocalRuntime().launch(python(SLEEP), {}, tmp_path)
    try:
        assert await read_line(transport) == "up"
    finally:
        await transport.close(grace=0.3)

    assert transport.returncode is not None


async def test_closing_ends_what_the_agent_started_as_well(tmp_path):
    beat = tmp_path / "heartbeat"
    transport = await LocalRuntime().launch(python(PARENT), {"HEARTBEAT": str(beat)}, tmp_path)
    try:
        assert await read_line(transport) == "up"
        await eventually(beat.exists)
    finally:
        await transport.close(grace=0.3)

    await asyncio.sleep(0.3)  # a grandchild that survived would write again during this time
    settled = beat.stat().st_mtime_ns
    await asyncio.sleep(0.5)
    assert beat.stat().st_mtime_ns == settled


@pytest.mark.skipif(sys.platform == "win32", reason="escalating from SIGTERM to SIGKILL exists only for POSIX groups")
async def test_an_agent_that_ignores_sigterm_is_killed(tmp_path):
    transport = await LocalRuntime().launch(python(IGNORES_SIGTERM), {}, tmp_path)
    try:
        assert await read_line(transport) == "up"
    finally:
        await transport.close(grace=0.3)

    assert transport.returncode == -9


async def test_closing_twice_is_harmless(tmp_path):
    transport = await LocalRuntime().launch(python(SLEEP), {}, tmp_path)

    await transport.close(grace=0.2)
    await transport.close(grace=0.2)

    assert transport.returncode is not None


async def test_an_empty_command_is_refused(tmp_path):
    with pytest.raises(ValueError, match="empty"):
        await LocalRuntime().launch([], {}, tmp_path)


async def test_a_missing_executable_is_reported(tmp_path):
    with pytest.raises(FileNotFoundError, match="executable"):
        await LocalRuntime().launch(["definitely-not-an-acp-agent"], {}, tmp_path)


async def test_a_missing_working_directory_is_reported(tmp_path):
    with pytest.raises(FileNotFoundError, match="working directory"):
        await LocalRuntime().launch(python(CWD), {}, tmp_path / "absent")
