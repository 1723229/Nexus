"""Share previously written event files with the platform group during upgrade."""

import errno
import os
import re
import stat
import sys
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from uuid import UUID

EVENT_NAME = re.compile(r"event-\d{5,}-[0-9a-fA-F-]{8,}\.json")
MISSING = {errno.ENOENT, errno.ENOTDIR, errno.ELOOP}


@contextmanager
def directory(name: str, parent: int | None = None) -> Iterator[int | None]:
    try:
        descriptor = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
    except OSError as error:
        if error.errno not in MISSING:
            raise
        yield None
        return
    try:
        yield descriptor
    finally:
        os.close(descriptor)


def share_events(events: int) -> int:
    changed = 0
    for name in os.listdir(events):
        if not EVENT_NAME.fullmatch(name):
            continue
        try:
            descriptor = os.open(name, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=events)
        except OSError as error:
            if error.errno in MISSING:
                continue
            raise
        try:
            info = os.fstat(descriptor)
            if (
                stat.S_ISREG(info.st_mode)
                and info.st_nlink == 1
                and (info.st_uid, info.st_gid) == (10001, 10001)
                and stat.S_IMODE(info.st_mode) == 0o600
            ):
                os.fchmod(descriptor, 0o640)
                changed += 1
        finally:
            os.close(descriptor)
    return changed


def share_session(session: int, identifier: UUID) -> int:
    with ExitStack() as opened:
        parent = session
        for component in ("state", "conversations", identifier.hex, "events"):
            current = opened.enter_context(directory(component, parent))
            if current is None:
                return 0
            parent = current
        return share_events(parent)


def share_history(root: str) -> int:
    changed = 0
    with directory(root) as sessions:
        if sessions is None:
            return 0
        for name in os.listdir(sessions):
            try:
                identifier = UUID(name)
            except ValueError:
                continue
            if name not in (str(identifier), identifier.hex):
                continue
            with directory(name, sessions) as session:
                if session is not None:
                    changed += share_session(session, identifier)
    return changed


if __name__ == "__main__":
    if len(sys.argv) == 3:
        # Runtime repair mounts just one stopped conversation. It cannot see any sibling.
        with directory(sys.argv[1]) as mounted:
            changed = share_session(mounted, UUID(sys.argv[2])) if mounted is not None else 0
    else:
        changed = share_history(sys.argv[1])
    print(f"Shared {changed} saved event files with the platform group.")
