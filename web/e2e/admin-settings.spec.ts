import { randomUUID } from "node:crypto";
import { execFileSync } from "node:child_process";
import type { Page } from "@playwright/test";
import type { Provider, Route } from "../src/api/model-routing";
import {
  capturePlatformEvidence,
  expect,
  label,
  login,
  runtimeExecutor,
  sandboxContainerId,
  test,
} from "./fixtures";

type Kind = "claude-code" | "codex";
const providers = "/api/model-providers";
const routes = "/api/model-routes";
test.use({ trace: "off" });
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

async function activeTemplate(admin: Page) {
  const [p, r, policy] = await Promise.all([
    admin.request.get(providers + "?scope=global"),
    admin.request.get(routes + "?scope=global"),
    admin.request.get("/api/execution-policy"),
  ]);
  for (const response of [p, r, policy]) await expect(response).toBeOK();
  const route: Route = (await r.json()).items.find(
    (item: Route) => item.active,
  );
  if (!route)
    throw new Error(
      "Seed a verified platform route on the isolated QA deployment.",
    );
  const provider: Provider = (await p.json()).find(
    (item: Provider) => item.id === route.provider_id,
  );
  return { route, provider, kind: (await policy.json()).executor_id as Kind };
}

async function createProvider(
  page: Page,
  source: Awaited<ReturnType<typeof activeTemplate>>,
  name: string,
) {
  await page.getByRole("button", { name: label("MODEL$ADD_PROVIDER") }).click();
  const form = page
    .locator("form")
    .filter({ has: page.locator('input[name="api_key"]') });
  await form.locator('[name="name"]').fill(name);
  await form
    .locator('[name="protocol"]')
    .selectOption(source.provider.protocol);
  await form.locator('[name="url"]').fill(source.provider.base_url);
  const key = credential(source.kind);
  await form.locator('[name="api_key"]').fill(key);
  const [saved] = await Promise.all([
    page.waitForResponse(
      (r) => matches(r.url(), providers) && r.request().method() === "POST",
    ),
    form.getByRole("button", { name: label("MODEL$SAVE") }).click(),
  ]);
  expect(saved.status()).toBe(201);
  expect((await saved.text()).includes(key)).toBe(false);
  return (await saved.json()) as Provider;
}

async function addAndProbe(page: Page, provider: Provider, model: string) {
  const card = page.locator(`[data-provider-id="${provider.id}"]`);
  await card.locator('[name="model"]').fill(model);
  const [made] = await Promise.all([
    page.waitForResponse(
      (r) => matches(r.url(), routes) && r.request().method() === "POST",
    ),
    card.getByRole("button", { name: label("MODEL$SAVE") }).click(),
  ]);
  expect(made.status()).toBe(201);
  const route: Route = await made.json();
  const row = card.locator(`[data-model-route-id="${route.id}"]`);
  await expect(
    row.getByRole("button", { name: label("MODEL$ACTIVATE") }),
  ).toBeDisabled();
  const [checked] = await Promise.all([
    page.waitForResponse(
      (r) => matches(r.url(), `${routes}/${route.id}/probe`),
      { timeout: 190_000 },
    ),
    row.getByRole("button", { name: label("MODEL$TEST") }).click(),
  ]);
  expect(checked.status()).toBe(200);
  return { route: (await checked.json()) as Route, row };
}

