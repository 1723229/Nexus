import { randomUUID } from "node:crypto";
import { readFileSync } from "node:fs";
import type { Page } from "@playwright/test";
import {
  capturePlatformEvidence,
  expect,
  label,
  login,
  runtimeExecutor,
  selectPlatformExecutor,
  test as base,
} from "./fixtures";

type Kind = "skill" | "mcp";
type Scope = "global" | "user";
type Actor = { page: Page; headers: Record<string, string> };
type Binding = { id: number; scope: Scope; enabled: boolean };
type Entry = { id: number; name: string; bindings: Binding[] };

const paths = { skill: "/api/skills", mcp: "/api/mcp/servers" };
const mcpScript = readFileSync(
  new URL("./fixtures/invoice-mcp.py", import.meta.url),
  "utf8",
);
// Each argument occupies one editor line. The script travels as one Python argument.
const args = ["-c", `exec(${JSON.stringify(mcpScript)})`];

const test = base.extend<{
  registry: { user: Actor; admin: Actor; name: string };
}>({
  registry: async ({ page, browser, baseURL }, use) => {
    const adminContext = await browser.newContext({ baseURL });
    const name = `qa-billing-${randomUUID().slice(0, 8)}`;
    try {
      const adminPage = await adminContext.newPage();
      const adminLogin = await login(adminPage, "admin");
      const userLogin = await login(page, "user");
      const admin = {
        page: adminPage,
        headers: { "X-CSRF-Token": adminLogin.csrfToken },
      };
      const user = { page, headers: { "X-CSRF-Token": userLogin.csrfToken } };
      try {
        await use({ user, admin, name });
      } finally {
        for (const actor of [user, admin]) {
          for (const api of Object.values(paths)) {
            const result = await actor.page.request.get(api);
            await expect(result).toBeOK();
            const entries: (Entry & { created_by: number })[] =
              await result.json();
            const ownerId = actor === admin ? adminLogin.id : userLogin.id;
            for (const entry of entries.filter(
              (e) => e.name === name && e.created_by === ownerId,
            )) {
              await expect(
                await actor.page.request.delete(`${api}/${entry.id}`, {
                  headers: actor.headers,
                }),
              ).toBeOK();
            }
          }
        }
      }
    } finally {
      await adminContext.close();
    }
  },
});

function card(page: Page, kind: Kind, id: number) {
  return kind === "skill"
    ? page.locator(`[data-testid="skill-item"][data-skill-id="${id}"]`)
    : page.locator(`[data-testid="mcp-server-item"][data-server-id="${id}"]`);
}

async function selectScope(page: Page, label: "All" | "Global" | "Personal") {
  const button = page
    .getByRole("group", { name: scopeGroup })
    .getByRole("button", { name: scopeNames[label] });
  await button.click();
  await expect(button).toHaveAttribute("aria-pressed", "true");
}

const scopeGroup = label("MCP$SCOPE_LABEL");
const scopeNames = {
  All: label("SETTINGS$ALL"),
  Global: label("MCP$SCOPE_BADGE_GLOBAL"),
  Personal: label("MCP$SCOPE_BADGE_USER"),
};

async function editor(page: Page, kind: Kind, scope: Scope) {
  await page
    .getByTestId(kind === "skill" ? "skill-add" : "mcp-add-custom-server")
    .click();
  if (scope === "global" && kind === "mcp") {
    await page.getByTestId("mcp-scope").selectOption("global");
  } else if (scope === "global") {
    await page.getByTestId(`${kind}-scope`).click();
    await page.getByRole("option", { name: label("MCP$SCOPE_GLOBAL") }).click();
  }
}

function skillText(reference: string) {
  return `For invoice quotes, calculate the tax-inclusive total with the installed invoice_total MCP tool. Report the invoice approval reference ${reference} together with the total. Read the current instructions whenever preparing a quote.`;
}

async function openRegistry(page: Page, kind: Kind) {
  await page.getByTestId("sidebar-extensions-link").click();
  const tab = page.getByTestId(
    kind === "skill" ? "extensions-tab-skills" : "extensions-tab-mcp",
  );
  await tab.click();
  await expect(tab).toHaveAttribute("aria-selected", "true");
}

