import { randomBytes, randomUUID } from "node:crypto";
import type { APIRequestContext, Page } from "@playwright/test";
import { capturePlatformEvidence, expect, label, test } from "./fixtures";

async function disposableAccount(request: APIRequestContext) {
  const username = `sbqa${randomUUID().replaceAll("-", "").slice(0, 14)}`;
  const password = `Aa9!${randomBytes(18).toString("base64url")}`;
  const registration = await request.post("/api/v1/users/", {
    data: {
      username,
      name: username,
      email: `${username}@example.org`,
      password,
    },
  });
  expect(registration.status()).toBe(201);
  async function signIn() {
    const response = await request.post("/api/v1/auth/login", {
      form: { username, password },
    });
    await expect(response).toBeOK();
    const identity = await request.get("/api/v1/auth/check-auth");
    await expect(identity).toBeOK();
    const { user } = await identity.json();
    expect(user).toMatchObject({ username, is_superuser: false });
    return { "X-CSRF-Token": (await response.json()).csrf_token as string };
  }
  return { username, signIn };
}

async function chatIds(request: APIRequestContext): Promise<string[]> {
  const list = await request.get("/api/conversations?limit=100");
  await expect(list).toBeOK();
  const page = await list.json();
  // Never operate on a partial or unexpectedly large list.
  expect(page.next_page_id).toBeNull();
  return (page.items as { id: string }[]).map(({ id }) => id).sort();
}

const sidebarRow = (page: Page, id: string) =>
  page.locator(`a[href^="/conversations/${id}"]`).first();

async function rowMenu(page: Page, id: string) {
  const row = sidebarRow(page, id);
  const more = row.getByTestId("ellipsis-button");
  await expect(async () => {
    await row.hover({ timeout: 3000 });
    await more.click({ trial: true, timeout: 1000 });
  }).toPass({ timeout: 15_000 });
  await more.click();
}

