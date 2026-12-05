import { randomUUID } from "node:crypto";
import { execFileSync } from "node:child_process";
import type { Page } from "@playwright/test";
import { expect, login, sandboxContainerId, test } from "./fixtures";

type Kind = "claude-code" | "codex";
type Endpoint = {
  id: number;
  agent_kind: Kind;
  enabled: boolean;
  is_default: boolean;
  base_url: string;
  default_model: string;
};

const endpoints = "/api/model-endpoints";
const sandboxes = "/api/sandbox-profiles";
const runId = () => randomUUID().replaceAll("-", "").slice(0, 12);
const matches = (url: string, pathname: string) =>
  new URL(url).pathname === pathname;

function credential(kind: Kind) {
  const key =
    process.env[`NEXUS_E2E_${kind.replace("-", "_").toUpperCase()}_KEY`] ||
    process.env.NEXUS_E2E_MODEL_KEY;
  if (!key)
    throw new Error(
      `Provide the QA model key for ${kind} (see web/e2e/README.md).`,
    );
  return key;
}

async function defaults(page: Page): Promise<Endpoint[]> {
  const response = await page.request.get(endpoints);
  await expect(response).toBeOK();
  return (await response.json()).filter(
    (e: Endpoint) => e.is_default && e.enabled,
  );
}

async function submitAndRead(page: Page, prompt: string, expected: string) {
  await page.getByTestId("chat-input").fill(prompt);
  await page.getByTestId("submit-button").click();
  const answer = page
    .getByTestId("agent-message")
    .filter({ hasText: expected })
    .last();
  await expect(answer.getByTestId("read-aloud")).toBeVisible({
    timeout: 120_000,
  });
}

test("manage a real platform model endpoint and use it as the default", async ({
  page,
}) => {
  const auth = await login(page, "adminops");
  const headers = { "X-CSRF-Token": auth.csrfToken };
  const original = (await defaults(page)).find((e) => e.agent_kind === "codex");
  if (!original?.base_url || !original.default_model)
    throw new Error("Configure a working default Codex endpoint on QA.");
  const name = `ops-model-${runId()}`;
  const key = credential("codex");
  let id: number | undefined, cid: string | undefined;
  await page.goto("/settings/admin-models");
  try {
    await test.step("save, mask and edit the endpoint", async () => {
      await page.getByTestId("endpoint-add").click();
      await page.getByTestId("endpoint-cancel").click();
      await page.getByTestId("endpoint-add").click();
      await page.getByTestId("endpoint-save").click();
      await expect(page.getByTestId("endpoint-name")).toHaveAttribute(
        "aria-invalid",
        "true",
      );
      for (const name of ["endpoint-enabled", "endpoint-is-default"]) {
        const box = page.getByTestId(name),
          original = await box.isChecked();
        await box.locator("..").click();
        await expect(box).toBeChecked({ checked: !original });
        await box.locator("..").click();
      }
      await page.getByTestId("endpoint-agent").click();
      await page.locator('[role="option"][data-key="codex"]').click();
      await page.getByTestId("endpoint-name").fill(name);
      await page.getByTestId("endpoint-key").fill(key);
      await page.getByTestId("endpoint-base-url").fill(original.base_url);
      await page
        .getByTestId("endpoint-default-model")
        .fill(original.default_model);
      await page.getByTestId("endpoint-models").fill(original.default_model);
      const [response] = await Promise.all([
        page.waitForResponse(
          (r) => matches(r.url(), endpoints) && r.request().method() === "POST",
        ),
        page.getByTestId("endpoint-save").click(),
      ]);
      expect(response.status()).toBe(201);
      const value = await response.json();
      id = value.id;
      expect(Object.hasOwn(value, "api_key")).toBe(false);
      expect(
        typeof value.api_key_masked === "string" &&
          value.api_key_masked !== key,
      ).toBe(true);
      const item = page.locator(`[data-endpoint-id="${id}"]`);
      await item.getByTestId("endpoint-edit").click();
      await expect(page.getByTestId("endpoint-key")).toHaveValue("");
      await page.getByTestId("endpoint-name").fill(name + "-edited");
      await page.getByTestId("endpoint-save").click();
      await expect(item).toContainText(name + "-edited");
      await item.getByTestId("endpoint-toggle").click();
      await expect(item.getByTestId("endpoint-disabled-badge")).toBeVisible();
      await item.getByTestId("endpoint-toggle").click();
      await expect(item.getByTestId("endpoint-disabled-badge")).toHaveCount(0);
    });
    const item = page.locator(`[data-endpoint-id="${id}"]`);
    await test.step("set default, reopen it and obtain a real model response", async () => {
      await item.getByTestId("endpoint-make-default").click();
      await expect(item.getByTestId("endpoint-default-badge")).toBeVisible();
      await page.reload();
      await expect(item.getByTestId("endpoint-default-badge")).toBeVisible();
      expect(
        (await defaults(page)).find((e) => e.agent_kind === "codex")?.id,
      ).toBe(id);
      const created = await page.request.post("/api/conversations", {
        headers,
        data: { tags: { acpserver: "codex" } },
        timeout: 120_000,
      });
      expect(created.status()).toBe(201);
      const conversation = await created.json();
      cid = conversation.id;
      expect(conversation.agent.acp_model).toBe(original.default_model);
      await page.goto(`/conversations/${cid}`);
      const marker = "ENDPOINT" + runId();
      await submitAndRead(page, "Reply with exactly " + marker, marker);
    });
    await page.goto("/settings/admin-models");
    await page
      .locator(`[data-endpoint-id="${original.id}"]`)
      .getByTestId("endpoint-make-default")
      .click();
    await expect(
      page
        .locator(`[data-endpoint-id="${original.id}"]`)
        .getByTestId("endpoint-default-badge"),
    ).toBeVisible();
    await item.getByTestId("endpoint-delete").click();
    await page.getByTestId("cancel-button").click();
    await expect(item).toBeVisible();
    await item.getByTestId("endpoint-delete").click();
    await page.getByTestId("confirm-button").click();
    await expect(item).toHaveCount(0);
    id = undefined;
  } finally {
    if (cid)
      await expect(
        await page.request.delete(`/api/conversations/${cid}`, { headers }),
      ).toBeOK();
    if (id !== undefined) {
      if ((await defaults(page)).some((e) => e.id === id))
        await expect(
          await page.request.patch(`${endpoints}/${original.id}`, {
            headers,
            data: { is_default: true },
          }),
        ).toBeOK();
      await expect(
        await page.request.delete(`${endpoints}/${id}`, { headers }),
      ).toBeOK();
    }
  }
});

