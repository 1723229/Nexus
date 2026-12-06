#!/usr/bin/env python3
"""Drive a deployed stack through the paths only its worker and scheduler walk, and say what happened.

    python3 deploy/script/verify-ops.py --project deploy --api-url http://127.0.0.1:8080
    python3 deploy/script/verify-ops.py --project deploy --api-url http://127.0.0.1:8080 --with-model
    python3 deploy/script/verify-ops.py --project deploy --api-url http://127.0.0.1:8080 --model-only

It registers two throw-away accounts, then makes a sandbox idle and waits for the reaper to take it, reopens it,
kills its container and waits for the reconciler to notice, leaves a container nobody owns and waits for the
reconciler to stop it, restarts the API and checks the live sandbox is still reachable, ages a deleted
conversation and has the worker remove its directory, and (with ``--with-model``) lets a scheduled task run a real
round. It needs Docker on this host and uses only the standard library. Timings are printed because opening a
sandbox is the slow part of the product and nobody should have to guess how slow.

Run it against a stack you own: it changes the database rows of its own throw-away conversation, restarts the
API container, and triggers the daily directory cleanup, which removes every deleted conversation's directory
that is past its retention, not only its own.
"""

import argparse
import http.cookiejar
import json
import secrets
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

WAIT_TICKS = 240  # seconds: a periodic task runs once a minute, and a round trip through it takes a moment
SKIP_LIFECYCLE = False  # set by --model-only: the lifecycle steps lean on each other, so they are skipped together
results: list[tuple[str, bool, str]] = []
timings: dict[str, float] = {}


def shell(*command: str, stdin: str | None = None, check: bool = True) -> str:
    done = subprocess.run(command, input=stdin, capture_output=True, text=True)
    if check and done.returncode != 0:
        raise RuntimeError(f"{' '.join(command[:4])}... exited {done.returncode}: {done.stderr.strip()[:300]}")
    return done.stdout.strip()


class Stack:
    def __init__(self, project: str, api_url: str) -> None:
        self.project, self.api_url = project, api_url.rstrip("/")
        self.api, self.worker, self.postgres = (f"{project}-{name}-1" for name in ("api", "worker", "postgres"))
        self.db_user = shell("docker", "exec", self.postgres, "printenv", "POSTGRES_USER")
        self.db_name = shell("docker", "exec", self.postgres, "printenv", "POSTGRES_DB")
        self.data_dir = shell("docker", "exec", self.api, "printenv", "SANDBOX_DATA_DIR")

    def sql(self, query: str) -> str:
        return shell("docker", "exec", "-i", self.postgres, "psql", "-U", self.db_user, "-d", self.db_name, "-At", stdin=query)

    def container(self, conversation_id: str) -> str:
        return shell("docker", "ps", "-q", "--filter", f"label=nexus.conversation={conversation_id}")

    def has_directory(self, conversation_id: str) -> bool:
        probe = subprocess.run(["docker", "exec", self.api, "test", "-d", f"{self.data_dir}/sessions/{conversation_id}"])
        return probe.returncode == 0

    def status(self, conversation_id: str) -> str:
        return self.sql(f"select execution_status from conversation where id = '{conversation_id}'")

    def instance(self, conversation_id: str) -> tuple[str, int]:
        row = self.sql(
            "select state || '|' || key_generation from sandbox_instance "
            f"where conversation_id = '{conversation_id}' order by id desc limit 1"
        )
        state, generation = row.split("|") if row else ("none", "0")
        return state, int(generation)


class Client:
    def __init__(self, base: str) -> None:
        self.base, self.csrf = base, None
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def call(self, method: str, path: str, data=None, form=None, timeout: int = 180) -> tuple[int, object]:
        headers, body = {}, None
        if data is not None:
            body, headers["content-type"] = json.dumps(data).encode(), "application/json"
        if form is not None:
            body, headers["content-type"] = urllib.parse.urlencode(form).encode(), "application/x-www-form-urlencoded"
        if self.csrf and method != "GET":
            headers["X-CSRF-Token"] = self.csrf
        request = urllib.request.Request(self.base + path, data=body, headers=headers, method=method)
        try:
            with self.opener.open(request, timeout=timeout) as response:
                raw = response.read().decode()
                return response.status, (json.loads(raw) if raw else None)
        except urllib.error.HTTPError as error:
            raw = error.read().decode()
            try:
                return error.code, json.loads(raw)
            except ValueError:
                return error.code, raw[:300]

    def sign_up(self, tag: str, username: str, password: str) -> None:
        status, _ = self.call(
            "POST",
            "/api/v1/users/",
            {"name": "Ops verify", "username": username, "email": f"{username}@ops.example", "password": password},
        )
        assert status == 201, f"sign-up answered {status}"
        self.sign_in(username, password)

    def sign_in(self, username: str, password: str) -> None:
        for _ in range(20):
            status, body = self.call("POST", "/api/v1/auth/login", form={"username": username, "password": password})
            if status != 429:
                break
            time.sleep(15)
        assert status == 200, f"login answered {status}"
        self.csrf = body["csrf_token"]


