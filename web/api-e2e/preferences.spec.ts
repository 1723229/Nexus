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

test("private preferences, profiles, secret values and retired MCP writes", async ({
  request,
  playwright,
  baseURL,
}) => {
  const other = await playwright.request.newContext({ baseURL });
  const owner = await disposable(request);
  let outsider: Awaited<ReturnType<typeof disposable>> | undefined;
  const { headers } = owner;
  const name = "qa-" + randomUUID().slice(0, 8);
  const key = "qa-fixture-" + randomUUID();
  const get = async (path: string) => {
    const res = await request.get(path);
    expect(res.status()).toBe(200);
    return res.json();
  };
  const post = async (path: string, data?: unknown) => {
    const res = await request.post(path, { headers, data });
    expect([200, 201]).toContain(res.status());
    return res.json();
  };
  try {
    outsider = await disposable(other);
    await test.step("create, edit and remove a provider connection without serializing its key", async () => {
      const path = "/api/llm/provider-connections";
      const v = await post(path, { display_name: name, api_key: key });
      expect(v.api_key_set).toBe(true);
      expect(JSON.stringify(v).includes(key)).toBe(false);
      expect((await get(path)).some((c: { id: string }) => c.id === v.id)).toBe(
        true,
      );
      expect(
        (await (await other.get(path)).json()).some(
          (c: { id: string }) => c.id === v.id,
        ),
      ).toBe(false);
      const edited = await request.patch(path + "/" + v.id, {
        headers,
        data: { display_name: name + " updated" },
      });
      expect(edited.status()).toBe(200);
      const listed = await get(path);
      expect(
        listed.find((c: { id: string }) => c.id === v.id)?.display_name,
      ).toBe(name + " updated");
      expect(JSON.stringify(listed).includes(key)).toBe(false);
      expect(
        (await request.delete(path + "/" + v.id, { headers })).status(),
      ).toBe(200);
      expect((await get(path)).some((c: { id: string }) => c.id === v.id)).toBe(
        false,
      );
    });

    await test.step("LLM profile validation, activation, stable rename and delete", async () => {
      const path = "/api/profiles/" + name,
        renamed = name + "-new";
      const llm = {
        model: "openai/qa-profile-test",
        base_url: "http://127.0.0.1:9/v1",
        api_key: key,
      };
      await post(path, { llm });
      const catalog = await get("/api/profiles");
      expect(catalog.profiles).toEqual(expect.arrayContaining([expect.objectContaining({ name, model: llm.model })]));
      expect(JSON.stringify(catalog).includes(key)).toBe(false);
      expect((await get(path)).config.model).toBe(llm.model);
      expect(JSON.stringify(await get(path)).includes(key)).toBe(false);
      expect((await other.get(path)).status()).toBe(404);
      expect(
        (
          await request.post(path + "/validate", { headers, data: {} })
        ).status(),
      ).toBe(422);
      const validation = await post(path + "/validate", { llm });
      expect(validation.valid).toBe(false);
      expect(validation.error).toBeTruthy();
      expect(JSON.stringify(validation).includes(key)).toBe(false);
      expect((await post(path + "/activate")).name).toBe(name);
      expect((await get("/api/settings")).active_profile).toBe(name);
      await post(path + "/rename", { new_name: renamed });
      expect((await request.get(path)).status()).toBe(404);
      expect((await get("/api/profiles/" + renamed)).config.model).toBe(
        llm.model,
      );
      expect((await get("/api/settings")).active_profile).toBe(renamed);
      expect(
        (
          await request.delete("/api/profiles/" + renamed, { headers })
        ).status(),
      ).toBe(200);
      expect((await request.get("/api/profiles/" + renamed)).status()).toBe(
        404,
      );
    });

    await test.step("materialize an agent profile, activate by ID, rename and remove", async () => {
      const path = "/api/agent-profiles/" + name,
        renamed = name + "-agent";
      await post(path, { agent_kind: "acp", acp_server: "claude-code", name });
      const { profile } = await get(path);
      expect(profile.id).toBeTruthy();
      expect(
        (await get("/api/agent-profiles")).profiles.some(
          (p: { name: string }) => p.name === name,
        ),
      ).toBe(true);
      expect((await other.get(path)).status()).toBe(404);
      const materialized = await post(path + "/materialize", {});
      expect(materialized).toMatchObject({
        agent_kind: "acp",
        valid: true,
        errors: [],
      });
      const activated = await post(
        "/api/agent-profiles/" + profile.id + "/activate",
      );
      expect(activated.id).toBe(profile.id);
      expect((await get("/api/settings")).active_agent_profile_id).toBe(
        profile.id,
      );
      await post(path + "/rename", { new_name: renamed });
      expect((await get("/api/agent-profiles/" + renamed)).profile.id).toBe(
        profile.id,
      );
      expect(
        (
          await request.delete("/api/agent-profiles/" + renamed, { headers })
        ).status(),
      ).toBe(200);
      expect((await get("/api/settings")).active_agent_profile_id).not.toBe(
        profile.id,
      );
      expect(
        (await request.get("/api/agent-profiles/" + renamed)).status(),
      ).toBe(404);
    });

    await test.step("list, read, activate and remove the account's meta profile", async () => {
      const path = "/api/meta-profiles/" + name;
      await post(path, {
        classifier_model: "qa-classifier",
        classes: [{ description: "paperwork", model: "qa-model" }],
      });
      expect((await get(path)).config.classifier_model).toBe("qa-classifier");
      expect(
        (await get("/api/meta-profiles")).meta_profiles.some(
          (p: { name: string }) => p.name === name,
        ),
      ).toBe(true);
      expect((await other.get(path)).status()).toBe(404);
      const { agent_settings } = await get("/api/settings");
      const activation = await post(path + "/activate");
      expect(activation.name).toBe(name);
      const active = (await get("/api/meta-profiles")).active_meta_profile;
      expect(activation.applied).toBe(agent_settings.agent_kind !== "acp");
      expect(active).toBe(activation.applied ? name : null);
      expect((await request.delete(path, { headers })).status()).toBe(200);
      expect((await request.get(path)).status()).toBe(404);
    });

    await test.step("secret metadata omits values, owner lookup works and a different account cannot read them", async () => {
      const list = "/api/settings/secrets",
        secretName = "QA_PREFERENCE",
        path = list + "/" + secretName;
      expect((await request.get(path)).status()).toBe(404);
      for (const [n, value] of [key, key + "-next"].entries()) {
        const written = await request.put(list, {
          headers,
          data: { name: secretName, value, description: "Fixture " + n },
        });
        expect(written.status()).toBe(200);
        expect((await written.text()).includes(value)).toBe(false);
        const metadata = await get(list);
        expect(
          metadata.secrets.find((s: { name: string }) => s.name === secretName)
            ?.description,
        ).toBe("Fixture " + n);
        expect(JSON.stringify(metadata).includes(value)).toBe(false);
        const actual = await request.get(path);
        expect(actual.status()).toBe(200);
        expect((await actual.text()) === value).toBe(true);
        expect((await other.get(path)).status()).toBe(404);
      }
      expect((await request.delete(path, { headers })).ok()).toBe(true);
      expect((await request.get(path)).status()).toBe(404);
    });

    await test.step("legacy settings MCP mutations stay unavailable", async () => {
      for (const method of ["POST", "PATCH", "DELETE"]) {
        const resp = await request.fetch("/api/settings/mcp/" + name, {
          method,
          headers,
          data: {},
        });
        expect(resp.status()).toBe(404);
      }
    });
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
