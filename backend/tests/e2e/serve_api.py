"""Starts the API of the browser end-to-end tests: a real uvicorn on the test-stack PostgreSQL and Redis, with the scripted ACP
agent as the provider, and the administrator the browser signs in as.

Run from backend/:  python tests/e2e/serve_api.py [port]
The browser tests start it through Playwright's webServer.  It seeds the account, then replaces itself with uvicorn, so the
process Playwright holds is the server.
"""

import os
import subprocess
import sys
import tempfile
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BACKEND))

from tests.e2e.test_api_process_turn import PASSWORD, _environment  # noqa: E402


def main() -> None:
    port = sys.argv[1] if len(sys.argv) > 1 else "8000"
    environment = _environment(Path(tempfile.mkdtemp(prefix="browser-e2e-workspaces-")))
    web_port = os.environ.get("E2E_WEB_PORT", "5173")  # the dev server the browser opens, which the API has to allow
    environment["CORS_ORIGINS"] = f"http://127.0.0.1:{web_port},http://localhost:{web_port}"
    environment["FRONTEND_URL"] = f"http://127.0.0.1:{web_port}"
    # The API creates the tables when it starts, which is after the account has to exist, so they are made first.
    tables = subprocess.run(
        [
            sys.executable,
            "-c",
            "import asyncio; from src.infrastructure.database.session import create_tables; asyncio.run(create_tables())",
        ],
        cwd=BACKEND,
        env=environment,
        capture_output=True,
        text=True,
        encoding="utf-8",  # the children run with PYTHONUTF8=1; the host's code page (GBK on Windows) would not read it
        errors="replace",
        timeout=180,
    )
    if tables.returncode != 0:
        sys.stderr.write(tables.stdout[-2000:] + tables.stderr[-2000:])
        raise SystemExit(tables.returncode)
    seeded = subprocess.run(
        [sys.executable, "scripts/create_first_superuser.py"],
        cwd=BACKEND,
        env=environment,
        capture_output=True,
        text=True,
        encoding="utf-8",  # the children run with PYTHONUTF8=1; the host's code page (GBK on Windows) would not read it
        errors="replace",
        timeout=180,
    )
    if seeded.returncode != 0:
        sys.stderr.write(seeded.stdout[-2000:] + seeded.stderr[-2000:])
        raise SystemExit(seeded.returncode)
    print(f"account: e2e-admin@example.com / {PASSWORD}", flush=True)
    # Run it as a child and wait: on Windows os.execve starts a new process and lets this one exit, which leaves the server
    # running where the tool that started this script can no longer reach it, and every run would leave one behind.
    server = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "src.interfaces.main:app", "--host", "127.0.0.1", "--port", port],
        cwd=BACKEND,
        env=environment,
    )
    try:
        raise SystemExit(server.wait())
    finally:
        if server.poll() is None:
            server.terminate()
            try:
                server.wait(timeout=20)
            except subprocess.TimeoutExpired:
                server.kill()


if __name__ == "__main__":
    main()