def wait_until(check, seconds: int = WAIT_TICKS, every: int = 3):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        value = check()
        if value:
            return value
        time.sleep(every)
    return None


def step(name: str, *, lifecycle: bool = True):
    def wrap(function):
        if lifecycle and SKIP_LIFECYCLE:
            return function
        started = time.monotonic()
        try:
            detail = function() or ""
            results.append((name, True, detail))
        except Exception as error:  # a failed step must not hide the ones after it
            results.append((name, False, f"{type(error).__name__}: {error}"))
        timings[name] = time.monotonic() - started
        mark = "PASS" if results[-1][1] else "FAIL"
        print(f"  {mark}  {name}  ({timings[name]:.0f}s)  {results[-1][2]}", flush=True)
        return function

    return wrap


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--project", default="deploy", help="the compose project name (container names start with it)")
    parser.add_argument("--api-url", default="http://127.0.0.1:8080", help="where the stack answers")
    parser.add_argument("--with-model", action="store_true", help="also run a scheduled task through a real model round")
    parser.add_argument("--model-only", action="store_true", help="run only the scheduled real-model round")
    args = parser.parse_args()
    args.with_model = args.with_model or args.model_only
    global SKIP_LIFECYCLE
    SKIP_LIFECYCLE = args.model_only

    stack = Stack(args.project, args.api_url)
    tag = secrets.token_hex(3)
    password = "Aa1!" + secrets.token_hex(9)
    client = Client(stack.api_url)
    print(f"stack {args.project} at {stack.api_url}, data at {stack.data_dir}")

    if not SKIP_LIFECYCLE:
        client.sign_up(tag, f"opsv{tag}", password)
    cid, before = "", 0
    if not SKIP_LIFECYCLE:
        status, _ = client.call(
            "PUT", "/api/settings/secrets", {"name": "ANTHROPIC_API_KEY", "value": "sk-ops-verify-placeholder"}
        )
        assert status == 200, f"saving the placeholder key answered {status}"

        started = time.monotonic()
        status, created = client.call("POST", "/api/conversations", {"tags": {"acpserver": "claude-code"}})
        timings["new conversation (create to ready)"] = time.monotonic() - started
        assert status == 201, f"creating a conversation answered {status}: {created}"
        cid = created["id"]
        print(f"  conversation {cid} opened in {timings['new conversation (create to ready)']:.1f}s")
        assert stack.container(cid), "no sandbox container after create"
        before = stack.instance(cid)[1]

    @step("the reaper takes an idle sandbox and keeps its files")
    def reaped():
        stack.sql(
            "update sandbox_instance set last_active_at = now() - interval '1 hour' "
            f"where conversation_id = '{cid}' and state = 'running'"
        )
        gone = wait_until(lambda: not stack.container(cid))
        assert gone, f"the container was still there after {WAIT_TICKS}s"
        state, generation = stack.instance(cid)
        assert state == "removed" and generation > before, f"instance {state}, key generation {before} -> {generation}"
        assert stack.has_directory(cid), "the conversation's directory is gone"
        return f"removed, key generation {before} -> {generation}"

    @step("reopening a reclaimed conversation brings the sandbox back")
    def reopened():
        started = time.monotonic()
        status, body = client.call("POST", f"/api/conversations/{cid}/runtime/ensure")
        timings["reopen a reclaimed conversation"] = time.monotonic() - started
        assert status == 204, f"ensure answered {status}: {body}"
        assert stack.container(cid), "no container after ensure"
        status, _ = client.call("GET", f"/api/conversations/{cid}")
        assert status == 200, f"reading it through the gateway answered {status}"
        return f"back in {timings['reopen a reclaimed conversation']:.1f}s"

    @step("the reconciler notices a container that vanished and resets the conversation")
    def vanished():
        stack.sql(f"update conversation set execution_status = 'running' where id = '{cid}'")
        shell("docker", "rm", "-f", stack.container(cid))

        def settled():
            state, _ = stack.instance(cid)
            status = stack.status(cid)
            return (state, status) if state == "removed" and status == "idle" else None

        found = wait_until(settled)
        assert found, f"instance {stack.instance(cid)[0]}, conversation {stack.status(cid)}"
        return "instance removed, conversation back to idle"

    @step("the reconciler stops a container the database no longer knows")
    def orphan():
        status, body = client.call("POST", f"/api/conversations/{cid}/runtime/ensure")
        assert status == 204, f"ensure answered {status}: {body}"
        assert stack.container(cid), "no container to orphan"
        stack.sql(
            "update sandbox_instance set state = 'removed', removed_at = now() "
            f"where conversation_id = '{cid}' and state = 'running'"
        )
        assert wait_until(lambda: not stack.container(cid)), f"the orphan was still running after {WAIT_TICKS}s"
        return "stopped"

    @step("a restarted API still reaches a live sandbox, and does not replace it")
    def restarted():
        status, body = client.call("POST", f"/api/conversations/{cid}/runtime/ensure")
        assert status == 204, f"ensure answered {status}: {body}"
        container = stack.container(cid)
        assert container, "no container before the restart"
        shell("docker", "restart", stack.api)
        assert wait_until(
            lambda: shell("docker", "inspect", "-f", "{{.State.Health.Status}}", stack.api, check=False) == "healthy", 120
        ), "the API did not come back healthy"
        status, _ = client.call("GET", f"/api/conversations/{cid}")
        if status == 401:
            client.sign_in(f"opsv{tag}", password)
            status, _ = client.call("GET", f"/api/conversations/{cid}")
        assert status == 200, f"reading it after the restart answered {status}"
        assert stack.container(cid) == container, "the API replaced the container after restarting"
        assert stack.instance(cid)[0] == "running", f"instance is {stack.instance(cid)[0]}"
        return "same container, still running"

    @step("the daily cleanup removes the directory of a conversation deleted long ago")
    def cleaned():
        status, _ = client.call("DELETE", f"/api/conversations/{cid}")
        assert status == 200, f"deleting answered {status}"
        assert wait_until(lambda: not stack.container(cid), 120), "the container survived the delete"
        stack.sql(f"update conversation set deleted_at = now() - interval '8 days' where id = '{cid}'")
        assert stack.has_directory(cid), "the directory was gone before the cleanup could run"
        program = (
            "import asyncio\n"
            "from src.infrastructure.taskiq.worker import default_broker\n"
            "from src.modules.conversation.tasks import remove_expired_directories\n"
            "async def main():\n"
            "    await default_broker.startup()\n"
            "    await remove_expired_directories.kiq()\n"
            "    await default_broker.shutdown()\n"
            "asyncio.run(main())\n"
        )
        shell("docker", "exec", "-i", stack.worker, "python", "-", stdin=program)
        assert wait_until(lambda: not stack.has_directory(cid), 90, 2), (
            "the directory was still there after the cleanup was queued"
        )
        return "directory removed by the worker"

    if args.with_model:
        second = Client(stack.api_url)
        name = f"opsm{tag}"
        second.sign_up(tag, name, password)

        @step("a scheduled task runs a real round and the conversation finishes", lifecycle=False)
        def scheduled():
            status, state = second.call("GET", "/api/model-endpoints/status")
            assert status == 200, f"model status answered {status}"
            kind = next((item["agent_kind"] for item in state if item["source"] == "default"), None)
            assert kind, "no adapter has a platform default model; an administrator has to configure one first"
            status, job = second.call(
                "POST",
                "/api/schedules",
                {
                    "name": f"ops-{tag}",
                    "cron": "* * * * *",
                    "prompt": "Reply with the single word DONE.",
                    "agent_kind": kind,
                    "overlap_policy": "skip",
                },
            )
            assert status == 201, f"creating the task answered {status}: {job}"
            job_id = job["id"]
            try:

                def ran():
                    _, runs = second.call("GET", f"/api/schedules/{job_id}/executions")
                    return runs[0] if isinstance(runs, list) and runs and runs[0].get("conversation_id") else None

                run = wait_until(ran, 300)
                assert run, "no run with a conversation after 300s"
                run_cid = run["conversation_id"]
                finished = wait_until(lambda: stack.status(run_cid) == "finished", 300, 5)
                assert finished, f"the conversation is {stack.status(run_cid)}, not finished"
                second.call("DELETE", f"/api/conversations/{run_cid}")
                return f"run {run['status']}, conversation finished"
            finally:
                second.call("DELETE", f"/api/schedules/{job_id}")

    print()
    for label, seconds in timings.items():
        if label.startswith(("new conversation", "reopen")):
            print(f"  timing  {label}: {seconds:.1f}s")
    failed = [name for name, ok, _ in results if not ok]
    print(
        f"\n{len(results) - len(failed)} of {len(results)} steps passed" + (f"; failed: {', '.join(failed)}" if failed else "")
    )
    return 1 if failed else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except AssertionError as error:
        print(f"setup failed: {error}", file=sys.stderr)
        sys.exit(2)