test("repair a failed sandbox build, select its image, and retire its profile", async ({
  page,
}) => {
  const auth = await login(page, "adminops");
  const headers = { "X-CSRF-Token": auth.csrfToken };
  const profiles = await (await page.request.get(sandboxes)).json();
  const original = profiles.find((p: { is_default: boolean }) => p.is_default);
  const name = "opsbox" + runId(),
    marker = "PROFILE" + runId();
  let id: number | undefined, cid: string | undefined, base: string;
  await page.goto("/settings/admin-sandbox");
  try {
    await page.getByTestId("sandbox-add").click();
    await page.getByTestId("sandbox-cancel").click();
    await page.getByTestId("sandbox-add").click();
    base = (await page.getByTestId("sandbox-dockerfile").inputValue()).trim();
    expect(base).toMatch(/^FROM \S+$/);
    await page.getByTestId("sandbox-name").fill(name);
    for (const [field, value] of [
      ["cpu", "1400"],
      ["memory", "1800"],
      ["pids", "490"],
    ]) {
      const input = page.getByTestId("sandbox-" + field);
      await input.fill("invalid");
      await page.getByTestId("sandbox-save").click();
      await expect(input).toHaveAttribute("aria-invalid", "true");
      await input.fill(value);
    }
    await page
      .getByTestId("sandbox-dockerfile")
      .fill(base + "\nRUN echo QA_EXPECTED_BUILD_FAILURE && exit 1\n");
    await page
      .getByTestId("sandbox-description")
      .fill("Isolated build regression");
    await page.getByTestId("sandbox-environment").fill("QA_PROFILE_TEST=1");
    await page.getByTestId("sandbox-file-add").click();
    await page.getByTestId("sandbox-file-remove-0").click();
    await page.getByTestId("sandbox-file-add").click();
    await page.getByTestId("sandbox-file-path-0").fill("proof.txt");
    await page.getByTestId("sandbox-file-content-0").fill(marker);
    const [response] = await Promise.all([
      page.waitForResponse(
        (r) => matches(r.url(), sandboxes) && r.request().method() === "POST",
      ),
      page.getByTestId("sandbox-save").click(),
    ]);
    expect(response.status()).toBe(201);
    const saved = await response.json();
    id = saved.id;
    expect(saved).toMatchObject({
      cpu_millicores: 1400,
      memory_mib: 1800,
      pids_limit: 490,
    });
    const item = page.locator(`[data-profile-id="${id}"]`);
    await test.step("build failure, readable log and correction", async () => {
      await item.getByTestId("sandbox-build").click();
      await expect(item).toHaveAttribute("data-status", "failed", {
        timeout: 90_000,
      });
      await item.getByTestId("sandbox-log-open").click();
      await expect(page.getByTestId("sandbox-log")).toContainText(
        "QA_EXPECTED_BUILD_FAILURE",
      );
      await page.getByTestId("sandbox-log-close").click();
      await item.getByTestId("sandbox-edit").click();
      await page
        .getByTestId("sandbox-dockerfile")
        .fill(base + "\nCOPY proof.txt /opt/qa-profile-proof.txt\n");
      await page.getByTestId("sandbox-save").click();
      await expect(page.getByTestId("sandbox-profile-editor")).toHaveCount(0);
      await item.getByTestId("sandbox-build").click();
      await expect(item).toHaveAttribute("data-status", "ready", {
        timeout: 120_000,
      });
      const detail = await page.request.get(`${sandboxes}/${id}`);
      await expect(detail).toBeOK();
      expect(await detail.json()).toMatchObject({
        id, name, build_status: "ready", dockerfile: expect.stringContaining("COPY proof.txt"),
      });
      await item.getByTestId("sandbox-make-default").click();
      await expect(item.getByTestId("sandbox-default-badge")).toBeVisible();
      await item.getByTestId("sandbox-unset-default").click();
      await expect(item.getByTestId("sandbox-default-badge")).toHaveCount(0);
      if (original)
        await page
          .locator(`[data-profile-id="${original.id}"]`)
          .getByTestId("sandbox-make-default")
          .click();
    });
    await test.step("launch from the homepage and read the image-only marker", async () => {
      await page.goto("/conversations");
      await page.getByTestId("new-chat-sandbox").selectOption(String(id));
      await page
        .getByTestId("chat-input")
        .fill(
          "Read /opt/qa-profile-proof.txt with a tool. Reply only with its contents.",
        );
      const [created] = await Promise.all([
        page.waitForResponse(
          (r) =>
            matches(r.url(), "/api/conversations") &&
            r.request().method() === "POST",
          { timeout: 120_000 },
        ),
        page.getByTestId("submit-button").click(),
      ]);
      expect(created.status()).toBe(201);
      const conversationId: string = (await created.json()).id;
      cid = conversationId;
      const limits = execFileSync("docker", ["inspect", "--format",
        "{{.HostConfig.NanoCpus}} {{.HostConfig.Memory}} {{.HostConfig.PidsLimit}}",
        sandboxContainerId(conversationId)], { encoding: "utf8" }).trim().split(" ").map(Number);
      expect(limits).toEqual([1400 * 1_000_000, 1800 * 1024 * 1024, 490]);
      await expect(
        page
          .getByTestId("agent-message")
          .filter({ hasText: marker })
          .last()
          .getByTestId("read-aloud"),
      ).toBeVisible({ timeout: 120_000 });
    });
    await page.goto("/settings/admin-sandbox");
    const remove = async (status: number) => {
      await item.getByTestId("sandbox-delete").click();
      const [r] = await Promise.all([
        page.waitForResponse(
          (r) =>
            matches(r.url(), `${sandboxes}/${id}`) &&
            r.request().method() === "DELETE",
        ),
        page.getByTestId("confirm-button").click(),
      ]);
      expect(r.status()).toBe(status);
    };
    await remove(409);
    await expect(item).toBeVisible();
    await expect(
      await page.request.delete(`/api/conversations/${cid}`, { headers }),
    ).toBeOK();
    cid = undefined;
    await remove(204);
    await expect(item).toHaveCount(0);
    id = undefined;
  } finally {
    if (cid)
      await expect(
        await page.request.delete(`/api/conversations/${cid}`, { headers }),
      ).toBeOK();
    if (id !== undefined) {
      if (original)
        await expect(
          await page.request.patch(`${sandboxes}/${original.id}`, {
            headers,
            data: { is_default: true },
          }),
        ).toBeOK();
      await expect(
        await page.request.delete(`${sandboxes}/${id}`, { headers }),
      ).toBeOK();
    }
  }
});

