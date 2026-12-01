"""Run the ACP agent as a child process of this process.

Each agent starts in its own process group (a POSIX session, a Windows process group) so that ending it ends
everything it started.  That matters on Windows, where ``dsh`` is a ``.cmd`` shim in front of node: stopping only
the direct child would leave node running.

The child gets the SDK's trimmed default environment plus the variables passed in, and nothing else, which keeps
the application's own secrets (database password, signing key) away from the agent.
"""

from __future__ import annotations

import asyncio
import asyncio.subprocess as aio_subprocess
import contextlib
import errno
import os
import shutil
import signal
import subprocess
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from acp.transports import default_environment

STDERR_TAIL_BYTES = 16 * 1024
_FORCE_WAIT = 10.0


def _signal_group(pgid: int, sig: int) -> None:
    """Signal every process of a POSIX process group; a group that is already gone is not an error.

    Windows has no process groups to signal.  Its callers use ``taskkill`` there and never reach this.
    """
    if sys.platform != "win32":
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(pgid, sig)


async def _taskkill(pid: int) -> None:
    """End a Windows process together with all of its descendants."""
    killer = await asyncio.create_subprocess_exec(
        "taskkill",
        "/PID",
        str(pid),
        "/T",
        "/F",
        stdin=aio_subprocess.DEVNULL,
        stdout=aio_subprocess.DEVNULL,
        stderr=aio_subprocess.DEVNULL,
    )
    await killer.wait()


class LocalTransport:
    """A local agent process, seen through the streams the ACP connection needs."""

    def __init__(self, process: aio_subprocess.Process) -> None:
        if process.stdin is None or process.stdout is None or process.stderr is None:
            process.kill()
            raise RuntimeError("the agent process was started without stdio pipes")
        self._process = process
        self.reader: asyncio.StreamReader = process.stdout
        self.writer: asyncio.StreamWriter = process.stdin
        self._stderr = bytearray()
        self._drain = asyncio.create_task(self._drain_stderr(process.stderr))
        self._closed = False

    async def _drain_stderr(self, stream: asyncio.StreamReader) -> None:
        while chunk := await stream.read(4096):
            self._stderr += chunk
            del self._stderr[:-STDERR_TAIL_BYTES]

    @property
    def returncode(self) -> int | None:
        return self._process.returncode

    def stderr_tail(self) -> str:
        return bytes(self._stderr).decode("utf-8", errors="replace")

    async def wait(self) -> int:
        return await self._process.wait()

    async def close(self, grace: float = 2.0) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            with contextlib.suppress(Exception):
                self.writer.close()
                await asyncio.wait_for(self.writer.wait_closed(), grace)
            if not await self._exited(grace):
                await self._terminate(grace)
            if sys.platform != "win32":
                # Sweep what the agent left behind; on Windows the tree is already gone with taskkill.
                _signal_group(self._process.pid, signal.SIGKILL)
        finally:
            if self._process.returncode is None:
                self._process.kill()
                await self._exited(_FORCE_WAIT)
            await self._stop_drain()

    async def _stop_drain(self) -> None:
        """Let the stderr reader reach end of file so the tail is complete, and make sure its task has finished."""
        done, _ = await asyncio.wait({self._drain}, timeout=1.0)
        if not done:
            self._drain.cancel()
            await asyncio.wait({self._drain})
        if not self._drain.cancelled():
            self._drain.exception()  # retrieved so a failed reader is never reported as an unhandled task error

    async def _exited(self, timeout: float) -> bool:
        try:
            await asyncio.wait_for(self._process.wait(), timeout)
        except TimeoutError:
            return False
        return True

    async def _terminate(self, grace: float) -> None:
        pid = self._process.pid
        if sys.platform == "win32":
            await _taskkill(pid)
        else:
            _signal_group(pid, signal.SIGTERM)
            if not await self._exited(grace):
                _signal_group(pid, signal.SIGKILL)
        await self._exited(_FORCE_WAIT)


class LocalRuntime:
    """Starts agents as children of this process."""

    async def launch(self, argv: Sequence[str], env: Mapping[str, str], cwd: Path) -> LocalTransport:
        if not argv:
            raise ValueError("ACP command cannot be empty")
        if not cwd.is_dir():
            raise FileNotFoundError(errno.ENOENT, f"ACP working directory does not exist: {cwd}")
        child_env = {**default_environment(), **env}
        # Windows exposes npm-installed CLIs as .cmd shims, which create_subprocess_exec cannot find by itself.
        executable = shutil.which(argv[0], path=child_env.get("PATH"))
        if executable is None:
            raise FileNotFoundError(errno.ENOENT, f"ACP executable not found: {argv[0]}")
        options: dict[str, Any] = {}
        if sys.platform == "win32":
            options["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
        else:
            options["start_new_session"] = True
        process = await asyncio.create_subprocess_exec(
            executable,
            *argv[1:],
            stdin=aio_subprocess.PIPE,
            stdout=aio_subprocess.PIPE,
            stderr=aio_subprocess.PIPE,
            env=child_env,
            cwd=str(cwd),
            **options,
        )
        return LocalTransport(process)
