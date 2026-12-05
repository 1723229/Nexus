import { randomUUID } from "node:crypto";
import { expect, login, test } from "../e2e/fixtures";

test("concurrent delivery and replay after sandbox recovery reuse the saved turn", async ({
  page,
}) => {
  const { csrfToken } = await login(page, "chatuser");
  const headers = { "X-CSRF-Token": csrfToken };
  const cid = randomUUID(),
    key = randomUUID();
  const api = `/api/conversations/${cid}`;
  const payload = {
    client_message_id: key,
    role: "user",
    run: true,
    content: [{ type: "text", text: `Reply only with ${key}.` }],
  };
  const send = () =>
    page.request.post(`${api}/events`, {
      headers,
      data: payload,
      timeout: 120_000,
    });
  const counts = async () => {
    const res = await page.request.get(`${api}/events/search?limit=100`);
    await expect(res).toBeOK();
    const { items } = (await res.json()) as {
      items: {
        kind: string;
        id: string;
        source?: string;
        tool_name?: string;
      }[];
    };
    return [
      items.filter((e) => e.source === "user").length,
      items.filter((e) => e.source === "user" && e.id === key).length,
      items.filter(
        (e) => e.kind === "ObservationEvent" && e.tool_name === "finish",
      ).length,
    ];
  };
  const missingAdapter = await page.request.post("/api/conversations", {
    headers,
    data: {},
  });
  expect(missingAdapter.status()).toBe(422);
  await expect(
    await page.request.post("/api/conversations", {
      headers,
      data: { conversation_id: cid, tags: { acpserver: "claude-code" } },
      timeout: 120_000,
    }),
  ).toBeOK();
  try {
    for (const response of await Promise.all([send(), send()]))
      await expect(response).toBeOK();
    await expect.poll(counts, { timeout: 120_000 }).toEqual([1, 1, 1]);
    const conflict = await page.request.post(`${api}/events`, {
      headers,
      data: {
        ...payload,
        content: [{ type: "text", text: "Changed content" }],
      },
    });
    expect(conflict.status()).toBe(409);
    const stop = await page.request.post(`${api}/runtime/stop`, { headers });
    expect(stop.status()).toBe(204);
    await expect(await send()).toBeOK();
    expect(await counts()).toEqual([1, 1, 1]);
  } finally {
    await expect(await page.request.delete(api, { headers })).toBeOK();
  }
});