async function removeProvider(
  page: Page,
  id: number,
  headers: Record<string, string>,
  scope: "personal" | "global",
) {
  const list: Provider[] = await (
    await page.request.get(providers + "?scope=" + scope)
  ).json();
  const owned = list.find((item) => item.id === id);
  if (owned)
    await expect(
      await page.request.delete(
        `${providers}/${id}?expected_revision=${owned.revision}`,
        { headers },
      ),
    ).toBeOK();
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

test("rescan installed executors, validate a route and switch the default from the administrator page", async ({
  page,
  browser,
  baseURL,
}) => {
  const { csrfToken } = await login(page, "adminops");
  const headers = { "X-CSRF-Token": csrfToken };
  const original = await activeTemplate(page);
  const alternate = original.kind === "codex" ? "claude-code" : "codex";
  const policyUrl = "/api/execution-policy";
  const policy = async () => (await page.request.get(policyUrl)).json();
  const context = await browser.newContext({ baseURL });
  const member = await context.newPage();
  let memberHeaders: typeof headers | undefined;
  let cid: string | undefined;
  try {
    await page.goto("/manage/executors");
    const section = page.getByTestId("executor-settings");
    const [scan] = await Promise.all([
      page.waitForResponse((response) =>
        matches(response.url(), "/api/executors/rescan"),
      ),
      section.getByTestId("executor-rescan").click(),
    ]);
    expect(scan.status()).toBe(200);
    expect(await scan.json()).toEqual(
      expect.arrayContaining(
        ["claude-code", "codex"].map((id) =>
          expect.objectContaining({ id, installed: true }),
        ),
      ),
    );
    await expect(section.getByRole("status")).toContainText(
      /镜像扫描完成于|Image scanned at/,
    );
    await capturePlatformEvidence(page, "executors-image-rescanned", {
      status: scan.status(),
    });
    const card = section.getByTestId(`executor-${alternate}`);
    const { items: candidates } = (await (
      await page.request.get(routes + "?scope=global")
    ).json()) as { items: Route[] };
    const candidate = candidates.find(
      (route) => route.tested_executor === alternate && route.verified,
    );
    expect(candidate).toBeDefined();
    await card.getByRole("button", { expanded: false }).click();
    await card.getByRole("combobox").selectOption(String(candidate!.id));
    const [validated] = await Promise.all([
      page.waitForResponse(
        (response) =>
          matches(response.url(), `${routes}/${candidate!.id}/probe`),
        { timeout: 190_000 },
      ),
      card.getByRole("button", { name: label("MODEL$TEST") }).click(),
    ]);
    expect(validated.status()).toBe(200);
    expect(await validated.json()).toMatchObject({
      id: candidate!.id,
      verified: true,
      tested_executor: alternate,
    });
    await expect(card.getByRole("status")).toHaveText(label("MODEL$VERIFIED"));
    expect((await policy()).executor_id).toBe(original.kind);
    await capturePlatformEvidence(page, "executors-selected-route-verified", {
      executor: alternate,
      route: candidate!.id,
    });
    const activate = card.getByRole("button", { name: label("MODEL$ACTIVATE") });
    const [activated] = await Promise.all([
      page.waitForResponse(
        (response) =>
          matches(response.url(), policyUrl) &&
          response.request().method() === "PUT",
      ),
      activate.click(),
    ]);
    expect(activated.status()).toBe(200);
    await expect.poll(policy).toMatchObject({
      executor_id: alternate,
      active_route_id: candidate!.id,
    });
    await expect(activate).toBeDisabled();
    await capturePlatformEvidence(page, "executors-default-switched", {
      executor: alternate,
      route: candidate!.id,
    });

    memberHeaders = { "X-CSRF-Token": (await login(member, "voice")).csrfToken };
    await member.goto("/manage/executors");
    await expect(member).toHaveURL(/\/conversations$/);
    await expect(member.getByTestId("executor-settings")).toHaveCount(0);
    expect((await member.request.get(policyUrl)).status()).toBe(403);
    await member
      .getByTestId("chat-input")
      .fill("Reply with exactly EXECUTOR_SWITCH_OK.");
    const [created] = await Promise.all([
      member.waitForResponse(
        (response) =>
          matches(response.url(), "/api/conversations") &&
          response.request().method() === "POST",
        { timeout: 120_000 },
      ),
      member.getByTestId("submit-button").click(),
    ]);
    expect(created.status()).toBe(201);
    cid = (await created.json()).id;
    expect(runtimeExecutor(cid!)).toBe(alternate);
    await expect(
      member
        .getByTestId("agent-message")
        .filter({ hasText: "EXECUTOR_SWITCH_OK" })
        .last()
        .getByTestId("read-aloud"),
    ).toBeVisible({ timeout: 120_000 });
    await capturePlatformEvidence(member, "executors-member-uses-default", {
      executor: alternate,
      conversationId: cid,
    });
  } finally {
    try {
      if (cid && memberHeaders)
        await expect(
          await member.request.delete(`/api/conversations/${cid}`, {
            headers: memberHeaders,
          }),
        ).toBeOK();
    } finally {
      await context.close();
      const current = await policy();
      if (current.executor_id !== original.kind) {
        await expect(
          await page.request.put(policyUrl, {
            headers,
            data: {
              executor_id: original.kind,
              route_id: original.route.id,
              expected_revision: current.revision,
            },
          }),
        ).toBeOK();
        await expect.poll(policy).toMatchObject({
          executor_id: original.kind,
          active_route_id: original.route.id,
        });
      }
    }
  }
});

test("activate a tested platform route, run a conversation, and restore the original", async ({
  page,
}) => {
  test.setTimeout(600_000);
  const { csrfToken } = await login(page, "adminops");
  const headers = { "X-CSRF-Token": csrfToken };
  const original = await activeTemplate(page);
  let created: Provider | undefined,
    routeId: number | undefined,
    cid: string | undefined;
  try {
    await page.goto("/manage/models");
    created = await createProvider(page, original, `ops-${runId()}`);
    const card = page.locator(`[data-provider-id="${created.id}"]`);
    const catalogButton = card.getByRole("button", {
      name: label("MODEL$CATALOG"),
    });
    const [catalog] = await Promise.all([
      page.waitForResponse(
        (r) => matches(r.url(), `${providers}/${created!.id}/catalog`),
        { timeout: 190_000 },
      ),
      catalogButton.click(),
    ]);
    expect(catalog.status()).toBe(200);
    const { models } = (await catalog.json()) as { models: string[] };
    expect(models).toContain(original.route.model);
    await expect(card.locator("#provider-models > option")).toHaveText(models);
    await capturePlatformEvidence(page, "platform-model-catalog", {
      availableModels: models.length,
    });

    const modelForm = card.locator("form").filter({
      has: page.locator('input[name="model"]'),
    });
    await modelForm.locator('[name="model"]').fill(`${original.route.model}-qa`);
    const [routeResponse] = await Promise.all([
      page.waitForResponse(
        (r) => matches(r.url(), routes) && r.request().method() === "POST",
      ),
      modelForm.getByRole("button", { name: label("MODEL$SAVE") }).click(),
    ]);
    expect(routeResponse.status()).toBe(201);
    routeId = ((await routeResponse.json()) as Route).id;
    const row = card.locator(`[data-model-route-id="${routeId}"]`);
    const providerEdit = card
      .locator("header")
      .getByRole("button", { name: label("MODEL$EDIT") });
    await providerEdit.click();
    const providerForm = page.locator("form").filter({
      has: page.locator('input[name="api_key"]'),
    });
    await expect(providerForm.locator('[name="api_key"]')).toHaveValue("");
    const newName = `${created.name} renamed`;
    await providerForm.locator('[name="name"]').fill(newName);
    await providerForm
      .getByRole("button", { name: label("MODEL$CANCEL") })
      .click();
    await expect(card.getByRole("heading", { name: created.name })).toBeVisible();
    await providerEdit.click();
    await providerForm.locator('[name="name"]').fill(newName);
    const [updated] = await Promise.all([
      page.waitForResponse(
        (r) =>
          matches(r.url(), `${providers}/${created!.id}`) &&
          r.request().method() === "PUT",
      ),
      providerForm.getByRole("button", { name: label("MODEL$SAVE") }).click(),
    ]);
    expect(updated.status()).toBe(200);
    expect(await updated.json()).toMatchObject({
      name: newName,
      has_api_key: true,
    });
    await expect(card.getByRole("heading", { name: newName })).toBeVisible();

    await row.getByRole("button", { name: label("MODEL$EDIT") }).click();
    await modelForm.locator('[name="model"]').fill(original.route.model);
    const [changed] = await Promise.all([
      page.waitForResponse(
        (r) =>
          matches(r.url(), `${routes}/${routeId}`) &&
          r.request().method() === "PUT",
      ),
      modelForm.getByRole("button", { name: label("MODEL$SAVE") }).click(),
    ]);
    expect(changed.status()).toBe(200);
    expect(await changed.json()).toMatchObject({
      model: original.route.model,
      verified: false,
    });
    await expect(row.getByText(original.route.model, { exact: true })).toBeVisible();
    await expect(
      row.getByRole("button", { name: label("MODEL$ACTIVATE") }),
    ).toBeDisabled();
    await capturePlatformEvidence(page, "platform-edited-model-awaits-validation", {
      route: routeId,
    });
    const [checked] = await Promise.all([
      page.waitForResponse(
        (r) => matches(r.url(), `${routes}/${routeId}/probe`),
        { timeout: 190_000 },
      ),
      row.getByRole("button", { name: label("MODEL$TEST") }).click(),
    ]);
    expect(checked.status()).toBe(200);
    await row.getByRole("button", { name: label("MODEL$ACTIVATE") }).click();
    await expect(
      row.getByRole("button", { name: label("MODEL$DEACTIVATE") }),
    ).toBeVisible();
    const started = await page.request.post("/api/conversations", {
      headers,
      data: {},
      timeout: 150_000,
    });
    expect(started.status()).toBe(201);
    const chat = await started.json();
    cid = chat.id;
    expect(chat).not.toHaveProperty("agent");
    await page.goto(`/conversations/${cid}`);
    const marker = "PLATFORM" + runId();
    await submitAndRead(page, "Reply with exactly " + marker, marker);
    await capturePlatformEvidence(page, "platform-model-conversation", {
      conversationId: cid,
    });
    await page.goto("/manage/models");
    const providerRemove = card
      .locator("header")
      .getByRole("button", { name: label("MODEL$REMOVE") });
    await providerRemove.click();
    await expect(page.getByTestId("confirmation-modal")).toBeVisible();
    await page.getByTestId("cancel-button").click();
    await expect(card).toBeVisible();
    const [deactivated] = await Promise.all([
      page.waitForResponse(
        (r) => matches(r.url(), `${routes}/${routeId}/deactivate`),
      ),
      row.getByRole("button", { name: label("MODEL$DEACTIVATE") }).click(),
    ]);
    expect(deactivated.status()).toBe(204);
    await page
      .getByRole("group", { name: label("MODEL$PROVIDERS") })
      .getByRole("button", { name: newName, exact: true })
      .click();
    await expect(
      row.getByRole("button", { name: label("MODEL$DEACTIVATE") }),
    ).toHaveCount(0);
    await capturePlatformEvidence(page, "platform-model-deactivated", {
      route: routeId,
    });
    const removeFromPage = async (button: typeof providerRemove, path: string) => {
      await button.click();
      const [removed] = await Promise.all([
        page.waitForResponse(
          (r) => matches(r.url(), path) && r.request().method() === "DELETE",
        ),
        page.getByTestId("confirm-button").click(),
      ]);
      expect(removed.status()).toBe(204);
    };
    await removeFromPage(
      row.getByRole("button", { name: label("MODEL$REMOVE") }),
      `${routes}/${routeId}`,
    );
    await expect(row).toHaveCount(0);
    await removeFromPage(providerRemove, `${providers}/${created.id}`);
    await expect(card).toHaveCount(0);
  } finally {
    if (cid)
      await expect(
        await page.request.delete(`/api/conversations/${cid}`, { headers }),
      ).toBeOK();
    const state = await (
      await page.request.get(routes + "?scope=global")
    ).json();
    if (!state.items.some((r: Route) => r.id === original.route.id && r.active)) {
      const path = `${routes}/${original.route.id}`;
      await expect(
        await page.request.post(path + "/probe", {
          headers,
          data: { expected_revision: original.route.revision },
          timeout: 190_000,
        }),
      ).toBeOK();
      await expect(
        await page.request.post(path + "/activate", {
          headers,
          data: {
            expected_revision: original.route.revision,
            expected_policy_revision: state.policy_revision,
          },
        }),
      ).toBeOK();
    }
    if (created) await removeProvider(page, created.id, headers, "global");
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
  await page.goto("/manage/sandbox");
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
        id,
        name,
        build_status: "ready",
        dockerfile: expect.stringContaining("COPY proof.txt"),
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
      const limits = execFileSync(
        "docker",
        [
          "inspect",
          "--format",
          "{{.HostConfig.NanoCpus}} {{.HostConfig.Memory}} {{.HostConfig.PidsLimit}}",
          sandboxContainerId(conversationId),
        ],
        { encoding: "utf8" },
      )
        .trim()
        .split(" ")
        .map(Number);
      expect(limits).toEqual([1400 * 1_000_000, 1800 * 1024 * 1024, 490]);
      await expect(
        page
          .getByTestId("agent-message")
          .filter({ hasText: marker })
          .last()
          .getByTestId("read-aloud"),
      ).toBeVisible({ timeout: 120_000 });
    });
    await page.goto("/manage/sandbox");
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

test("personal models use an explicitly activated route and explicitly restore platform billing", async ({
  page,
  browser,
  baseURL,
}) => {
  test.setTimeout(480_000);
  const admin = await browser.newContext({ baseURL });
  const adminPage = await admin.newPage();
  let template: Awaited<ReturnType<typeof activeTemplate>>;
  try {
    await login(adminPage, "adminops");
    template = await activeTemplate(adminPage);
  } finally {
    await admin.close();
  }
  const { csrfToken } = await login(page, "authuser");
  const headers = { "X-CSRF-Token": csrfToken };
  const effective = async () =>
    (await page.request.get(routes + "/effective")).json();
  expect(
    (await effective()).source,
    "Use an isolated account without an active personal route",
  ).toBe("global");
  let created: Provider | undefined,
    routeId: number | undefined,
    cid: string | undefined;
  const memoryBefore = (await (await page.request.get("/api/settings")).json())
    .agent_settings.agent_context.load_memory;
  try {
    await page.goto("/settings/agent-context");
    const toggle = page.getByTestId("sdk-settings-agent_context.load_memory");
    await toggle.locator("..").click();
    await page.getByTestId("save-button").click();
    await expect
      .poll(
        async () =>
          (await (await page.request.get("/api/settings")).json())
            .agent_settings.agent_context.load_memory,
      )
      .toBe(!memoryBefore);
    await page.goto("/settings/llm");
    created = await createProvider(page, template, `personal-${runId()}`);
    const { route, row } = await addAndProbe(
      page,
      created,
      template.route.model,
    );
    routeId = route.id;
    await row.getByRole("button", { name: label("MODEL$ACTIVATE") }).click();
    await expect.poll(async () => (await effective()).source).toBe("personal");
    const start = await page.request.post("/api/conversations", {
      headers,
      data: {},
      timeout: 150_000,
    });
    expect(start.status()).toBe(201);
    cid = (await start.json()).id;
    await page.goto(`/conversations/${cid}`);
    const marker = "PERSONAL" + runId();
    await submitAndRead(page, "Reply with exactly " + marker, marker);
    await page.goto("/settings/llm");
    await row.getByRole("button", { name: label("MODEL$USE_GLOBAL") }).click();
    await expect.poll(async () => (await effective()).source).toBe("global");
  } finally {
    if (cid)
      await expect(
        await page.request.delete(`/api/conversations/${cid}`, { headers }),
      ).toBeOK();
    if (created) {
      const state = await (
        await page.request.get(routes + "?scope=personal")
      ).json();
      const active = state.items.find(
        (r: Route) => r.id === routeId && r.active,
      );
      if (active)
        await expect(
          await page.request.post(`${routes}/${active.id}/deactivate`, {
            headers,
            data: {
              expected_revision: active.revision,
              expected_policy_revision: state.policy_revision,
            },
          }),
        ).toBeOK();
      await removeProvider(page, created.id, headers, "personal");
    }
    await expect(
      await page.request.patch("/api/settings", {
        headers,
        data: {
          agent_settings_diff: { agent_context: { load_memory: memoryBefore } },
        },
      }),
    ).toBeOK();
  }
});
