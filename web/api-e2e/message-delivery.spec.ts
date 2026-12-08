import { randomUUID } from "node:crypto";
import { expect, login, test } from "../e2e/fixtures";
import { removeSandbox } from "../e2e/sandbox-fixtures";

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
  const counts = async (path = "events/search") => {
    const res = await page.request.get(`${api}/${path}?limit=100`);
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
  const clientOverride = await page.request.post("/api/conversations", {
    headers,
    data: { executor_id: "codex" },
  });
  expect(clientOverride.status()).toBe(422);
  await expect(
    await page.request.post("/api/conversations", {
      headers,
      data: { conversation_id: cid },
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
    expect(await counts("history")).toEqual([1, 1, 1]);
    expect((await page.request.get(`${api}/events/count`)).status()).toBe(503);
    for (const response of await Promise.all([send(), send()]))
      await expect(response).toBeOK();
    expect(await counts()).toEqual([1, 1, 1]);
  } finally {
    await expect(await page.request.delete(api, { headers })).toBeOK();
  }
});

for (const stopped of [false, true]) {
  test(`keyed replay recovers a saved but unstarted first turn${stopped ? " after sandbox restart" : ""}`, async ({
    page,
  }) => {
    const headers = {
      "X-CSRF-Token": (await login(page, "chatuser")).csrfToken,
    };
    const id = randomUUID();
    const marker = `REPLAY-${id.slice(0, 8)}`;
    const api = `/api/conversations/${id}`;
    const payload = {
      role: "user",
      content: [
        { type: "text", text: `Reply only with ${marker}. Do not use tools.` },
      ],
    };
    await expect(
      await page.request.post("/api/conversations", {
        headers,
        data: { conversation_id: id },
        timeout: 120_000,
      }),
    ).toBeOK();
    try {
      // Save exactly what the interrupted request left behind, through the real engine.
      await expect(
        await page.request.post(`${api}/events`, {
          headers,
          data: { ...payload, run: false },
        }),
      ).toBeOK();
      const snapshot = await page.request.get(`${api}/history`, {
        params: { kind: "MessageEvent", source: "user" },
      });
      await expect(snapshot).toBeOK();
      const [saved] = (await snapshot.json()).items;
      expect(saved.id).toBeTruthy();
      if (stopped) await removeSandbox(page.request, headers, id);
      const send = () =>
        page.request.post(`${api}/events`, {
          headers,
          data: { ...payload, client_message_id: saved.id, run: true },
          timeout: 120_000,
        });
      for (const sent of await Promise.all([send(), send(), send()]))
        await expect(sent).toBeOK();
      const outcome = async () => {
        const result = await page.request.get(`${api}/history`);
        await expect(result).toBeOK();
        const { items } = (await result.json()) as {
          items: Array<{
            id: string;
            kind: string;
            source?: string;
            key?: string;
            value?: string;
            tool_name?: string;
            llm_message?: unknown;
            action?: unknown;
          }>;
        };
        return {
          messages: items
            .filter((e) => e.kind === "MessageEvent" && e.source === "user")
            .map((e) => e.id),
          finished: items.filter(
            (e) => e.key === "execution_status" && e.value === "finished",
          ).length,
          replies: items.some(
            (e) =>
              e.source === "agent" &&
              JSON.stringify(e.llm_message ?? e.action ?? "").includes(marker),
          ),
        };
      };
      await expect
        .poll(outcome, { timeout: 120_000 })
        .toEqual({ messages: [saved.id], finished: 1, replies: true });
      await expect(await send()).toBeOK();
      expect(await outcome()).toEqual({
        messages: [saved.id],
        finished: 1,
        replies: true,
      });
    } finally {
      await expect(await page.request.delete(api, { headers })).toBeOK();
    }
  });
}