test("personal model settings and the memory switch are applied to newly created agents", async ({
  page,
  browser,
  baseURL,
}) => {
  const admin = await browser.newContext({ baseURL });
  let available: Endpoint[];
  try {
    const a = await admin.newPage();
    await login(a, "adminops");
    available = await defaults(a);
  } finally {
    await admin.close();
  }
  const user = await login(page, "authuser");
  const headers = { "X-CSRF-Token": user.csrfToken };
  await page.goto("/settings/agent-context");
  const memory = page.getByTestId("sdk-settings-agent_context.load_memory");
  await expect(memory).toBeAttached();
  const previous = await memory.isChecked();
  async function saveMemory(enabled: boolean) {
    await page.goto("/settings/agent-context");
    await expect(memory).toBeAttached();
    if ((await memory.isChecked()) !== enabled) {
      await memory.locator("..").click();
      const [response] = await Promise.all([
        page.waitForResponse(
          (r) =>
            matches(r.url(), "/api/settings") &&
            r.request().method() === "PATCH",
        ),
        page.getByTestId("save-button").click(),
      ]);
      expect(response.status()).toBe(200);
    }
    await page.reload();
    await expect(memory).toBeChecked({ checked: enabled });
    const settings = await (await page.request.get("/api/settings")).json();
    expect(settings.agent_settings.agent_context.load_memory).toBe(enabled);
  }
  try {
    for (const [index, kind] of (["codex", "claude-code"] as const).entries()) {
      const endpoint = available.find((e) => e.agent_kind === kind);
      if (!endpoint?.base_url || !endpoint.default_model)
        throw new Error(`QA needs a working ${kind} default endpoint.`);
      const key = credential(kind);
      const enabled = index === 0;
      await saveMemory(enabled);
      await page.goto("/settings/llm");
      const source = page.getByTestId(`model-source-${kind}`);
      await expect(source).toHaveAttribute("data-source", "default");
      let cid: string | undefined, projectId: number | undefined;
      try {
        await page.getByTestId(`model-key-${kind}`).fill(key);
        await page
          .getByTestId(`model-endpoint-${kind}`)
          .fill(endpoint.base_url);
        await page
          .getByTestId(`model-name-${kind}`)
          .fill(endpoint.default_model);
        await page.getByTestId(`model-save-${kind}`).click();
        await expect(source).toHaveAttribute("data-source", "personal");
        await page.reload();
        await expect(source).toHaveAttribute("data-source", "personal");
        await expect(page.getByTestId(`model-endpoint-${kind}`)).toHaveValue(
          endpoint.base_url,
        );
        await expect(page.getByTestId(`model-key-${kind}`)).toHaveValue("");
        if (enabled) {
          const project = await page.request.post("/api/v1/projects", {
            headers,
            data: { name: "ops-memory-" + runId(), visibility: "private" },
          });
          expect(project.status()).toBe(201);
          projectId = (await project.json()).id;
        }
        const started = await page.request.post("/api/conversations", {
          headers,
          timeout: 120_000,
          data: { tags: { acpserver: kind }, project_id: projectId },
        });
        expect(started.status()).toBe(201);
        const info = await started.json();
        cid = info.id;
        expect(info.agent.acp_model).toBe(endpoint.default_model);
        const runtime = await page.request.get(`/api/conversations/${cid}`);
        await expect(runtime).toBeOK();
        expect(
          (await runtime.json()).agent.agent_context?.load_memory ?? false,
        ).toBe(enabled);
        await page.goto(`/conversations/${cid}`);
        const marker = "PERSONAL" + runId();
        await submitAndRead(page, "Reply with exactly " + marker, marker);
        if (projectId) {
          await expect(
            await page.request.post(
              `/api/conversations/${cid}/file/upload?path=%2Fworkspace%2F.nexus%2Fmemory%2Freview.md`,
              {
                headers,
                multipart: {
                  file: {
                    name: "review.md",
                    mimeType: "text/markdown",
                    buffer: Buffer.from(marker),
                  },
                },
              },
            ),
          ).toBeOK();
          await page.goto(`/projects/${projectId}`);
          await page.getByTestId("memory-file-review.md").click();
          await expect(page.getByTestId("memory-content")).toHaveText(marker);
        }
      } finally {
        if (cid)
          await expect(
            await page.request.delete(`/api/conversations/${cid}`, { headers }),
          ).toBeOK();
        if (projectId)
          await expect(
            await page.request.delete(`/api/v1/projects/${projectId}`, {
              headers,
            }),
          ).toBeOK();
        await page.goto("/settings/llm");
        await expect(source).toBeVisible();
        if ((await source.getAttribute("data-source")) === "personal") {
          await page.getByTestId(`model-remove-${kind}`).click();
          await page.getByTestId("cancel-button").click();
          await expect(source).toHaveAttribute("data-source", "personal");
          await page.getByTestId(`model-remove-${kind}`).click();
          await page.getByTestId("confirm-button").click();
          await expect(source).toHaveAttribute("data-source", "default");
        }
      }
    }
  } finally {
    await saveMemory(previous);
  }
});