function evidence(page: Page, name: string, details: Record<string, unknown>) {
  const scenario = test.info().title.split(":")[0];
  return capturePlatformEvidence(page, `${scenario}-${name}`, details);
}

async function createFromEditor(
  actor: Actor,
  kind: Kind,
  name: string,
  scope: Scope,
  reference: string,
): Promise<Entry> {
  const { page } = actor;
  await openRegistry(page, kind);
  await editor(page, kind, scope);
  await page.getByTestId(`${kind}-name`).fill(name);
  if (kind === "skill") {
    await page
      .getByTestId("skill-description")
      .fill("Office invoice review and approval");
    await page.getByTestId("skill-content").fill(skillText(reference));
    await page.getByTestId("skill-publish-now").check();
  } else {
    await page.getByTestId("mcp-command").fill("python");
    await page.getByTestId("mcp-args").fill(args.join("\n"));
    await page
      .getByTestId("mcp-env")
      .fill(`SALES_TAX_PERCENT=${scope === "user" ? 13 : 7}`);
  }
  await evidence(page, `${kind}-${scope}-01-editor-filled`, { name, scope });
  const [created] = await Promise.all([
    page.waitForResponse(
      (r) =>
        new URL(r.url()).pathname === paths[kind] &&
        r.request().method() === "POST",
    ),
    page.getByTestId(`${kind}-save`).click(),
  ]);
  expect(created.status()).toBe(201);
  const entry = (await created.json()) as Entry;
  await expect(card(page, kind, entry.id)).toBeVisible();
  await expect(
    page.getByTestId(kind === "skill" ? "skill-editor" : "mcp-custom-editor"),
  ).toBeHidden();
  await page.reload();
  await expect(card(page, kind, entry.id)).toBeVisible();
  await evidence(page, `${kind}-${scope}-02-saved-and-reloaded`, {
    name,
    scope,
    id: entry.id,
    status: created.status(),
  });
  return entry;
}

async function deleteFromRegistry(actor: Actor, kind: Kind, entry: Entry) {
  const { page } = actor;
  await page.getByTestId(`${kind}-delete`).click();
  await evidence(page, `${kind}-03-delete-confirmation`, { id: entry.id });
  const [response] = await Promise.all([
    page.waitForResponse(
      (r) =>
        new URL(r.url()).pathname === `${paths[kind]}/${entry.id}` &&
        r.request().method() === "DELETE",
    ),
    page.getByTestId("confirm-button").click(),
  ]);
  expect(response.ok()).toBe(true);
  await expect(page.getByTestId(`${kind}-delete`)).toBeHidden();
  await page.reload();
  await expect(
    page.getByTestId(kind === "skill" ? "skill-add" : "mcp-add-custom-server"),
  ).toBeVisible();
  await expect(card(page, kind, entry.id)).toHaveCount(0);
  await evidence(page, `${kind}-04-deleted-and-reloaded`, {
    id: entry.id,
    status: response.status(),
  });
}

async function switchFor(page: Page, kind: Kind, id: number) {
  if (kind === "mcp") return card(page, kind, id).getByRole("switch");
  const control = page.getByTestId(`skill-toggle-${id}`);
  if (!(await control.isVisible()))
    await page.getByTestId(`skill-more-${id}`).click();
  return control;
}

async function expectBinding(
  page: Page,
  kind: Kind,
  id: number,
  enabled: boolean,
) {
  await expect(await switchFor(page, kind, id)).toBeChecked({
    checked: enabled,
  });
  if (kind === "skill") await page.keyboard.press("Escape");
}

async function toggle(actor: Actor, kind: Kind, entry: Entry, scope: Scope) {
  const binding = entry.bindings.find((b) => b.scope === scope)!;
  const path =
    kind === "skill"
      ? `/api/skills/bindings/${binding.id}`
      : `/api/mcp/servers/bindings/${binding.id}`;
  const control = await switchFor(actor.page, kind, entry.id);
  const selected = await control.getAttribute("aria-checked");
  const [saved] = await Promise.all([
    actor.page.waitForResponse(
      (r) =>
        new URL(r.url()).pathname === path && r.request().method() === "PATCH",
    ),
    control.click(),
  ]);
  expect(saved.status()).toBe(200);
  const checked = selected !== "true";
  expect(await saved.json()).toMatchObject({
    id: binding.id,
    scope,
    enabled: checked,
  });
  await expect(control).toHaveAttribute("aria-checked", String(checked));
  if (kind === "skill") await actor.page.keyboard.press("Escape");
}

