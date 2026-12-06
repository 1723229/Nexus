import { randomUUID, createHash } from "node:crypto";
import { execFileSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import type { Page } from "@playwright/test";
import {
  expect,
  test,
  login,
  capturePlatformEvidence,
  runtimeExecutor,
  selectPlatformExecutor,
} from "../e2e/fixtures";
import catalog from "./catalog.json" with { type: "json" };

type Content = { path: string; content_base64: string; mode: number };
type Tool = {
  kind: string;
  title: string;
  status?: string;
  is_error?: boolean;
  raw_input?: unknown;
  raw_output?: unknown;
  content?: unknown;
};
const python = process.env.NEXUS_E2E_PYTHON ?? "python";
const fixtureFile = (name: string) =>
  fileURLToPath(new URL(name, import.meta.url));
const result = (event: Tool) =>
  JSON.stringify(event.raw_output ?? event.content ?? "");
const input = (event: Tool) =>
  event.title + " " + JSON.stringify(event.raw_input ?? {});
const profile = Number(process.env.NEXUS_E2E_CATALOG_PROFILE_ID);
const sourceFiles = (entry: (typeof catalog)[number]): Content[] =>
  JSON.parse(
    execFileSync(python, [fixtureFile("skillhub.py")], {
      input: JSON.stringify(entry),
      encoding: "utf8",
      maxBuffer: 8 * 1024 * 1024,
    }),
  );
const worker = test.extend<
  {},
  { actor: { page: Page; headers: Record<string, string> } }
>({
  actor: [
    async ({ browser }, use) => {
      const baseURL = process.env.WEB_BASE_URL;
      if (!baseURL || !(profile > 0))
        throw Error(
          "Set WEB_BASE_URL and NEXUS_E2E_CATALOG_PROFILE_ID for the catalog deployment.",
        );
      const context = await browser.newContext({ baseURL });
      const page = await context.newPage();
      try {
        const user = await login(page, "voice");
        await use({ page, headers: { "X-CSRF-Token": user.csrfToken } });
      } finally {
        await context.close();
      }
    },
    { scope: "worker" },
  ],
});

for (const entry of catalog) {
  worker(
    entry.key + ": " + entry.slug + " + " + entry.source,
    async ({ actor }, info) => {
      const { page, headers } = actor;
      const suffix = randomUUID().slice(0, 6),
        skill = entry.slug + "-" + suffix,
        server = entry.server + "-" + suffix;
      const api = page.request;
      let sid: number | undefined,
        mid: number | undefined,
        cid: string | undefined;
      try {
        await test.step("install the pinned SkillHub skill and real MCP server", async () => {
          const files = sourceFiles(entry),
            main = files.find((f) => f.path === "SKILL.md")!;
          const created = await api.post("/api/skills", {
            headers,
            data: {
              name: skill,
              content: Buffer.from(main.content_base64, "base64").toString(
                "utf8",
              ),
              scope: "user",
              description: "Published SkillHub " + entry.slug,
              files: files.filter((f) => f !== main),
            },
          });
          expect(created.status()).toBe(201);
          sid = (await created.json()).id;
          const release = await api.post("/api/skills/" + sid + "/publish", {
            headers,
          });
          expect(release.ok(), "publish skill").toBe(true);
          const version = (await release.json()).version;
          for (const file of entry.skill.files.filter(
            (f) => f.path !== "SKILL.md",
          )) {
            const content = await api.get(
              "/api/skills/" +
                sid +
                "/versions/" +
                version +
                "/files/" +
                file.path,
            );
            expect(content.status()).toBe(200);
            expect(
              createHash("sha256")
                .update(await content.body())
                .digest("hex"),
            ).toBe(file.sha256);
          }
          const transport = entry.transport ?? (entry.url ? "http" : "stdio");
          const definition: { [key: string]: unknown } = {
            name: server,
            scope: "user",
            transport,
          };
          if (transport === "stdio") {
            definition.command = entry.command;
            definition.args = entry.args ?? [];
            if (entry.env) {
              const idx = entry.env.indexOf("=");
              definition.env = {
                [entry.env.slice(0, idx)]: entry.env.slice(idx + 1),
              };
            }
          } else if (transport === "sse") {
            if (
              !process.env.NEXUS_E2E_CATALOG_SSE_URL ||
              !process.env.NEXUS_E2E_CATALOG_SSE_TOKEN
            )
              throw Error(
                "Configure the token-protected Everything SSE fixture",
              );
            definition.url = process.env.NEXUS_E2E_CATALOG_SSE_URL;
            definition.headers = {
              Authorization:
                "Bearer " + process.env.NEXUS_E2E_CATALOG_SSE_TOKEN,
            };
          } else definition.url = entry.url;
          const registered = await api.post("/api/mcp/servers", {
            headers,
            data: definition,
          });
          expect(registered.status()).toBe(201);
          mid = (await registered.json()).id;
          await page.goto("/skills");
          await expect(
            page.locator('[data-skill-id="' + sid + '"]'),
          ).toBeVisible();
          await page.goto("/mcp");
          await expect(
            page.locator('[data-server-id="' + mid + '"]'),
          ).toBeVisible();
        });
        await test.step("new chat runs the skill and MCP against its real sandbox", async () => {
          await selectPlatformExecutor(
            page,
            entry.agent as "codex" | "claude-code",
          );
          await page.goto("/conversations");
          await page
            .getByTestId("new-chat-sandbox")
            .selectOption(String(profile));
          const goal = entry.goal.replaceAll(entry.server, server);
          await page
            .getByTestId("chat-input")
            .fill(
              "First open and read the installed " +
                skill +
                " SKILL.md in a separate file-read or shell tool call using its actual resolved path. Wait for that read to succeed before opening other files. Resolve any bundled files from the directory identified in the skill instructions. Use the registered " +
                server +
                " MCP tool. " +
                goal +
                " Reply with the artifact filename once it exists.",
            );
          const [r] = await Promise.all([
            page.waitForResponse(
              (r) =>
                r.request().method() === "POST" &&
                new URL(r.url()).pathname === "/api/conversations",
              { timeout: 120000 },
            ),
            page.getByTestId("submit-button").click(),
          ]);
          expect(r.status()).toBe(201);
          const row = await r.json();
          cid = row.id;
          expect(runtimeExecutor(row.id)).toBe(entry.agent);
          // Each tool preamble can become a completed message while the turn is
          // still running. Wait for the actual end of this new conversation's turn.
          await expect
            .poll(
              async () => {
                const r = await api.get(
                  "/api/conversations/" + cid + "/events/search?limit=100",
                );
                if (!r.ok()) return false;
                const { items } = await r.json();
                return items.some(
                  (e: { kind: string; tool_name?: string }) =>
                    e.kind === "ObservationEvent" && e.tool_name === "finish",
                );
              },
              { timeout: 210_000, intervals: [500, 1200, 2200] },
            )
            .toBe(true);
          await expect(page.getByTestId("agent-message").last()).toBeVisible();
        });
        await test.step("read persistent tool receipts and independently verify the workspace artifact", async () => {
          let events: Tool[] = [],
            cursor: string | undefined;
          do {
            const r = await api.get(
              "/api/conversations/" + cid + "/events/search",
              {
                params: { limit: 100, ...(cursor ? { page_id: cursor } : {}) },
              },
            );
            expect(r.status()).toBe(200);
            const data = await r.json();
            events = events.concat(data.items);
            cursor = data.next_page_id;
          } while (cursor);
          const done = events.filter(
            (e) =>
              e.kind === "ACPToolCallEvent" &&
              e.status === "completed" &&
              !e.is_error,
          );
          const skillRead = done.filter(
            (e) =>
              input(e).includes(skill) && /SKILL\.md|\bSkill\b/i.test(input(e)),
          );
          expect(
            skillRead.length,
            "successful read of this published skill",
          ).toBeGreaterThan(0);
          const call = done.find(
            (e) =>
              e.title.replaceAll("_", "-").includes(server) &&
              new RegExp(entry.tool.replaceAll("_", "[-_]"), "i").test(
                e.title,
              ) &&
              result(e).length > 2,
          );
          expect(
            call,
            "successful registered MCP tool with output",
          ).toBeDefined();
          const replyActions = page.getByTestId("reply-actions");
          await expect(replyActions).toHaveCount(1);
          await expect(replyActions.getByTestId("read-aloud")).toBeVisible();
          await expect(
            replyActions.getByTestId("copy-to-clipboard"),
          ).toBeVisible();
          await replyActions.scrollIntoViewIfNeeded();
          await capturePlatformEvidence(page, `catalog-${entry.key}-reply`, {
            conversationId: cid,
            provider: entry.agent,
            skill,
            mcp: call!.title,
            artifact: entry.file,
          });
          const groups = page.locator(
            '[data-testid="event-group"][data-has-tools="true"]',
          );
          for (const group of await groups.all()) {
            const toggle = group.getByTestId("event-group-toggle");
            if ((await toggle.getAttribute("aria-expanded")) === "false")
              await toggle.click();
          }
          const mcpStep = groups
            .filter({
              hasText: new RegExp(server.replaceAll("-", "[-_]"), "i"),
            })
            .last();
          await expect(mcpStep).toBeVisible();
          await mcpStep.scrollIntoViewIfNeeded();
          await capturePlatformEvidence(page, `catalog-${entry.key}-tools`, {
            conversationId: cid,
            skillRead: skillRead.length,
            mcp: call!.title,
          });
          const r = await api.get(
            "/api/conversations/" + cid + "/workspace/" + entry.file,
          );
          expect(r.status()).toBe(200);
          const artifact = await r.body();
          execFileSync(python, [fixtureFile("verify.py")], {
            input: JSON.stringify({
              key: entry.key,
              text: artifact.toString("utf8"),
              toolResult: call!.raw_output ?? call!.content,
              calls: done.map((e) => ({
                title: e.title,
                input: input(e),
                status: e.status,
                error: e.is_error,
              })),
            }),
            encoding: "utf8",
          });
          await info.attach("catalog-receipt", {
            contentType: "application/json",
            body: JSON.stringify({
              provider: entry.agent,
              source: entry.skill.page,
              mcp: "https://modelscope.cn/mcp/servers/" + entry.source,
              transport: entry.transport ?? (entry.url ? "http" : "stdio"),
              tool: call!.title,
              skillRead: skillRead.length,
              artifact: entry.file,
              sha256: createHash("sha256").update(artifact).digest("hex"),
            }),
          });
        });
      } finally {
        if (cid)
          expect(
            (await api.delete("/api/conversations/" + cid, { headers })).ok(),
          ).toBe(true);
        if (mid)
          expect(
            (await api.delete("/api/mcp/servers/" + mid, { headers })).ok(),
          ).toBe(true);
        if (sid)
          expect(
            (await api.delete("/api/skills/" + sid, { headers })).ok(),
          ).toBe(true);
      }
    },
  );
}
