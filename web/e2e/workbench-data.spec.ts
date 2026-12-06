import { createHash, randomUUID } from "node:crypto";
import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { createServer, type Server } from "node:http";
import type { AddressInfo } from "node:net";
import { join } from "node:path";
import { expect, login, selectPlatformExecutor, test } from "./fixtures";

async function listen(server: Server, bind: string) {
  await new Promise<void>((resolve, reject) => {
    server.once("error", reject);
    server.listen(0, bind, resolve);
  });
  return (server.address() as AddressInfo).port;
}
async function close(server: Server) {
  if (!server.listening) return;
  await new Promise<void>((resolve, reject) =>
    server.close((e) => (e ? reject(e) : resolve())),
  );
}

test("Git history and the uncommitted diff show different file contents", async ({
  page,
}) => {
  // Only read an existing public object. Its parents and workspace are not changed.
  const sha = "377b16a61602516f85129db91d12c6efa473e26f";
  const pack = execFileSync("git", ["pack-objects", "--stdout", "--revs"], {
    input: sha + "\n",
  });
  const original = execFileSync("git", ["show", sha + ":LICENSE"], {
    encoding: "utf8",
  });
  const { csrfToken } = await login(page, "chatuser");
  const headers = { "X-CSRF-Token": csrfToken };
  const cid = randomUUID(),
    api = "/api/conversations/" + cid,
    marker = "WORKTREE-" + cid;
  await expect(
    await page.request.post("/api/conversations", {
      headers,
      data: { conversation_id: cid },
      timeout: 120000,
    }),
  ).toBeOK();
  try {
    const upload = async (name: string, buffer: Buffer) => {
      await expect(
        await page.request.post(api + "/file/upload", {
          headers,
          params: { path: "/workspace/" + name },
          multipart: {
            file: { name, buffer, mimeType: "application/octet-stream" },
          },
        }),
      ).toBeOK();
    };
    await upload("fixture.pack", pack);
    const restored = await page.request.post(
      api + "/bash/execute_bash_command",
      {
        headers,
        data: {
          command: `git init -q && git index-pack --stdin < fixture.pack && git update-ref HEAD ${sha} && git read-tree HEAD && git checkout-index -- LICENSE && git rev-parse HEAD`,
          cwd: "/workspace",
        },
      },
    );
    await expect(restored).toBeOK();
    expect((await restored.json()).exit_code).toBe(0);
    await upload("LICENSE", Buffer.from(original + "\n" + marker + "\n"));
    const inspected = await page.request.post(
      api + "/bash/execute_bash_command",
      {
        headers,
        data: {
          cwd: "/workspace",
          command:
            "git show HEAD:LICENSE > history.md && git diff -- LICENSE > changes.md",
        },
      },
    );
    await expect(inspected).toBeOK();
    expect((await inspected.json()).exit_code).toBe(0);
    await page.setViewportSize({ width: 1700, height: 980 });
    await page.goto("/conversations/" + cid);
    const toggle = page.getByTestId("right-panel-toggle");
    if ((await toggle.getAttribute("aria-pressed")) !== "true")
      await toggle.click();
    await page.getByTestId("conversation-tab-files").click();
    const tree = page.getByTestId("files-tab-tree");
    const viewer = page.getByTestId("file-content-viewer-markdown");
    await tree
      .getByRole("button", { name: "history.md", exact: true })
      .press("Enter");
    await expect(viewer).toContainText(/Permission\s+is\s+hereby\s+granted/);
    await expect(viewer).not.toContainText(marker);
    await tree
      .getByRole("button", { name: "changes.md", exact: true })
      .press("Enter");
    await expect(viewer).toContainText("diff --git");
    await expect(viewer).toContainText(marker);
  } finally {
    await expect(await page.request.delete(api, { headers })).toBeOK();
  }
});