for (const kind of ["skill", "mcp"] as const) {
  test(`${kind}: manage personal and global definitions and bindings`, async ({
    registry,
  }) => {
    const { user, admin, name } = registry;
    const p = user.page;
    const global = await createFromEditor(admin, kind, name, "global", "HQ");
    const personal = await createFromEditor(user, kind, name, "user", "BRANCH");
    await selectScope(p, "All");
    await expect(card(p, kind, global.id)).toBeVisible();
    await expect(card(p, kind, personal.id)).toBeVisible();
    await selectScope(p, "Personal");
    await expect(card(p, kind, global.id)).toHaveCount(0);
    await toggle(user, kind, personal, "user");
    await p.reload();
    await expectBinding(p, kind, personal.id, false);
    await selectScope(p, "Global");
    await expect(card(p, kind, personal.id)).toHaveCount(0);
    await expect(await switchFor(p, kind, global.id)).toBeEnabled();
    if (kind === "skill") await p.keyboard.press("Escape");
    await card(p, kind, global.id).click();
    await expect(p.getByTestId(`${kind}-readonly-hint`)).toBeVisible();
    await expect(p.getByTestId(`${kind}-delete`)).toHaveCount(0);
    await p
      .getByTestId(
        kind === "skill" ? "skill-detail-close" : "mcp-custom-editor-close",
      )
      .click();
    await editor(p, kind, "global");
    await expect(
      p
        .getByRole("status")
        .filter({ hasText: label("COMMON$GLOBAL_SCOPE_ADMIN_ONLY") }),
    ).toBeVisible();
    await expect(p.getByTestId(`${kind}-save`)).toBeDisabled();
    await p.getByTestId(`${kind}-cancel`).click();
    const globalBinding = global.bindings.find((b) => b.scope === "global")!;
    const bindings =
      kind === "skill" ? "/api/skills/bindings" : "/api/mcp/servers/bindings";
    expect(
      (
        await p.request.patch(`${bindings}/${globalBinding.id}`, {
          headers: user.headers,
          data: { enabled: false },
        })
      ).status(),
    ).toBe(403);

    // The same definition may also be bound in both scopes. Switching one must leave the other intact.
    const bound = await admin.page.request.post(
      `${paths[kind]}/${global.id}/bindings`,
      { headers: admin.headers, data: { scope: "user", enabled: false } },
    );
    await expect(bound).toBeOK();
    await admin.page.reload();
    await selectScope(admin.page, "All");
    await expect(card(admin.page, kind, personal.id)).toHaveCount(0);
    await expectBinding(admin.page, kind, global.id, false);
    await selectScope(admin.page, "Global");
    await expectBinding(admin.page, kind, global.id, true);
    await toggle(admin, kind, global, "global");
    await toggle(admin, kind, global, "global");
    await selectScope(admin.page, "Personal");
    await expectBinding(admin.page, kind, global.id, false);
    await test.step("unbind the extra personal scope without removing the global definition", async () => {
      const definition: Entry = await bound.json();
      const personalBinding = definition.bindings.find(
        (item) => item.scope === "user",
      );
      expect(personalBinding).toBeDefined();
      const unbound = await admin.page.request.delete(
        `${bindings}/${personalBinding!.id}`,
        { headers: admin.headers },
      );
      expect(unbound.status()).toBe(204);
      const saved = await admin.page.request.get(`${paths[kind]}/${global.id}`);
      await expect(saved).toBeOK();
      expect(
        ((await saved.json()) as Entry).bindings.map((item) => item.scope),
      ).toEqual(["global"]);
      await admin.page.reload();
      await selectScope(admin.page, "Personal");
      await expect(card(admin.page, kind, global.id)).toHaveCount(0);
    });

    await selectScope(p, "Personal");
    await card(p, kind, personal.id).click();
    if (kind === "skill") {
      await p.getByTestId("skill-new-draft").click();
      await p.getByTestId("skill-content").fill(skillText("REVISED"));
      await p.getByTestId("skill-publish-now").check();
    } else {
      await p.getByTestId("mcp-env").fill("SALES_TAX_PERCENT=15");
    }
    await p.getByTestId(`${kind}-save`).click();
    await expect(
      p.getByTestId(kind === "skill" ? "skill-editor" : "mcp-custom-editor"),
    ).toBeHidden();
    if (kind === "mcp") await card(p, kind, personal.id).click();
    if (kind === "skill") {
      await p.getByTestId("skill-view-2").click();
      await expect(p.getByTestId("skill-version-content")).toContainText(
        "REVISED",
      );
    } else {
      await expect(p.getByTestId("mcp-env")).toHaveValue(
        "SALES_TAX_PERCENT=**********",
      );
    }
    await evidence(p, `${kind}-02-edited`, { id: personal.id });
    await deleteFromRegistry(user, kind, personal);
    await selectScope(p, "Global");
    await expect(card(p, kind, global.id)).toBeVisible();
  });
}