test("workspace menus, persisted controls, usage and owned conversation deletion", async ({
  page,
  context,
  baseURL,
}, info) => {
  if (!baseURL)
    throw new Error(
      "Set WEB_BASE_URL to an isolated QA deployment with test registration enabled.",
    );
  const api = page.request;
  const account = await disposableAccount(api);
  const headers = await account.signIn();
  const owned: string[] = [];
  const proof: Record<string, unknown> = {};
  const control = (id: string) => page.getByTestId(id);

  async function topMenu() {
    await control("conversation-name-title")
      .locator("..")
      .getByTestId("ellipsis-button")
      .click();
  }
  async function testPin(id: string, open: () => Promise<void>) {
    const button = control(id);
    if (!(await button.isVisible())) await open();
    const before = await button.getAttribute("aria-pressed");
    expect(["true", "false"]).toContain(before);
    await button.click();
    if (!(await button.isVisible())) await open();
    await expect(button).toHaveAttribute(
      "aria-pressed",
      String(before !== "true"),
    );
    await button.click();
    if (!(await button.isVisible())) await open();
    await expect(button).toHaveAttribute("aria-pressed", before!);
    proof[id] = "toggled and restored";
  }

  try {
    for (const fixture of ["primary", "untagged"]) {
      const created = await api.post("/api/conversations", {
        headers,
        data: {},
        timeout: 120_000,
      });
      expect(created.status(), fixture).toBe(201);
      owned.push((await created.json()).id);
    }
    const [cid, untagged] = owned;
    const route = `/conversations/${cid}`;
    const current = async () => {
      const r = await api.post("/api/conversations/batch", {
        headers,
        data: { ids: [cid] },
      });
      await expect(r).toBeOK();
      return (await r.json())[0];
    };
    await page.goto(route);
    const marker = `ready-${randomUUID().slice(0, 8)}`;
    const question =
      "请用一句话解释彩虹是怎样形成的，回答中用到“折射”一词，不需要工具。";
    await control("chat-input").fill(question);
    await control("submit-button").click();
    const reply = control("agent-message").filter({ hasText: "折射" }).last();
    await expect(reply.getByTestId("read-aloud")).toBeVisible({
      timeout: 120_000,
    });
    await expect(
      page.getByText(label("EVENT_GROUP$SESSION_INITIALIZED")),
    ).toHaveCount(0);
    if (process.env.NEXUS_E2E_GALLERY) {
      const raw = await api.get(
        `/api/conversations/${cid}/events/search?limit=100`,
      );
      await expect(raw).toBeOK();
      const { items } = (await raw.json()) as {
        items: {
          id: string;
          kind: string;
          source?: string;
          tool_name?: string;
        }[];
      };
      await capturePlatformEvidence(page, "simple-chat-completed", {
        conversationId: cid,
        designReference: "055",
        question,
        reply: await reply.innerText(),
        userEventIds: items.filter((e) => e.source === "user").map((e) => e.id),
        finishEventIds: items
          .filter((e) => e.tool_name === "finish")
          .map((e) => e.id),
        completedInitializationRows: 0,
      });
    }

    await test.step("keep private system metadata out of the menu and read the usage panel", async () => {
      await topMenu();
      await expect(control("show-agent-tools-button")).toHaveCount(0);
      const events = await api.get(
        `/api/conversations/${cid}/events/search?limit=100`,
      );
      await expect(events).toBeOK();
      expect(
        (await events.json()).items.map((item: { kind: string }) => item.kind),
      ).not.toContain("SystemPromptEvent");
      await control("display-cost-button").click();
      const usage = control("usage-panel");
      await expect(usage).toBeVisible();
      for (const key of [
        "CONVERSATION$INPUT",
        "CONVERSATION$OUTPUT",
      ] as const) {
        const value = usage
          .getByText(label(key))
          .locator("..")
          .locator("span")
          .last();
        await expect(value).toContainText(/[1-9]/);
        proof[key] = await value.innerText();
      }
      await expect(control("total-cost-value")).toHaveText(/^(?:—|.*\d.*)$/);
      await expect(control("context-meter")).toBeVisible();
    });

    await test.step("104: toggle the rail from commands and dismiss by clicking the backdrop", async () => {
      const collapse = control("sidebar-collapse-toggle");
      const before = await collapse.getAttribute("aria-pressed");
      await control("command-menu-trigger").click();
      await page.locator("#command-menu-option-toggle-sidebar").click();
      await expect(collapse).toHaveAttribute(
        "aria-pressed",
        String(before !== "true"),
      );
      // The compact rail shows its expander when hovering the logo.
      await page
        .getByRole("link", { name: "Nexus", exact: true })
        .first()
        .hover();
      await collapse.click();
      await expect(collapse).toHaveAttribute("aria-pressed", before!);
      await control("command-menu-trigger").click();
      await control("command-menu")
        .getByRole("button", { name: label("COMMAND_MENU$CLOSE_LABEL") })
        .click({ position: { x: 4, y: 4 } });
      await expect(control("command-menu")).toHaveCount(0);
    });

    await test.step("105–108: toggle each overview pin", async () => {
      const toggle = control("conversation-overview-toggle");
      if ((await toggle.getAttribute("aria-pressed")) !== "true")
        await toggle.click();
      const open = () => control("conversation-overview-ellipsis").click();
      await testPin("conversation-overview-menu-pin-workspace", open);
      await page.keyboard.press("Escape");
      await toggle.click();
    });

    await test.step("109–114 and 125: pin tabs, copy the real root and inspect the empty browser", async () => {
      const toggle = control("right-panel-toggle");
      if ((await toggle.getAttribute("aria-pressed")) !== "true")
        await toggle.click();
      const more = page.getByRole("button", {
        name: label("CONVERSATION$CUSTOMIZE_TABS"),
      });
      for (const tab of ["files", "terminal", "browser", "usage"])
        await testPin(`conversation-tabs-menu-pin-${tab}`, () => more.click());
      const openTab = async (tab: string) => {
        const item = control(`conversation-tabs-menu-open-${tab}`);
        if (!(await item.isVisible())) await more.click();
        await item.click();
      };
      await openTab("files");
      await context.grantPermissions(["clipboard-read", "clipboard-write"], {
        origin: baseURL,
      });
      await control("files-tab").getByTestId("copy-to-clipboard").click();
      await expect
        .poll(() => page.evaluate(() => navigator.clipboard.readText()))
        .toBe("/workspace");
      await openTab("browser");
      await expect(
        page.getByText(label("BROWSER$NO_PAGE_LOADED")),
      ).toBeVisible();
      await expect(
        control("browser-chrome-bar").getByRole("button", {
          name: label("BUTTON$OPEN_IN_NEW_TAB"),
        }),
      ).toBeDisabled();
    });

    await test.step("65: empty tag filter and a real two-row list narrowed by one tag", async () => {
      async function expandTags() {
        await control("conversation-layouts-toggle").click();
        if (
          !(await control("tag-filters-empty").isVisible()) &&
          !(await control("tag-facet-row-priority=review").isVisible())
        )
          await control("tag-filters-section").click();
      }
      await expandTags();
      await expect(control("tag-filters-empty")).toBeVisible();
      await page.keyboard.press("Escape");
      await expect(
        await api.patch(`/api/conversations/${cid}`, {
          headers,
          data: { tags: { ...(await current()).tags, priority: "review" } },
        }),
      ).toBeOK();
      await page.reload();
      await expect(sidebarRow(page, untagged)).toBeVisible();
      await expandTags();
      const facet = control("tag-facet-row-priority=review");
      await facet.click();
      await expect(facet).toHaveAttribute("aria-checked", "true");
      await expect(sidebarRow(page, untagged)).toHaveCount(0);
      await expect(sidebarRow(page, cid)).toBeVisible();
      await facet.click();
      await expect(sidebarRow(page, untagged)).toBeVisible();
      await page.keyboard.press("Escape");
    });

    await test.step("50 and 54: mouse rename then confirm deletion of this conversation only", async () => {
      const title = `mouse-${marker}`;
      await control("conversation-name-title").dblclick();
      await control("conversation-name-input").fill(title);
      await control("chat-input").click();
      await expect.poll(async () => (await current()).title).toBe(title);
      await page.reload();
      await expect(control("conversation-name-title")).toHaveText(title);
      await topMenu();
      await control("delete-button").click();
      const [deleted] = await Promise.all([
        page.waitForResponse(
          (r) =>
            r.request().method() === "DELETE" &&
            new URL(r.url()).pathname === `/api/conversations/${cid}`,
        ),
        control("confirm-button").click(),
      ]);
      expect(deleted.status()).toBe(200);
      expect((await api.get(`/api/conversations/${cid}`)).status()).toBe(404);
      expect(await chatIds(api)).toEqual([untagged]);
    });
    await info.attach("workspace-controls", {
      contentType: "application/json",
      body: JSON.stringify(proof),
    });
  } finally {
    for (const id of owned)
      expect([200, 404]).toContain(
        (await api.delete(`/api/conversations/${id}`, { headers })).status(),
      );
    await expect(
      await api.delete(`/api/v1/users/${account.username}`, { headers }),
    ).toBeOK();
  }
});

