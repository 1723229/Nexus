import { readFile } from "node:fs/promises";
import { randomUUID } from "node:crypto";
import type { Locator } from "@playwright/test";
import {
  capturePlatformEvidence,
  test,
  expect,
  label,
  login,
} from "./fixtures";

async function markerPixels(view: Locator) {
  const png = await view.screenshot({ timeout: 8000 });
  return view.page().evaluate(async (screenshot) => {
    const img = new Image();
    img.src = "data:image/png;base64," + screenshot;
    await img.decode();
    const canvas = document.createElement("canvas");
    canvas.width = img.width;
    canvas.height = img.height;
    const ctx = canvas.getContext("2d")!;
    ctx.drawImage(img, 0, 0);
    const data = ctx.getImageData(0, 0, img.width, img.height).data;
    let n = 0;
    for (let i = 0; i < data.length; i += 4)
      if (data[i] > 214 && data[i + 1] < 70 && data[i + 2] > 180) n++;
    return n;
  }, png.toString("base64"));
}

test("render PNG, SVG and PDF pixels; download Office and binary fallbacks and read an empty file", async ({
  page,
  context,
}) => {
  const { csrfToken } = await login(page, "chatuser"),
    headers = { "X-CSRF-Token": csrfToken },
    cid = randomUUID(),
    base = "/api/conversations/" + cid;
  await expect(
    await page.request.post("/api/conversations", {
      headers,
      timeout: 120000,
      data: { conversation_id: cid },
    }),
  ).toBeOK();
  try {
    const png = Buffer.from(
      await page.evaluate(() => {
        const canvas = document.createElement("canvas");
        canvas.width = 100;
        canvas.height = 60;
        const g = canvas.getContext("2d")!;
        g.fillStyle = "#ed17e8";
        g.fillRect(0, 0, 100, 60);
        return canvas.toDataURL().split(",")[1];
      }),
      "base64",
    );
    const src = await context.newPage();
    let pdf: Buffer;
    try {
      await src.setContent(
        '<html><head><style>@page {size:240px 240px;margin:0} body{margin:0} .patch{width:225px;height:225px;background:#ed17e8}</style></head><body><div class="patch">Nexus PDF</div></body></html>',
      );
      pdf = await src.pdf({ preferCSSPageSize: true, printBackground: true });
    } finally {
      await src.close();
    }
    const items = [
      { name: "sample.png", type: "image/png", bytes: png, mode: "image" },
      {
        name: "sample.svg",
        type: "image/svg+xml",
        bytes: Buffer.from(
          '<svg xmlns="http://www.w3.org/2000/svg" width="100" height="60"><rect width="100" height="60" fill="#ed17e8"/></svg>',
        ),
        mode: "image",
      },
      { name: "sample.pdf", type: "application/pdf", bytes: pdf, mode: "pdf" },
      ...(await Promise.all(
        [
          ["docx", "Word"],
          ["xlsx", "Excel"],
          ["pptx", "PowerPoint"],
        ].map(async ([ext, mode]) => ({
          name: "sample." + ext,
          type: "application/octet-stream",
          bytes: await readFile(
            new URL("./fixtures/office/sample." + ext, import.meta.url),
          ),
          mode,
        })),
      )),
      {
        name: "raw.bin",
        type: "application/octet-stream",
        bytes: Buffer.from([0, 1, 0xff, 0, 0x41]),
        mode: "binary",
      },
      {
        name: "empty.txt",
        type: "text/plain",
        bytes: Buffer.alloc(0),
        mode: "empty",
      },
    ];
    for (const file of items) {
      const r = await page.request.post(
        base +
          "/file/upload?path=" +
          encodeURIComponent("/workspace/" + file.name),
        {
          headers,
          multipart: {
            file: { name: file.name, mimeType: file.type, buffer: file.bytes },
          },
        },
      );
      expect(r.status(), file.name + " upload").toBe(200);
    }
    await page.goto("/conversations/" + cid);
    await expect(page.getByTestId("chat-input")).toBeVisible({
      timeout: 60000,
    });
    const panel = page.getByTestId("right-panel-toggle");
    if ((await panel.getAttribute("aria-pressed")) !== "true")
      await panel.click();
    const files = page.getByTestId("conversation-tab-files");
    if ((await files.getAttribute("aria-selected")) !== "true")
      await files.click();
    for (const file of items) {
      await test.step(
        file.name + " preview and exact byte download",
        async () => {
          await page
            .getByTestId("files-tab-tree")
            .getByText(file.name, { exact: true })
            .click();
          const tabs = page.getByTestId("file-quick-row").getByRole("tablist");
          const active = tabs.getByRole("tab", { selected: true });
          await expect(active).toHaveText(file.name);
          await expect(active).toBeInViewport({ ratio: 1 });
          if (file.mode === "image") {
            const img = page
              .getByTestId("file-content-viewer-image")
              .locator("img");
            await expect(img).toBeVisible();
            await expect
              .poll(() =>
                img.evaluate((el) =>
                  el instanceof HTMLImageElement
                    ? [el.naturalWidth, el.naturalHeight]
                    : [],
                ),
              )
              .toEqual([100, 60]);
            expect(await markerPixels(img)).toBeGreaterThan(2000);
          } else if (file.mode === "pdf") {
            const preview = page.getByTestId("file-content-viewer-iframe");
            await expect(preview).toBeVisible();
            await expect
              .poll(() => markerPixels(preview), {
                timeout: 15000,
                intervals: [250, 500, 1000],
              })
              .toBeGreaterThan(1000);
          } else if (file.mode === "binary")
            await expect(
              page.getByTestId("file-content-viewer-binary-fallback"),
            ).toBeVisible();
          else if (file.mode === "empty") {
            await expect(
              page
                .getByTestId("files-tab-content")
                .getByText(label("FILES$EMPTY_FILE")),
            ).toBeVisible();
          } else
            await expect(
              page.getByTestId("file-content-viewer-unsupported-document"),
            ).toContainText(file.mode);
          const [download] = await Promise.all([
            page.waitForEvent("download"),
            page.getByTestId("files-tab-download").click(),
          ]);
          expect(download.suggestedFilename()).toBe(file.name);
          const bytes = await readFile((await download.path())!);
          expect(bytes.equals(file.bytes), "byte-for-byte " + file.name).toBe(
            true,
          );
          await capturePlatformEvidence(page, `workspace-file-${file.name}`, {
            mode: file.mode,
            byteExactDownload: true,
          });
        },
      );
    }
  } finally {
    expect((await page.request.delete(base, { headers })).ok()).toBe(true);
  }
});