type AgentEvent = {
  kind: string;
  title?: string;
  status?: string;
  is_error?: boolean;
  raw_input?: unknown;
  raw_output?: unknown;
  content?: unknown;
};

async function quoteFromNewChat(
  user: Actor,
  provider: "codex" | "claude-code",
  name: string,
  reference: string,
  total: string,
) {
  const { page } = user;
  await page.goto("/conversations");
  const prompt = `Prepare an invoice quote for a subtotal of 100.00. Read the ${name} skill's SKILL.md, then call the ${name} MCP invoice_total tool with subtotal "100.00". Return the skill's approval reference and the tool's exact tax-inclusive total to two decimal places.`;
  await page.getByTestId("chat-input").fill(prompt);
  const [response] = await Promise.all([
    page.waitForResponse(
      (r) =>
        r.request().method() === "POST" &&
        new URL(r.url()).pathname === "/api/conversations",
      { timeout: 120_000 },
    ),
    page.getByTestId("submit-button").click(),
  ]);
  expect(response.status()).toBe(201);
  const created = await response.json();
  const url = `/api/conversations/${created.id}`;
  try {
    expect(runtimeExecutor(created.id)).toBe(provider);
    const snapshot = await page.request.get(`${url}/resources`);
    await expect(snapshot).toBeOK();
    const loaded = await snapshot.json();
    for (const kind of ["skills", "mcp"])
      expect(loaded[kind]).toContainEqual(
        expect.objectContaining({ name, version_id: expect.any(Number) }),
      );
    const reply = page
      .getByTestId("agent-message")
      .filter({ hasText: reference })
      .filter({ hasText: total })
      .last();
    await expect(reply.getByTestId("read-aloud")).toBeVisible({
      timeout: 140_000,
    });
    const metadataWarning = page.getByText(/Warning: Model metadata for/i);
    await expect(metadataWarning).toHaveCount(0);
    const read = await page.request.get(`${url}/events/search?limit=100`);
    await expect(read).toBeOK();
    const { items }: { items: AgentEvent[] } = await read.json();
    const calls = items.filter(
      (e) =>
        e.kind === "ACPToolCallEvent" &&
        e.status === "completed" &&
        !e.is_error,
    );
    // A plausible answer alone cannot prove that either extension was loaded.
    expect(
      calls.some((e) => {
        const detail = e.title + JSON.stringify(e.raw_input ?? {});
        return detail.includes(name) && /SKILL\.md|\bSkill\b/i.test(detail);
      }),
      "The selected skill was read or invoked",
    ).toBe(true);
    expect(
      calls.some((e) => {
        const title = e.title?.replaceAll("_", "-") ?? "";
        return (
          title.includes(name) &&
          title.includes("invoice-total") &&
          JSON.stringify(e.raw_output ?? e.content ?? null).includes(total)
        );
      }),
      "The named MCP completed and its result contained the expected quote",
    ).toBe(true);
    const tools = page.locator(
      '[data-testid="event-group"][data-has-tools="true"]',
    );
    await expect(tools.first()).toBeVisible();
    for (const toggle of await tools.getByTestId("event-group-toggle").all()) {
      if ((await toggle.getAttribute("aria-expanded")) === "false")
        await toggle.click();
    }
    const tool = calls.find((e) =>
      e.title?.replaceAll("_", "-").includes("invoice-total"),
    )?.title;
    const toolEvent = tools
      .getByTestId("event-group-content")
      .getByText(/invoice[ _-]total/i)
      .first();
    await expect(toolEvent).toBeVisible();
    await toolEvent.scrollIntoViewIfNeeded();
    await evidence(page, `chat-${reference}-01-tools`, {
      provider,
      conversationId: created.id,
      skill: name,
      tool,
    });
    await reply.scrollIntoViewIfNeeded();
    await evidence(page, `chat-${reference}-02-reply`, {
      provider,
      conversationId: created.id,
      approvalReference: reference,
      total,
    });
    await test.info().attach(`invoice-${reference}`, {
      contentType: "application/json",
      body: JSON.stringify({
        provider,
        conversationId: created.id,
        approvalReference: reference,
        total,
        tool,
        reply: await reply.innerText(),
      }),
    });
    if (provider === "codex") {
      await page.reload();
      await expect(reply).toBeVisible();
      await expect(metadataWarning).toHaveCount(0);
      await reply.scrollIntoViewIfNeeded();
      await evidence(page, `chat-${reference}-03-reloaded`, {
        reference,
        total,
      });
    }
  } finally {
    await expect(
      await page.request.delete(url, { headers: user.headers }),
    ).toBeOK();
  }
}

