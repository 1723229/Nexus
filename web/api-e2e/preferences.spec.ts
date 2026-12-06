import { randomUUID } from "node:crypto";
import { expect, test, type APIRequestContext } from "@playwright/test";

async function disposable(api: APIRequestContext) {
  const username = "pref" + randomUUID().replaceAll("-", "").slice(0, 14);
  const password = "Qa9!" + randomUUID();
  const signup = await api.post("/api/v1/users/", {
    data: {
      username,
      name: username,
      password,
      email: username + "@example.org",
    },
  });
  expect(signup.status()).toBe(201);
  const signedIn = await api.post("/api/v1/auth/login", {
    form: { username, password },
  });
  expect(signedIn.status()).toBe(200);
  return {
    username,
    headers: { "X-CSRF-Token": (await signedIn.json()).csrf_token },
  };
}

test("personal preferences, provider ownership and executor isolation", async ({
  request,
  playwright,
  baseURL,
}) => {
  const other = await playwright.request.newContext({ baseURL });
  const owner = await disposable(request);
  const { headers } = owner;
  let outsider: Awaited<ReturnType<typeof disposable>> | undefined;
  const key = `test-only-${randomUUID()}`;
  try {
    outsider = await disposable(other);
    for (const path of [
      "/api/executors",
      "/api/execution-policy",
      "/api/model-providers?scope=global",
      "/api/model-routes?scope=global",
    ]) {
      expect((await request.get(path)).status()).toBe(403);
    }
    for (const path of [
      "/api/profiles",
      "/api/agent-profiles",
      "/api/meta-profiles",
      "/api/llm/provider-connections",
      "/api/settings/secrets",
      "/api/model-endpoints/status",
    ]) {
      expect((await request.get(path)).status()).toBe(404);
    }
    const fields = {
      name: "QA provider",
      protocol: (
        await (await request.get("/api/model-routes?scope=personal")).json()
      ).protocols[0],
      base_url: "https://provider.example/v1",
    };
    const made = await request.post("/api/model-providers", {
      headers,
      data: { ...fields, scope: "personal", api_key: key },
    });
    expect(made.status()).toBe(201);
    expect((await made.text()).includes(key)).toBe(false);
    const provider = await made.json();
    const path = `/api/model-providers/${provider.id}`;
    expect(await (await other.get("/api/model-providers")).json()).toEqual([]);
    expect(
      (
        await other.put(path, {
          headers: outsider.headers,
          data: { ...fields, name: "stranger", expected_revision: 1 },
        })
      ).status(),
    ).toBe(404);
    const edited = await request.put(path, {
      headers,
      data: { ...fields, name: "QA renamed", expected_revision: 1 },
    });
    expect(edited.status()).toBe(200);
    expect((await edited.json()).revision).toBe(2);
    const route = await request.post("/api/model-routes", {
      headers,
      data: { provider_id: provider.id, model: "fixture-model" },
    });
    expect(route.status()).toBe(201);
    const routeId = (await route.json()).id;
    expect(
      (
        await request.post(`/api/model-routes/${routeId}/activate`, {
          headers,
          data: { expected_revision: 1, expected_policy_revision: 1 },
        })
      ).status(),
    ).toBe(409);
    expect(
      (
        await request.delete(
          `/api/model-routes/${routeId}?expected_revision=1`,
          { headers },
        )
      ).status(),
    ).toBe(204);
    expect(
      (
        await request.delete(path + "?expected_revision=1", { headers })
      ).status(),
    ).toBe(409);
    expect(
      (
        await request.delete(path + "?expected_revision=2", { headers })
      ).status(),
    ).toBe(204);
    expect(
      (
        await request.patch("/api/settings", {
          headers,
          data: {
            agent_settings_diff: { agent_context: { load_memory: true } },
          },
        })
      ).status(),
    ).toBe(200);
    expect(
      (await (await other.get("/api/settings")).json()).agent_settings
        .agent_context.load_memory,
    ).toBe(false);
    for (const patch of [
      { active_profile: "mine" },
      { agent_settings_diff: { acp_server: "codex" } },
      { agent_settings_diff: { mcp_config: {} } },
    ]) {
      expect(
        (
          await request.patch("/api/settings", { headers, data: patch })
        ).status(),
      ).toBe(422);
    }
  } finally {
    try {
      if (outsider)
        expect(
          (
            await other.delete("/api/v1/users/" + outsider.username, {
              headers: outsider.headers,
            })
          ).status(),
        ).toBe(200);
    } finally {
      await other.dispose();
      expect(
        (
          await request.delete("/api/v1/users/" + owner.username, { headers })
        ).status(),
      ).toBe(200);
    }
  }
});
