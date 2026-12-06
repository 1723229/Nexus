"""Move everything sealed under the old SECRET_KEY to a new one.

    OLD_SECRET_KEY=... NEW_SECRET_KEY=... python scripts/rotate_secret_key.py [--leave-unreadable]

Run it with the API and the worker stopped, then start them with the new SECRET_KEY. Everybody is signed out,
because sessions are signed with the key too. The keys are read from the environment so they do not appear in
a process list. ``--leave-unreadable`` carries on past values the old key cannot open and says how many; without
it the run changes nothing when it finds one.
"""

import asyncio
import os
import sys
from pathlib import Path

backend_dir = Path(__file__).parent.parent
sys.path.append(str(backend_dir))

from src.infrastructure.config.settings import settings  # noqa: E402
from src.infrastructure.database.initialize import close_database  # noqa: E402
from src.infrastructure.database.registry import import_models  # noqa: E402
from src.infrastructure.database.session import local_session  # noqa: E402
from src.modules.model.rotation import RotationBlockedError, reseal  # noqa: E402


async def main() -> int:
    old, new = os.environ.get("OLD_SECRET_KEY", ""), os.environ.get("NEW_SECRET_KEY", "")
    if not old or not new:
        print("Set OLD_SECRET_KEY and NEW_SECRET_KEY in the environment.", file=sys.stderr)
        return 2
    if old == new:
        print("The two keys are the same; there is nothing to do.", file=sys.stderr)
        return 2

    import_models()
    try:
        async with local_session() as db:
            report = await reseal(db, settings.SANDBOX_DATA_DIR, old, new, leave_unreadable="--leave-unreadable" in sys.argv)
    except RotationBlockedError as error:
        print(f"Nothing was changed. {error}", file=sys.stderr)
        return 1
    finally:
        await close_database()

    print(
        f"Moved {report.providers} model providers, {report.mcp_servers} MCP credential envelopes "
        f"and {report.secrets} sealed values in {report.files} files to the new key."
    )
    if report.unreadable:
        print(f"Left {len(report.unreadable)} values the old key could not open.", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
