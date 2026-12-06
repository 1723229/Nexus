import { randomUUID } from "node:crypto";
import type { Page, Route } from "@playwright/test";
import {
  capturePlatformEvidence,
  expect,
  label,
  login,
  sampleChartPng as png,
  selectPlatformExecutor,
  test,
} from "./fixtures";

const MiB = 1024 * 1024;

async function pickFiles(
  page: Page,
  files: { name: string; mimeType: string; buffer: Buffer }[],
) {
  await page.getByTestId("chat-plus-button").click();
  const [picker] = await Promise.all([
    page.waitForEvent("filechooser"),
    page.getByTestId("add-files-and-images-button").click(),
  ]);
  await picker.setFiles(files);
}

async function expectFile(page: Page, api: string, name: string, data: Buffer) {
  const response = await page.request.get(
    `${api}/workspace/${encodeURIComponent(name)}`,
  );
  await expect(response).toBeOK();
  expect(await response.body()).toEqual(data);
}

async function revealFirstAttachment(page: Page, name: string) {
  const file = page
    .getByTestId("chat-uploaded-workspace-file")
    .filter({ hasText: name });
  const earlier = page.getByRole("button", { name: "加载本轮前文" }).first();
  await expect(file.or(earlier).first()).toBeVisible({ timeout: 30_000 });
  if (!(await file.isVisible())) await earlier.click();
  await expect(file).toBeVisible({ timeout: 30_000 });
}

