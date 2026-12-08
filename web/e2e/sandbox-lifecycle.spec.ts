import { execFileSync, spawnSync } from "node:child_process";
import { createHash, randomUUID } from "node:crypto";
import type { APIRequestContext } from "@playwright/test";
import {
  expect,
  label,
  login,
  sandboxContainerId,
  test as base,
} from "./fixtures";
import {
  csrf,
  removeSandbox,
  seedEngineMessage,
  seedStuckState,
  startSandbox,
  withUserSandboxLimit,
} from "./sandbox-fixtures";

const adminSandbox = "/api/admin/sandbox";
const conversationApi = (id: string) => `/api/conversations/${id}`;

async function waitForAudit(
  admin: APIRequestContext,
  kind: string,
  id: string,
  reason?: string,
) {
  await expect
    .poll(
      async () => {
        const found = await admin.get(`${adminSandbox}/events`, {
          params: { kind },
        });
        await expect(found).toBeOK();
        const items: {
          conversation_id: string;
          detail: { reason?: string };
        }[] = (await found.json()).items;
        return items.some(
          (item) =>
            item.conversation_id === id &&
            (!reason || item.detail.reason === reason),
        );
      },
      { timeout: 30_000, intervals: [500, 1_000] },
    )
    .toBe(true);
}

interface Lifecycle {
  owner: APIRequestContext;
  headers: Record<string, string>;
  admin: APIRequestContext;
  adminHeaders: Record<string, string>;
  ownerId: number;
  newId(): string;
  create(text?: string): Promise<string>;
}

const test = base.extend<{ lifecycle: Lifecycle }>({
  lifecycle: async ({ page, browser }, supply) => {
    const owner = await login(page, "authuser");
    const headers = csrf(owner.csrfToken);
    const context = await browser.newContext({
      baseURL: process.env.WEB_BASE_URL,
    });
    const administrator = await context.newPage();
    const admin = await login(administrator, "admin");
    const ids = new Set<string>();
    const newId = () => {
      const id = randomUUID();
      ids.add(id);
      return id;
    };
    try {
      const instances = await administrator.request.get(
        `${adminSandbox}/instances`,
      );
      await expect(instances).toBeOK();
      expect(
        (await instances.json()).filter(
          (entry: { owner_id: number }) => entry.owner_id === owner.id,
        ),
        "The acceptance account must have no active sandboxes before a lifecycle test",
      ).toEqual([]);
      const capacity = await administrator.request.get(
        `${adminSandbox}/capacity`,
      );
      await expect(capacity).toBeOK();
      expect(
        (await capacity.json()).available,
        "Keep room for the acceptance containers",
      ).toBeGreaterThanOrEqual(2);
      await supply({
        owner: page.request,
        headers,
        admin: administrator.request,
        adminHeaders: csrf(admin.csrfToken),
        ownerId: owner.id,
        newId,
        create: async (text) => {
          const id = newId();
          await expect(await startSandbox(page.request, headers, id)).toBeOK();
          if (text) seedEngineMessage(id, text);
          return id;
        },
      });
    } finally {
      await page.goto("/conversations");
      for (const id of ids) {
        const removed = await page.request.delete(conversationApi(id), {
          headers,
        });
        expect([200, 404]).toContain(removed.status());
      }
      await context.close();
    }
  },
});

test("quota pressure reclaims an idle sandbox and keeps the old chat readable", async ({
  page,
  lifecycle,
}) => {
  const { owner, admin, adminHeaders, ownerId, create } = lifecycle;
  const text = `History survives ${randomUUID()}`;
  const first = await create(text);
  const oldContainer = sandboxContainerId(first);
  expect(oldContainer).not.toBe("");
  const image = process.env.NEXUS_TEST_SANDBOX_IMAGE;
  if (image) {
    const format = { encoding: "utf8" } as const;
    const expected = execFileSync(
      "docker",
      ["image", "inspect", "--format", "{{.Id}}", image],
      format,
    ).trim();
    const actual = execFileSync(
      "docker",
      ["container", "inspect", "--format", "{{.Image}}", oldContainer],
      format,
    ).trim();
    expect(actual, "New test sandboxes must use the acceptance image").toBe(
      expected,
    );
  }
  await withUserSandboxLimit(admin, adminHeaders, ownerId, 1, async () => {
    const second = await create();
    expect(sandboxContainerId(first)).toBe("");
    expect(sandboxContainerId(second)).not.toBe("");
    expect(
      (await owner.get(`${conversationApi(first)}/events/count`)).status(),
    ).toBe(503);
    await page.goto(`/conversations/${first}`);
    await expect(
      page.getByTestId("user-message").filter({ hasText: text }),
    ).toBeVisible();
    expect(sandboxContainerId(first)).toBe("");
    const audit = await admin.get(`${adminSandbox}/events`, {
      params: { kind: "reclaimed_quota" },
    });
    await expect(audit).toBeOK();
    expect((await audit.json()).items).toEqual(
      expect.arrayContaining([
        expect.objectContaining({
          conversation_id: first,
          actor_type: "system",
        }),
      ]),
    );
  });
});

