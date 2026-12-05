import { randomUUID } from "node:crypto";
import { expect, login, sandboxContainerId, test } from "./fixtures";

type EventRecord = {
  kind: string;
  title?: string;
  raw_input?: unknown;
  status?: string;
  tool_call_id?: string;
  source?: string;
  llm_message?: unknown;
  tool_name?: string;
  action?: { message?: string };
};

for (const provider of ["codex", "claude-code"] as const) {
  test(`${provider}: interrupt a live tool, replace its turn, resume and reopen after stopping the runtime`, async ({
    page,
  }) => {
    const { csrfToken } = await login(page, "chatuser");
    const headers = { "X-CSRF-Token": csrfToken };
    const id = randomUUID();
    const api = `/api/conversations/${id}`;
    const created = await page.request.post("/api/conversations", {
      headers,
      data: { conversation_id: id, tags: { acpserver: provider } },
      timeout: 120000,
    });
    await expect(created).toBeOK();
    const events = async (): Promise<EventRecord[]> => {
      const response = await page.request.get(`${api}/events/search?limit=100`);
      await expect(response).toBeOK();
      return (await response.json()).items;
    };
    const state = async () => {
      const response = await page.request.get(api);
      await expect(response).toBeOK();
      return response.json();
    };
    const send = async (text: string) => {
      await page.getByTestId("chat-input").fill(text);
      await page.getByTestId("submit-button").click();
    };
    async function action(control: string, endpoint: string) {
      const [response] = await Promise.all([
        page.waitForResponse(
          (r) =>
            new URL(r.url()).pathname === api + endpoint &&
            r.request().method() === "POST",
          { timeout: 90000 },
        ),
        page.getByTestId(control).click(),
      ]);
      expect(response.status()).toBe(endpoint === "/runtime/stop" ? 204 : 200);
    }
    async function interrupt(marker: string) {
      const previous = new Set((await events()).map((e) => e.tool_call_id));
      await send(
        `Run sleep 20 in the foreground terminal. After normal completion reply exactly ${marker}. If interrupted discard this request.`,
      );
      let calls: string[] = [];
      await expect
        .poll(
          async () => {
            calls = (await events())
              .filter(
                (e) =>
                  e.kind === "ACPToolCallEvent" &&
                  !!e.tool_call_id &&
                  !previous.has(e.tool_call_id) &&
                  ["pending", "in_progress"].includes(e.status ?? "") &&
                  (JSON.stringify(e.raw_input ?? {}).includes("sleep 20") ||
                    /^(Terminal|Bash)$/i.test(e.title ?? "")),
              )
              .map((e) => e.tool_call_id!);
            return calls.length;
          },
          { timeout: 90000 },
        )
        .toBeGreaterThan(0);
      await action("stop-button", "/interrupt");
      await expect
        .poll(async () => (await state()).execution_status)
        .toBe("paused");
      return calls;
    }
    try {
      await page.goto(`/conversations/${id}`);
      const old = "CANCEL-" + id.slice(0, 8);
      const replacement = "FRESH-" + id.slice(-8);
      const question = `New independent request. Reply with only ${replacement}. No tools.`;
      const oldIds = await test.step("interrupt a live terminal action", () =>
        interrupt(old));
      await send(question);
      await expect(
        page
          .getByTestId("agent-message")
          .filter({ hasText: replacement })
          .last()
          .getByTestId("read-aloud"),
      ).toBeVisible({ timeout: 120000 });
      await interrupt("SECOND-" + id.slice(-8));
      await test.step("resume the paused agent from its play button", () =>
        action("play-button", "/run"));
      await expect
        .poll(async () => (await state()).execution_status, { timeout: 120000 })
        .toBe("finished");
      const log = await events();
      const boundary = log.findIndex(
        (e) =>
          e.source === "user" &&
          JSON.stringify(e.llm_message ?? {}).includes(question),
      );
      expect(boundary).toBeGreaterThanOrEqual(0);
      const subsequent = log.slice(boundary + 1);
      expect(
        subsequent.some(
          (e) => e.tool_call_id && oldIds.includes(e.tool_call_id),
        ),
      ).toBe(false);
      expect(
        subsequent.some(
          (e) => e.tool_name === "finish" && e.action?.message?.trim() === old,
        ),
      ).toBe(false);

      await test.step("select a different advertised model and thinking effort and read them from the engine", async () => {
        const trigger = page.getByTestId("chat-input-llm-model");
        await trigger.click();
        const options = page.locator(
          '[data-testid^="chat-input-acp-model-option-"]',
        );
        // The runtime publishes its model list after the first ACP turn.
        // The open menu reads that snapshot on the 30-second metrics refresh.
        await expect(options.first()).toBeVisible({ timeout: 35_000 });
        const ids = await options.evaluateAll((els) =>
          els.map((e) =>
            (e as HTMLElement).dataset.testid!.replace(
              "chat-input-acp-model-option-",
              "",
            ),
          ),
        );
        const before = await state();
        const choices = ids.filter((item) => item !== before.current_model_id);
        const model =
          provider === "codex"
            ? (choices.find((item) => item.startsWith("gpt")) ?? choices[0])
            : (choices.find((item) => item === "sonnet") ?? choices[0]);
        expect(model).toBeTruthy();
        await action(
          "chat-input-acp-model-option-" + model,
          "/switch_acp_model",
        );
        await expect
          .poll(async () => (await state()).current_model_id)
          .toBe(model);
        await trigger.click();
        const efforts = page.locator(
          '[data-testid^="chat-input-acp-effort-option-"]',
        );
        await expect(efforts.first()).toBeVisible();
        const current = (await state()).current_effort;
        const effort = (
          await efforts.evaluateAll((nodes) =>
            nodes.map((n) =>
              (n as HTMLElement).dataset.testid!.replace(
                "chat-input-acp-effort-option-",
                "",
              ),
            ),
          )
        ).find((item) => item !== current);
        expect(effort).toBeTruthy();
        await action(
          "chat-input-acp-effort-option-" + effort,
          "/switch_acp_effort",
        );
        await expect
          .poll(async () => (await state()).current_effort)
          .toBe(effort);
      });
      await test.step("stop the runtime in the status menu, then reopen the same persisted conversation", async () => {
        // Read only this test's container from the isolated deployment's Docker daemon.
        const containerId = () => sandboxContainerId(id);
        const previousContainer = containerId();
        expect(previousContainer).toMatch(/^[a-f0-9]+$/);
        await page.getByTestId("server-status-menu-trigger").click();
        await action("stop-server-button", "/runtime/stop");
        // The gateway answers an engine read with 503 when there is no live runtime.
        expect((await page.request.get(api + "/events/count")).status()).toBe(
          503,
        );
        await expect.poll(containerId).toBe("");
        await page.goto(`/conversations/${id}`);
        await expect(
          page
            .getByTestId("agent-message")
            .filter({ hasText: replacement })
            .last(),
        ).toBeVisible({ timeout: 120000 });
        expect((await events()).length).toBeGreaterThanOrEqual(log.length);
        expect(containerId()).toMatch(/^[a-f0-9]+$/);
        expect(containerId()).not.toBe(previousContainer);
      });
    } finally {
      await expect(await page.request.delete(api, { headers })).toBeOK();
    }
  });
}