for (const executor of ["claude-code", "codex"] as const) {
  test(`${executor}: file-only first message has a filename title and the sandbox retains the attachment`, async ({
    page,
    browser,
  }) => {
    const { csrfToken } = await login(page, "chatuser");
    await selectPlatformExecutor(page, executor);
    await page.goto("/conversations");
    const filename = "供应商交付 清单.txt";
    const marker = randomUUID().slice(0, 8).toUpperCase();
    const line = `抽检编号 ${marker} 的交付批次将在周四验收。`;
    const data = Buffer.from(line);
    await pickFiles(page, [
      { name: filename, mimeType: "text/plain", buffer: data },
    ]);
    await expect(page.getByText(filename, { exact: true })).toBeVisible();
    await expect(page.getByTestId("chat-input")).toHaveText("");
    let releaseCreate!: () => void;
    const canCreate = new Promise<void>((resolve) => {
      releaseCreate = resolve;
    });
    await page.route("**/api/conversations", async (route) => {
      if (route.request().method() === "POST") await canCreate;
      await route.continue();
    });
    const create = page.waitForResponse(
      (r) =>
        new URL(r.url()).pathname === "/api/conversations" &&
        r.request().method() === "POST",
      { timeout: 120_000 },
    );
    const upload = page.waitForResponse(
      (r) =>
        new URL(r.url()).pathname.endsWith("/file/upload") &&
        r.request().method() === "POST",
      { timeout: 120_000 },
    );
    await page.getByTestId("submit-button").click();
    const startingScreenshot = (async () => {
      try {
        await expect(
          page.getByTestId("conversation-launch-view"),
        ).toBeVisible();
        await expect(
          page
            .getByTestId("chat-pane-header")
            .getByText(filename, { exact: true }),
        ).toBeVisible();
        await expect(
          page
            .getByTestId("conversation-launch-view")
            .getByTestId("user-message")
            .getByText(filename, { exact: true }),
        ).toBeVisible();
        return await page.screenshot();
      } catch (error) {
        return error;
      } finally {
        releaseCreate();
      }
    })();
    const created = await create;
    expect(created.status()).toBe(201);
    const { id, fallback_title, title } = await created.json();
    const api = `/api/conversations/${id}`;
    try {
      expect(fallback_title).toBe(filename);
      expect(title).toBe(filename);
      const startingImage = await startingScreenshot;
      expect((await upload).status()).toBe(200);
      if (!Buffer.isBuffer(startingImage)) throw startingImage;
      await capturePlatformEvidence(
        page,
        `${executor}-attachment-only-title`,
        { executor, conversationId: id, filename },
        startingImage,
      );
      await expect(
        page
          .getByTestId("chat-uploaded-workspace-file")
          .filter({ hasText: filename }),
      ).toBeVisible({ timeout: 90_000 });
      await expectFile(page, api, filename, data);
      await expect(page.getByTestId("agent-message").last()).toBeVisible({
        timeout: 90_000,
      });
      await expect(page.getByTestId("stop-button")).toHaveCount(0, {
        timeout: 90_000,
      });
      await page
        .getByTestId("chat-input")
        .fill(
          `请用工作区文件工具读取「${filename}」，逐字回复文件里的完整一行。`,
        );
      await page.getByTestId("submit-button").click();
      const answer = page.getByTestId("agent-message").last();
      await expect(answer).toContainText(line, { timeout: 120_000 });
      await expect(
        answer.getByTestId("reply-actions").getByTestId("copy-to-clipboard"),
      ).toBeVisible({ timeout: 120_000 });
      const history = await page.request.get(`${api}/events/search?limit=100`);
      await expect(history).toBeOK();
      const { items } = (await history.json()) as {
        items: {
          kind: string;
          status?: string;
          raw_input?: unknown;
          raw_output?: unknown;
          content?: unknown;
        }[];
      };
      expect(
        items.some(
          (event) =>
            event.kind === "ACPToolCallEvent" &&
            event.status === "completed" &&
            JSON.stringify(event.raw_input ?? "").includes(filename) &&
            JSON.stringify([event.raw_output, event.content]).includes(marker),
        ),
      ).toBe(true);
      await capturePlatformEvidence(
        page,
        `${executor}-attachment-only-readback`,
        { executor, conversationId: id, filename },
      );

      const manualName = "供应商交付核对";
      await page.getByTestId("conversation-name-title").dblclick();
      const rename = page.getByTestId("conversation-name-input");
      await rename.fill(manualName);
      await rename.press("Enter");
      await expect(page.getByTestId("conversation-name-title")).toHaveText(
        manualName,
      );
      const other = await browser.newPage();
      try {
        await login(other, "chatuser");
        await other.goto(`/conversations/${id}`);
        await expect(other.getByTestId("conversation-name-title")).toHaveText(
          manualName,
          { timeout: 30_000 },
        );
        await revealFirstAttachment(other, filename);
        await expectFile(other, api, filename, data);
        await capturePlatformEvidence(
          other,
          `${executor}-attachment-reopen-title`,
          { executor, conversationId: id, filename },
        );
      } finally {
        await other.close();
      }
    } finally {
      await expect(
        await page.request.delete(api, {
          headers: { "X-CSRF-Token": csrfToken },
        }),
      ).toBeOK();
    }
  });
}