test("a real browser WebSocket protects an idle sandbox from quota reclaim", async ({
  page,
  lifecycle,
}) => {
  const { owner, headers, admin, adminHeaders, ownerId, create, newId } =
    lifecycle;
  const first = await create("Hold this sandbox while I am reading");
  const containerId = sandboxContainerId(first);
  const attempted = newId();
  await withUserSandboxLimit(admin, adminHeaders, ownerId, 1, async () => {
    await page.goto(`/conversations/${first}`);
    await expect(
      page.getByTestId("user-message").filter({ hasText: "Hold this sandbox" }),
    ).toBeVisible();
    await page.evaluate(async (id) => {
      const endpoint = new URL(`/sockets/session/${id}`, location.href);
      endpoint.protocol = location.protocol === "https:" ? "wss:" : "ws:";
      const socket = new WebSocket(endpoint);
      await new Promise<void>((resolve, reject) => {
        socket.addEventListener("open", () => resolve(), { once: true });
        socket.addEventListener(
          "error",
          () => reject(new Error("The session socket did not open")),
          { once: true },
        );
      });
    }, first);
    const refused = await startSandbox(owner, headers, attempted);
    expect(refused.status()).toBe(429);
    expect(sandboxContainerId(first)).toBe(containerId);
    expect(sandboxContainerId(attempted)).toBe("");

    await page.goto("/conversations");
    await expect
      .poll(
        async () => {
          const response = await startSandbox(owner, headers, attempted);
          expect([201, 429]).toContain(response.status());
          return response.status();
        },
        { timeout: 80_000, intervals: [4_000, 6_000] },
      )
      .toBe(201);
    expect(sandboxContainerId(first)).toBe("");
    expect(sandboxContainerId(attempted)).not.toBe("");
  });
});

test("a live turn survives quota pressure until an administrator explicitly stops it", async ({
  lifecycle,
}) => {
  const { owner, headers, admin, adminHeaders, ownerId, create, newId } =
    lifecycle;
  const id = await create();
  const endpoint = conversationApi(id);
  const container = sandboxContainerId(id);
  await withUserSandboxLimit(admin, adminHeaders, ownerId, 1, async () => {
    const turn = await owner.post(`${endpoint}/events`, {
      headers,
      data: {
        role: "user",
        run: true,
        content: [
          {
            type: "text",
            text: "Use the shell to run exactly sleep 35, then answer DONE.",
          },
        ],
      },
      timeout: 120_000,
    });
    await expect(turn).toBeOK();
    await expect
      .poll(
        async () => (await (await owner.get(endpoint)).json()).execution_status,
      )
      .toBe("running");
    const attempted = newId();
    expect((await startSandbox(owner, headers, attempted)).status()).toBe(429);
    expect(sandboxContainerId(id)).toBe(container);
    expect(sandboxContainerId(attempted)).toBe("");

    await expect(
      await admin.post(`${adminSandbox}/instances/${id}/stop`, {
        headers: adminHeaders,
        timeout: 60_000,
      }),
    ).toBeOK();
    await waitForAudit(admin, "stopped_by_admin", id);
    expect(sandboxContainerId(id)).toBe("");
    await expect(await owner.get(`${endpoint}/history`)).toBeOK();
  });
});

test("the deployed worker reconciles a vanished container and the owner can restore it", async ({
  page,
  lifecycle,
}) => {
  const { owner, headers, admin, create } = lifecycle;
  const text = `Survived worker reconciliation ${randomUUID()}`;
  const id = await create(text);
  const another = await create();
  const endpoint = conversationApi(id);
  const vanish = (conversationId: string) => {
    const container = sandboxContainerId(conversationId);
    expect(container).toMatch(/^[0-9a-f]{12,64}$/);
    execFileSync("docker", ["container", "rm", "--force", container], {
      stdio: "ignore",
    });
    return container;
  };
  const prior = vanish(id);
  await waitForAudit(admin, "reconcile_removed", id, "vanished");
  vanish(another);
  await waitForAudit(admin, "reconcile_removed", another, "vanished");
  await page.goto(`/conversations/${id}`);
  await expect(
    page.getByTestId("user-message").filter({ hasText: text }),
  ).toBeVisible();
  expect(sandboxContainerId(id)).toBe("");

  await expect(
    await owner.post(`${endpoint}/runtime/ensure`, {
      headers,
      timeout: 120_000,
    }),
  ).toBeOK();
  expect(sandboxContainerId(id)).not.toBe("");
  expect(sandboxContainerId(id)).not.toBe(prior);
  expect((await owner.get(`${endpoint}/events/count`)).status()).toBe(200);
});