for (const provider of ["claude-code", "codex"] as const) {
  test(`${provider}: screenshot, address and external tab match the page actually visited`, async ({
    page,
    browser,
  }) => {
    const { csrfToken } = await login(page, "chatuser"),
      headers = { "X-CSRF-Token": csrfToken };
    await selectPlatformExecutor(page, provider);
    const cid = randomUUID(),
      path = "/page/" + cid,
      secret = "/" + randomUUID(),
      api = "/api/conversations/" + cid;
    const toolContext = await browser.newContext({
        viewport: { width: 800, height: 480 },
      }),
      toolPage = await toolContext.newPage();
    const heading = "Capture " + cid.slice(0, 8);
    const site = createServer((req, res) => {
      if (req.url !== path) {
        res.writeHead(404).end();
        return;
      }
      res
        .writeHead(200, { "Content-Type": "text/html; charset=utf-8" })
        .end(
          `<body style="background:#14425e"><h1>${heading}</h1><div style="background:#e79050;width:230px;height:50px"></div></body>`,
        );
    });
    let target = "",
      captured: Buffer | undefined;
    const callback = createServer(async (req, res) => {
      try {
        if (req.method === "POST" && req.url === secret + "/navigate") {
          await toolPage.goto(target);
          await toolPage.getByRole("heading", { name: heading }).waitFor();
          res.end("### Page\n- Page URL: " + toolPage.url());
        } else if (
          req.method === "POST" &&
          req.url === secret + "/capture" &&
          toolPage.url() === target
        ) {
          captured = await toolPage.screenshot();
          res.writeHead(200, { "Content-Type": "image/png" }).end(captured);
        } else res.writeHead(404).end();
      } catch {
        res.writeHead(500).end("Unable to capture the fixture page");
      }
    });
    let serverId: number | undefined,
      created = false;
    try {
      target = `http://127.0.0.1:${await listen(site, "127.0.0.1")}${path}`;
      const callbackPort = await listen(
        callback,
        process.env.NEXUS_E2E_CALLBACK_BIND ?? "127.0.0.1",
      );
      const name = "capture-" + cid.slice(0, 8);
      const code = readFileSync(
        join(process.cwd(), "e2e", "fixtures", "capture-mcp.py"),
        "utf8",
      );
      const register = await page.request.post("/api/mcp/servers", {
        headers,
        data: {
          name,
          scope: "user",
          transport: "stdio",
          command: "python",
          args: ["-c", code],
          env: {
            QA_CAPTURE_PAGE: target,
            QA_CAPTURE_CALLBACK: `http://${process.env.NEXUS_E2E_SANDBOX_HOST ?? "host.docker.internal"}:${callbackPort}${secret}`,
          },
        },
      });
      expect(register.status()).toBe(201);
      const resource = await register.json();
      serverId = resource.id;
      await expect(
        await page.request.post("/api/conversations", {
          headers,
          data: {
            conversation_id: cid,
            mcp_selections: [
              { resource_id: resource.id, version_id: resource.version_id },
            ],
          },
          timeout: 120000,
        }),
      ).toBeOK();
      created = true;
      await page.goto("/conversations/" + cid);
      await page
        .getByTestId("chat-input")
        .fill(
          `Use the registered ${name} MCP server. If its tools are deferred, use tool search to discover browser_navigate and browser_take_screenshot by name. Use its browser_navigate tool to open ${target}, then its browser_take_screenshot tool to capture that page. No shell or file tools. Reply with CAPTURED after the capture succeeds.`,
        );
      await page.getByTestId("submit-button").click();
      await expect
        .poll(() => captured?.length ?? 0, { timeout: 120000 })
        .toBeGreaterThan(1000);
      await expect(
        page
          .getByTestId("agent-message")
          .filter({ hasText: "CAPTURED" })
          .last()
          .getByTestId("read-aloud"),
      ).toBeVisible({ timeout: 120000 });
      await test.step("compare displayed PNG with the real browser tool capture and follow the address", async () => {
        const panel = page.getByTestId("right-panel-toggle");
        if ((await panel.getAttribute("aria-pressed")) !== "true")
          await panel.click();
        const tab = page.getByTestId("conversation-tab-browser");
        if ((await tab.getAttribute("aria-selected")) !== "true")
          await tab.click();
        const img = page.getByRole("tabpanel").getByRole("img");
        await expect(img).toBeVisible();
        const src = await img.getAttribute("src");
        expect(src).toMatch(/^data:image\/png;base64,/);
        const hash = (b: Buffer) =>
          createHash("sha256").update(b).digest("hex");
        expect(hash(Buffer.from(src!.split(",")[1], "base64"))).toBe(
          hash(captured!),
        );
        await expect(page.getByTestId("browser-chrome-url")).toHaveText(target);
        const [popup] = await Promise.all([
          page.waitForEvent("popup"),
          page.getByTestId("browser-chrome-open-external").click(),
        ]);
        await expect(popup).toHaveURL(target);
        await expect(
          popup.getByRole("heading", { name: heading }),
        ).toBeVisible();
        await popup.close();
      });
    } finally {
      try {
        if (created)
          await expect(await page.request.delete(api, { headers })).toBeOK();
      } finally {
        try {
          if (serverId)
            await expect(
              await page.request.delete("/api/mcp/servers/" + serverId, {
                headers,
              }),
            ).toBeOK();
        } finally {
          await toolContext.close();
          await Promise.all([close(site), close(callback)]);
        }
      }
    }
  });
}