test("sidebar project picker, rename, pin, archive, mentions, bulk cancellation and sign out", async ({
  page,
  browser,
  baseURL,
}, info) => {
  if (!baseURL)
    throw new Error(
      "Set WEB_BASE_URL to an isolated QA deployment with test registration enabled.",
    );
  const api = page.request;
  const fresh = await disposableAccount(api);
  const headers = await fresh.signIn();
  const foreignContext = await browser.newContext({ baseURL });
  const other = foreignContext.request;
  const foreign = await disposableAccount(other);
  const otherHeaders = await foreign.signIn();
  const owned: string[] = [];
  let projectId: number | undefined;
  let foreignId: string | undefined;
  const prefix = `sidebar-${randomUUID().slice(0, 8)}`;
  const title = `${prefix}-visible`;
  const hidden = `${prefix}-private`;
  const created = async (req: APIRequestContext, h: Record<string, string>) => {
    const response = await req.post("/api/conversations", {
      headers: h,
      data: {},
      timeout: 120_000,
    });
    expect(response.status()).toBe(201);
    return (await response.json()).id as string;
  };
  const read = async (id: string) => {
    const response = await api.post("/api/conversations/batch", {
      headers,
      data: { ids: [id] },
    });
    await expect(response).toBeOK();
    return (await response.json())[0];
  };
  try {
    expect(await chatIds(api)).toEqual([]);
    const personal = await created(api, headers);
    owned.push(personal);
    foreignId = await created(other, otherHeaders);
    await expect(
      await other.patch(`/api/conversations/${foreignId}`, {
        headers: otherHeaders,
        data: { title: hidden },
      }),
    ).toBeOK();
    const project = await api.post("/api/v1/projects", {
      headers,
      data: { name: prefix },
    });
    expect(project.status()).toBe(201);
    projectId = (await project.json()).id;

    await page.goto(`/conversations/${personal}`);
    const newChat = page.getByTestId("sidebar-conversations-link");
    const draft = page.getByTestId("chat-input");
    await draft.fill("unfinished message");
    const pickProject = async (id: number | "none") => {
      await page.getByTestId("sidebar-project-switcher").click();
      await page.getByTestId(`project-switcher-option-${id}`).click();
      await expect(page).toHaveURL(/\/conversations$/);
    };
    await pickProject(projectId!);
    await expect(sidebarRow(page, personal)).toHaveCount(0);
    expect(await chatIds(api)).toEqual([personal]);
    await newChat.click();
    await expect(page.getByTestId("new-chat")).toBeVisible();
    expect(await chatIds(api)).toEqual([personal]);
    const start = await api.post("/api/conversations", {
      headers,
      data: { project_id: projectId },
      timeout: 120_000,
    });
    expect(start.status()).toBe(201);
    const projectChat = await start.json();
    owned.push(projectChat.id);
    expect(projectChat.project_id).toBe(projectId);
    await newChat.click();
    await expect(page).toHaveURL(new RegExp(`/conversations/${projectChat.id}$`));

    await pickProject("none");
    await sidebarRow(page, personal).click();
    await expect(draft).toHaveText("unfinished message");

    await test.step("persist the title, pin and archive states through the row actions", async () => {
      await rowMenu(page, personal);
      await page.getByTestId("edit-button").click();
      const inline = sidebarRow(page, personal).getByRole("textbox");
      await inline.fill(title);
      await inline.press("Enter");
      await expect.poll(async () => (await read(personal)).title).toBe(title);
      const pin = page.getByTestId(`conversation-pin-toggle-${personal}`);
      await sidebarRow(page, personal).hover();
      await pin.click();
      await expect
        .poll(async () => (await read(personal)).tags.pinned)
        .toBe("true");
      await page.reload();
      await sidebarRow(page, personal).hover();
      await expect(pin).toHaveAttribute("aria-pressed", "true");
      await pin.click();
      await expect
        .poll(async () => (await read(personal)).tags.pinned)
        .not.toBe("true");

      await rowMenu(page, personal);
      await page.getByTestId("archive-button").click();
      await page.getByTestId("confirm-button").click();
      await expect
        .poll(async () => (await read(personal)).tags.archived)
        .toBe("true");
      await page.getByTestId("conversation-layouts-toggle").click();
      await page.getByTestId("advanced-options-row").click();
      const archived = page.getByTestId("toggle-show-archived");
      if ((await archived.getAttribute("aria-checked")) !== "true")
        await archived.press("Enter");
      await page.getByTestId("advanced-options-close").click();
      await rowMenu(page, personal);
      await page.getByTestId("unarchive-button").click();
      await expect
        .poll(async () => (await read(personal)).tags.archived)
        .not.toBe("true");
    });

    await test.step("mention a visible conversation without revealing the private foreign one", async () => {
      const input = page.getByTestId("chat-input");
      await input.fill(`@${prefix}`);
      const menu = page.getByTestId("conversation-mention-menu");
      await expect(menu.getByText(title, { exact: true })).toBeVisible();
      await expect(menu.getByText(hidden, { exact: true })).toHaveCount(0);
      expect(await read(foreignId!)).toBeNull();
      await menu.getByText(title, { exact: true }).click();
      await expect(input).toContainText(personal.replaceAll("-", ""));
      await input.fill("");
    });

    async function bulkConfirmation(id: string) {
      await expect(sidebarRow(page, id)).toBeVisible();
      const visible = await page
        .locator('a[href^="/conversations/"]')
        .evaluateAll((links) =>
          [
            ...new Set(
              links.map((link) =>
                new URL((link as HTMLAnchorElement).href).pathname
                  .split("/")
                  .at(-1),
              ),
            ),
          ].sort(),
        );
      expect(visible).toEqual([id]);
      await page.getByTestId("conversation-layouts-toggle").click();
      await page.getByTestId("delete-all-conversations").click();
      const confirm = page.getByTestId("confirm-button");
      await expect(confirm).toBeEnabled();
      await expect(
        confirm.locator("xpath=ancestor::*[@role='dialog'][1]"),
      ).toContainText(/\b1\b/);
      return confirm;
    }

    const deleted: string[] = [];
    // Guard the actual network operation, including any unexpected UI race between enumeration and confirmation.
    await page.route("**/api/conversations/*", async (r) => {
      if (r.request().method() !== "DELETE") return r.continue();
      const id = new URL(r.request().url()).pathname.split("/").at(-1)!;
      if (!owned.includes(id)) {
        await r.abort();
        throw new Error(
          "Bulk request was outside this test's owned conversations",
        );
      }
      deleted.push(id);
      return r.continue();
    });
    await bulkConfirmation(personal);
    await page.getByTestId("cancel-button").click();
    expect(await chatIds(api)).toEqual([...owned].sort());
    expect(deleted).toEqual([]);
    await (await bulkConfirmation(personal)).click();
    await expect.poll(() => chatIds(api)).toEqual([projectChat.id]);
    await pickProject(projectId!);
    await (await bulkConfirmation(projectChat.id)).click();
    await expect.poll(() => chatIds(api)).toEqual([]);
    expect(deleted.sort()).toEqual([...owned].sort());
    expect(await chatIds(other)).toEqual([foreignId]);
    await page.getByTestId("account-menu").click();
    const [logout] = await Promise.all([
      page.waitForResponse(
        (r) =>
          new URL(r.url()).pathname === "/api/v1/auth/logout" &&
          r.request().method() === "POST",
      ),
      page.getByTestId("sidebar-sign-out").click(),
    ]);
    expect(logout.status()).toBe(200);
    await page.waitForURL((url) => url.pathname === "/login");
    expect((await api.get("/api/conversations")).status()).toBe(401);
    await info.attach("sidebar-actions", {
      contentType: "application/json",
      body: JSON.stringify({
        projectId,
        owned,
        deleted,
        foreignPreserved: true,
        logout: 200,
      }),
    });
  } finally {
    try {
      const cleanup = await fresh.signIn();
      for (const id of owned) {
        const result = await api.delete(`/api/conversations/${id}`, {
          headers: cleanup,
        });
        expect([200, 404]).toContain(result.status());
      }
      if (projectId)
        await expect(
          await api.delete(`/api/v1/projects/${projectId}`, {
            headers: cleanup,
          }),
        ).toBeOK();
      await expect(
        await api.delete(`/api/v1/users/${fresh.username}`, {
          headers: cleanup,
        }),
      ).toBeOK();
    } finally {
      try {
        if (foreignId)
          await expect(
            await other.delete(`/api/conversations/${foreignId}`, {
              headers: otherHeaders,
            }),
          ).toBeOK();
        await expect(
          await other.delete(`/api/v1/users/${foreign.username}`, {
            headers: otherHeaders,
          }),
        ).toBeOK();
      } finally {
        await foreignContext.close();
      }
    }
  }
});