test("the deployed worker removes an orphan of this deployment and records it", async ({
  lifecycle,
}) => {
  const deployment = process.env.SANDBOX_DEPLOYMENT;
  expect(
    deployment,
    "Supply the deployment label of the acceptance stack",
  ).toBeTruthy();
  const id = lifecycle.newId();
  const digest = createHash("sha256")
    .update(`${deployment}\0${id}`)
    .digest("hex")
    .slice(0, 32);
  const orphan = execFileSync(
    "docker",
    [
      "run",
      "-d",
      "--rm",
      "--network",
      "none",
      "--name",
      `nexus-sandbox-${digest}`,
      "--label",
      `nexus.deployment=${deployment}`,
      "--label",
      `nexus.conversation=${id}`,
      process.env.NEXUS_TEST_SANDBOX_IMAGE ?? "nexus-sandbox-base:latest",
      "sleep",
      "90",
    ],
    { encoding: "utf8" },
  ).trim();
  try {
    await waitForAudit(lifecycle.admin, "reconcile_orphan_stopped", id);
    expect(sandboxContainerId(id)).toBe("");
    expect(
      (await lifecycle.owner.get(`${conversationApi(id)}/history`)).status(),
    ).toBe(404);
  } finally {
    if (sandboxContainerId(id))
      spawnSync("docker", ["container", "rm", "--force", orphan]);
  }
});

test("concurrent restores share one container and one audited incarnation", async ({
  lifecycle,
}) => {
  const { owner, headers, admin, create } = lifecycle;
  const id = await create("One message before all of the restores");
  const endpoint = conversationApi(id);
  await removeSandbox(owner, headers, id);
  expect(sandboxContainerId(id)).toBe("");

  const restored = await Promise.all(
    Array.from({ length: 6 }, () =>
      owner.post(`${endpoint}/runtime/ensure`, { headers, timeout: 120_000 }),
    ),
  );
  expect(restored.map((answer) => answer.status())).toEqual(Array(6).fill(204));
  expect(sandboxContainerId(id)).toMatch(/^[0-9a-f]{12,64}$/);
  const audit = await admin.get(`${adminSandbox}/events`, {
    params: { kind: "created" },
  });
  await expect(audit).toBeOK();
  const items: {
    conversation_id: string;
    instance_id: number;
    detail: Record<string, unknown>;
  }[] = (await audit.json()).items;
  const matching = items.filter((item) => item.conversation_id === id);
  expect(matching).toHaveLength(2);
  expect(new Set(matching.map((item) => item.instance_id)).size).toBe(2);
  expect(
    matching.filter((item) => item.detail.operation === "restore"),
  ).toHaveLength(1);
});

test("a persisted stuck state survives restore and is named in the browser", async ({
  page,
  lifecycle,
}) => {
  const { owner, headers, create } = lifecycle;
  const id = await create("A conversation with a persisted stuck status");
  await removeSandbox(owner, headers, id);
  seedStuckState(id);

  await expect(
    await owner.post(`${conversationApi(id)}/runtime/ensure`, {
      headers,
      timeout: 120_000,
    }),
  ).toBeOK();
  const engine = await owner.get(conversationApi(id));
  await expect(engine).toBeOK();
  expect((await engine.json()).execution_status).toBe("stuck");
  await expect
    .poll(
      async () => {
        const list = await owner.get("/api/conversations");
        const items: { id: string; execution_status: string }[] = (
          await list.json()
        ).items;
        return items.find((item) => item.id === id)?.execution_status;
      },
      { timeout: 85_000, intervals: [1_000, 3_000] },
    )
    .toBe("stuck");
  await page.goto(`/conversations/${id}`);
  const card = page.locator(`a[href*="/conversations/${id}"]`);
  await expect(
    card.getByRole("img", { name: label("COMMON$STUCK") }),
  ).toBeVisible();
});