test("mixed attachments size boundaries, image mode and continued-chat upload retry", async ({
  page,
}) => {
  const { csrfToken } = await login(page, "chatuser");
  const headers = { "X-CSRF-Token": csrfToken };
  await page.goto("/conversations");
  const marker = `MIXED${randomUUID().slice(0, 8).toUpperCase()}`;
  const opener = "Reply with exactly READY FOR THE DELIVERY CHECK.";
  const [created] = await Promise.all([
    page.waitForResponse(
      (r) =>
        new URL(r.url()).pathname === "/api/conversations" &&
        r.request().method() === "POST",
      { timeout: 120_000 },
    ),
    page
      .getByTestId("chat-input")
      .fill(opener)
      .then(() => page.getByTestId("submit-button").click()),
  ]);
  expect(created.status()).toBe(201);
  const { id } = await created.json();
  const api = `/api/conversations/${id}`;
  try {
    const bubble = page.getByTestId("agent-message");
    await expect(
      bubble
        .filter({ hasText: "READY FOR THE DELIVERY CHECK" })
        .last()
        .getByTestId("reply-actions")
        .getByTestId("copy-to-clipboard"),
    ).toBeVisible({ timeout: 120_000 });
    await pickFiles(page, [
      {
        name: "duplicate.txt",
        mimeType: "text/plain",
        buffer: Buffer.from("first"),
      },
      {
        name: "duplicate.txt",
        mimeType: "text/plain",
        buffer: Buffer.from("second"),
      },
    ]);
    await expect(
      page.getByText(/同名.*duplicate\.txt|same name.*duplicate\.txt/i),
    ).toBeVisible();
    await expect(page.getByTestId("submit-button")).toBeDisabled();
    await capturePlatformEvidence(page, "chat-attachments-duplicate-name", {
      conversationId: id,
      filename: "duplicate.txt",
    });
    await pickFiles(page, []);
    await expect(page.getByTestId("submit-button")).toBeDisabled();
    const oversized = {
      name: "oversized.txt",
      mimeType: "text/plain",
      buffer: Buffer.alloc(3 * MiB + 1, 65),
    };
    await pickFiles(page, [oversized]);
    await expect(page.getByText(/exceeding 3MB/)).toBeVisible();
    await expect(page.getByTestId("submit-button")).toBeDisabled();
    await pickFiles(page, [
      {
        name: "aggregate-a.txt",
        mimeType: "text/plain",
        buffer: Buffer.alloc(2 * MiB, 65),
      },
      {
        name: "aggregate-b.txt",
        mimeType: "text/plain",
        buffer: Buffer.alloc(MiB + 1, 66),
      },
    ]);
    await expect(page.getByText(/Total file size would be/)).toBeVisible();
    await capturePlatformEvidence(page, "chat-attachments-rejected-size", {
      conversationId: id,
      perFileLimitBytes: 3 * MiB,
      totalLimitBytes: 3 * MiB,
    });

    const inline = { name: "inline.png", mimeType: "image/png", buffer: png };
    const asFile = {
      name: "workspace.png",
      mimeType: "image/png",
      buffer: png,
    };
    const empty = {
      name: "empty.txt",
      mimeType: "text/plain",
      buffer: Buffer.alloc(0),
    };
    const filename = "boundary.txt";
    const data = Buffer.alloc(3 * MiB - png.length * 2, 65);
    data.write(marker);
    await page.getByTestId("chat-input").evaluate(
      (input, { name, bytes }) => {
        const clipboardData = new DataTransfer();
        clipboardData.items.add(
          new File([Uint8Array.from(bytes)], name, { type: "image/png" }),
        );
        input.dispatchEvent(
          new ClipboardEvent("paste", {
            clipboardData,
            bubbles: true,
            cancelable: true,
          }),
        );
      },
      { name: inline.name, bytes: [...inline.buffer] },
    );
    await expect(page.getByAltText(inline.name)).toBeVisible();
    const droppedFile = await page.evaluateHandle((name) => {
      const transfer = new DataTransfer();
      transfer.items.add(new File([], name, { type: "text/plain" }));
      return transfer;
    }, empty.name);
    await page
      .getByTestId("composer-surface")
      .dispatchEvent("dragover", { dataTransfer: droppedFile });
    await page
      .getByTestId("composer-surface")
      .dispatchEvent("drop", { dataTransfer: droppedFile });
    await droppedFile.dispose();
    await pickFiles(page, [
      asFile,
      { name: filename, mimeType: "text/plain", buffer: data },
    ]);
    await expect(page.getByAltText(inline.name)).toBeVisible();
    await expect(page.getByText(empty.name, { exact: true })).toBeVisible();
    await expect(page.getByText(filename, { exact: true })).toBeVisible();
    await page
      .getByAltText(asFile.name)
      .locator("..")
      .getByRole("button", {
        name: label("CHAT_INTERFACE$UPLOAD_IMAGES_AS_FILES"),
      })
      .click();
    const imageAsFileToggle = page
      .getByAltText(asFile.name)
      .locator("..")
      .getByRole("button", {
        name: label("CHAT_INTERFACE$DO_NOT_UPLOAD_AS_FILE"),
      });
    await expect(imageAsFileToggle).toHaveAttribute("aria-pressed", "true");
    await capturePlatformEvidence(page, "chat-attachments-composer-modes", {
      conversationId: id,
      paste: inline.name,
      drop: empty.name,
      picker: [asFile.name, filename],
    });
    const task = `Read the first ${marker.length} characters of "${filename}" with a tool and reply with those characters.`;
    await page.getByTestId("chat-input").fill(task);
    const sent: unknown[] = [];
    const sendRequests = (r: import("@playwright/test").Request) => {
      if (
        new URL(r.url()).pathname === `${api}/events` &&
        r.method() === "POST"
      )
        sent.push(r.postDataJSON());
    };
    page.on("request", sendRequests);
    const failPath = `**${api}/file/upload?**`;
    const failOne = async (route: Route) => {
      if (
        new URL(route.request().url()).searchParams
          .get("path")
          ?.endsWith(`/${filename}`)
      )
        await route.fulfill({
          status: 503,
          json: { detail: "QA upload outage" },
        });
      else await route.continue();
    };
    await page.route(failPath, failOne);
    await page.getByTestId("submit-button").click();
    await expect(page.getByText(/boundary\.txt: .+/)).toBeVisible({
      timeout: 35_000,
    });
    await expect(page.getByTestId("chat-input")).toHaveText(task);
    await expect(page.getByText(filename, { exact: true })).toBeVisible();
    expect(sent).toHaveLength(0);
    await capturePlatformEvidence(page, "chat-attachments-upload-retry", {
      conversationId: id,
      failure: "one of three workspace uploads",
    });
    await page.unroute(failPath, failOne);
    await page.getByTestId("submit-button").click();
    await expect(page.getByTestId("chat-uploaded-workspace-file")).toHaveCount(
      3,
      { timeout: 90_000 },
    );
    await expect(
      bubble
        .filter({ hasText: marker, has: page.getByTestId("reply-actions") })
        .getByTestId("copy-to-clipboard"),
    ).toBeVisible({ timeout: 120_000 });
    await expect(bubble.filter({ hasText: marker })).toHaveCount(1);
    await expect(
      page.getByTestId("user-message").last().getByRole("img"),
    ).toBeVisible();
    expect(sent).toHaveLength(1);
    await expectFile(page, api, filename, data);
    await expectFile(page, api, asFile.name, png);
    await expectFile(page, api, empty.name, empty.buffer);
    await capturePlatformEvidence(page, "chat-attachments-mixed-complete", {
      conversationId: id,
      payloadBytes: 3 * MiB,
      workspaceFiles: [filename, asFile.name, empty.name],
    });
    await page.reload();
    await expect(page.getByTestId("chat-uploaded-workspace-file")).toHaveCount(
      3,
    );
    await expect(
      page.getByTestId("user-message").last().getByRole("img"),
    ).toBeVisible();
    await capturePlatformEvidence(page, "chat-attachments-mixed-reload", {
      conversationId: id,
    });
    await page
      .getByTestId("chat-uploaded-workspace-file")
      .filter({ hasText: asFile.name })
      .click();
    const preview = page
      .getByTestId("file-content-viewer-image")
      .locator("img");
    await expect(preview).toBeVisible();
    await expect
      .poll(() =>
        preview.evaluate((image: HTMLImageElement) => image.naturalWidth),
      )
      .toBe(220);
    await capturePlatformEvidence(page, "chat-attachments-image-file-preview", {
      conversationId: id,
    });
  } finally {
    await expect(await page.request.delete(api, { headers })).toBeOK();
  }
});