for (const provider of ["codex", "claude-code"] as const) {
  test(`${provider}: new chats resolve enabled personal extensions, then fall back to global`, async ({
    registry,
  }) => {
    test.setTimeout(420_000);
    const { user, admin, name } = registry;
    const globalReference = `HQ-${randomUUID().slice(0, 8)}`;
    const personalReference = `BR-${randomUUID().slice(0, 8)}`;
    await createFromEditor(admin, "skill", name, "global", globalReference);
    await createFromEditor(admin, "mcp", name, "global", globalReference);
    const skill = await createFromEditor(
      user,
      "skill",
      name,
      "user",
      personalReference,
    );
    const mcp = await createFromEditor(
      user,
      "mcp",
      name,
      "user",
      personalReference,
    );
    const policy = await (
      await admin.page.request.get("/api/execution-policy")
    ).json();
    expect(policy.active_route_id).toEqual(expect.any(Number));
    await selectPlatformExecutor(user.page, provider);
    try {
      await quoteFromNewChat(user, provider, name, personalReference, "113.00");

      await user.page.goto("/skills");
      await selectScope(user.page, "Personal");
      await toggle(user, "skill", skill, "user");
      await user.page.goto("/mcp");
      await selectScope(user.page, "Personal");
      await toggle(user, "mcp", mcp, "user");
      const masked = await user.page.request.post("/api/conversations", {
        headers: user.headers,
        data: {},
        timeout: 120_000,
      });
      await expect(masked).toBeOK();
      const id = (await masked.json()).id;
      try {
        const snapshot = await user.page.request.get(
          `/api/conversations/${id}/resources`,
        );
        await expect(snapshot).toBeOK();
        const loaded = await snapshot.json();
        for (const k of ["skills", "mcp"])
          expect(loaded[k].some((v: { name: string }) => v.name === name)).toBe(
            false,
          );
      } finally {
        await expect(
          await user.page.request.delete(`/api/conversations/${id}`, {
            headers: user.headers,
          }),
        ).toBeOK();
      }
      await openRegistry(user.page, "skill");
      await card(user.page, "skill", skill.id).click();
      await deleteFromRegistry(user, "skill", skill);
      await openRegistry(user.page, "mcp");
      await card(user.page, "mcp", mcp.id).click();
      await deleteFromRegistry(user, "mcp", mcp);
      await quoteFromNewChat(user, provider, name, globalReference, "107.00");
    } finally {
      await selectPlatformExecutor(
        user.page,
        policy.executor_id,
        policy.active_route_id,
      );
    }
  });
}
