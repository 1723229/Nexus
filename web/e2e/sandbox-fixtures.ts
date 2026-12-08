import { execFileSync } from "node:child_process";
import type { APIRequestContext } from "@playwright/test";
import { expect, sandboxContainerId } from "./fixtures";

const adminSandbox = "/api/admin/sandbox";

export function faultInSavedWorkspace(id: string, enabled: boolean) {
  sandboxData(
    id,
    [
      "workspace = root / 'workspace'",
      "hold = root / '.qa-unavailable-workspace'",
      "original, destination = (workspace, hold) if sys.argv[2] == 'hide' else (hold, workspace)",
      "assert original.is_dir() and not original.is_symlink() and not destination.exists()",
      "original.rename(destination)",
    ],
    enabled ? "hide" : "restore",
  );
}

export function seedStuckState(id: string) {
  sandboxData(id, [
    "path = root / 'state' / 'conversations' / identifier.hex / 'base_state.json'",
    "state = json.loads(path.read_text())",
    "state['execution_status'] = 'stuck'",
    "path.write_text(json.dumps(state))",
  ]);
}

export function savedEventMode(id: string, eventId: string, ownerOnly = false) {
  return sandboxData(
    id,
    [
      "event = uuid.UUID(sys.argv[2])",
      "events = root / 'state' / 'conversations' / identifier.hex / 'events'",
      "matches = [p for p in events.glob('event-*.json') if p.name.endswith(('-' + str(event) + '.json', '-' + event.hex + '.json'))]",
      "assert len(matches) == 1 and matches[0].is_file() and not matches[0].is_symlink()",
      "path = matches[0]",
      "assert (path.stat().st_uid, path.stat().st_gid) == (10001, 10001)",
      "if sys.argv[3] == 'private': path.chmod(0o600)",
      "print(oct(path.stat().st_mode & 0o777))",
    ],
    eventId,
    ownerOnly ? "private" : "check",
  ).trim();
}

function sandboxData(id: string, statements: string[], ...args: string[]) {
  const container = process.env.NEXUS_E2E_API_CONTAINER;
  if (!container)
    throw new Error(
      "Set NEXUS_E2E_API_CONTAINER to the API container of the acceptance deployment.",
    );
  const code = [
    "import json, os, sys, uuid",
    "from pathlib import Path",
    "identifier = uuid.UUID(sys.argv[1])",
    "root = Path(os.environ['SANDBOX_DATA_DIR']) / 'sessions' / str(identifier)",
    ...statements,
  ].join("\n");
  return execFileSync(
    "docker",
    ["exec", "--user", "0", container, "python", "-c", code, id, ...args],
    { encoding: "utf8", stdio: ["ignore", "pipe", "ignore"] },
  );
}

export function csrf(csrfToken: string) {
  return { "X-CSRF-Token": csrfToken };
}

export async function startSandbox(
  request: APIRequestContext,
  headers: Record<string, string>,
  id: string,
) {
  return request.post("/api/conversations", {
    headers,
    data: { conversation_id: id },
    timeout: 120_000,
  });
}

export async function saveMessage(
  request: APIRequestContext,
  headers: Record<string, string>,
  id: string,
  text: string,
) {
  await expect(
    await request.post(`/api/conversations/${id}/events`, {
      headers,
      data: { role: "user", content: [{ type: "text", text }], run: false },
      timeout: 120_000,
    }),
  ).toBeOK();
}

export function seedEngineMessage(id: string, text: string) {
  const container = sandboxContainerId(id);
  expect(container).toMatch(/^[a-f0-9]{12,64}$/);
  const code = [
    "import json, os, sys, urllib.request",
    "url = 'http://127.0.0.1:8000/api/conversations/' + sys.argv[1] + '/events'",
    "payload = {'role': 'user', 'content': [{'type': 'text', 'text': sys.argv[2]}], 'run': False}",
    "headers = {'Content-Type': 'application/json', 'x-session-api-key': os.environ['NEXUS_SESSION_API_KEYS_0']}",
    "with urllib.request.urlopen(urllib.request.Request(url, data=json.dumps(payload).encode(), headers=headers), timeout=30) as response: assert response.status == 200",
  ].join("\n");
  execFileSync("docker", ["exec", container, "python", "-c", code, id, text]);
}

export async function removeSandbox(
  request: APIRequestContext,
  headers: Record<string, string>,
  id: string,
) {
  await expect(
    await request.post(`/api/conversations/${id}/runtime/stop`, { headers }),
  ).toBeOK();
  await expect
    .poll(async () =>
      (await request.get(`/api/conversations/${id}/events/count`)).status(),
    )
    .toBe(503);
}

export async function withUserSandboxLimit<T>(
  request: APIRequestContext,
  adminHeaders: Record<string, string>,
  userId: number,
  limit: number,
  run: () => Promise<T>,
): Promise<T> {
  const limits = await request.get(`${adminSandbox}/quota`);
  await expect(limits).toBeOK();
  const users = (await limits.json()).users as Array<{
    user_id: number;
    max_per_user: number | null;
    memory_mib: number | null;
    cpu_millicores: number | null;
    pids_limit: number | null;
  }>;
  const previous = users.find((row) => row.user_id === userId);
  const { max_per_user, memory_mib, cpu_millicores, pids_limit } =
    previous ?? {};
  const resources = { memory_mib, cpu_millicores, pids_limit };
  const url = `${adminSandbox}/quota/users/${userId}`;
  await expect(
    await request.put(url, {
      headers: adminHeaders,
      data: { ...resources, max_per_user: limit },
    }),
  ).toBeOK();
  try {
    return await run();
  } finally {
    if (previous) {
      await expect(
        await request.put(url, {
          headers: adminHeaders,
          data: { ...resources, max_per_user },
        }),
      ).toBeOK();
    } else {
      await expect(
        await request.delete(url, { headers: adminHeaders }),
      ).toBeOK();
    }
  }
}
