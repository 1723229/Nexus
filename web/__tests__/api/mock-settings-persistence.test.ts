import { http, HttpResponse } from "msw";
import { server } from "#/mocks/node";
import {
  SETTINGS_HANDLERS,
  resetTestHandlersMockSettings,
} from "#/mocks/settings-handlers";
import { beforeEach, describe, expect, it } from "vitest";

const root = "http://localhost:3000";
const patch = (data: unknown) =>
  fetch(root + "/api/settings", {
    method: "PATCH",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(data),
  });
beforeEach(() => {
  resetTestHandlersMockSettings();
  server.resetHandlers(
    ...SETTINGS_HANDLERS,
    http.all("*", () => new HttpResponse(null, { status: 404 })),
  );
});
describe("personal preferences persistence", () => {
  it("stores memory and merges account preferences across calls", async () => {
    expect(
      (
        await patch({
          agent_settings_diff: { agent_context: { load_memory: true } },
        })
      ).ok,
    ).toBe(true);
    await patch({
      misc_settings_diff: { app_preferences: { language: "fr" } },
    });
    const result = await patch({
      misc_settings_diff: {
        app_preferences: { enable_sound_notifications: true },
      },
    });
    expect(await result.json()).toEqual({
      agent_settings: { agent_context: { load_memory: true } },
      conversation_settings: {},
      misc_settings: {
        app_preferences: { language: "fr", enable_sound_notifications: true },
      },
    });
    resetTestHandlersMockSettings();
    expect(
      (await (await fetch(root + "/api/settings")).json()).misc_settings
        .app_preferences,
    ).toEqual({});
  });
  it("refuses model and credential writes and keeps secret-bearing fields out of reads", async () => {
    for (const payload of [
      { active_profile: "old" },
      { agent_settings_diff: { llm: { api_key: "test-key" } } },
      { misc_settings_diff: { app_preferences: { title_llm_profile: "old" } } },
      {},
    ])
      expect((await patch(payload)).status).toBe(422);
    const read = await (
      await fetch(root + "/api/settings", {
        headers: { "X-Expose-Secrets": "plaintext" },
      })
    ).json();
    expect(read.agent_settings).toEqual({
      agent_context: { load_memory: false },
    });
  });
  it("keeps retired profile and secret endpoints unreachable", async () => {
    for (const path of [
      "/api/profiles",
      "/api/settings/secrets",
      "/api/v1/settings",
      "/extra/api/settings",
    ])
      expect((await fetch(root + path)).status).toBe(404);
  });
});
