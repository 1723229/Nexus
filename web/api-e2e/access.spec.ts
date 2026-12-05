import { randomUUID } from "node:crypto";
import { execFileSync } from "node:child_process";
import { request, type APIRequestContext } from "@playwright/test";
import { expect, login, test } from "../e2e/fixtures";

const users = "/api/v1/users/",
  roles = "/api/v1/roles/",
  keys = "/api/v1/api-keys/";
function fixtureSql(statement: string) {
  const container = process.env.NEXUS_E2E_PG_CONTAINER;
  if (!container)
    throw Error(
      "Set NEXUS_E2E_PG_CONTAINER to the dedicated postgres fixture (Docker label nexus.qa).",
    );
  const metadata = JSON.parse(
    execFileSync(
      "docker",
      ["inspect", "--format", "{{json .Config.Labels}}", container],
      { encoding: "utf8" },
    ),
  );
  if (!metadata?.["nexus.qa"])
    throw Error("Fixture database is missing the nexus.qa label");
  return execFileSync(
    "docker",
    [
      "exec",
      "-i",
      container,
      "psql",
      "-X",
      "-v",
      "ON_ERROR_STOP=1",
      "-U",
      process.env.NEXUS_E2E_PG_USER ?? "qa",
      "-d",
      process.env.NEXUS_E2E_PG_DB ?? "qa",
      "-At",
    ],
    { input: statement, encoding: "utf8" },
  ).trim();
}
async function checkJson(api: APIRequestContext, url: string, status = 200) {
  const r = await api.get(url);
  expect(r.status(), url).toBe(status);
  return r.json();
}

test("API user lifecycle, role permissions, per-key budgets and per-tier rate limits", async ({
  page,
  baseURL,
}) => {
  if (!baseURL) throw Error("Set the dedicated platform URL");
  const admin = await login(page, "admin"),
    root = page.request,
    ah = { "X-CSRF-Token": admin.csrfToken };
  const suffix = randomUUID().replaceAll("-", "").slice(0, 12),
    username = "qaacl" + suffix,
    email = username + "@example.org",
    password = "Qa9!" + randomUUID();
  const tier = "qa-access-" + suffix,
    rule = "qa-budget-" + suffix,
    role = "qa-role-" + suffix;
  const mine = await request.newContext({ baseURL }),
    keyClient = await request.newContext({ baseURL });
  const tagUri = users + username;
  let userCreated = false,
    keyId: number | undefined,
    roleId: number | undefined,
    tierCreated = false;
  try {
    const reg = await mine.post(users, {
      data: { username, name: username, email, password },
    });
    expect(reg.status()).toBe(201);
    userCreated = true;
    const logged = await mine.post("/api/v1/auth/login", {
      form: { username, password },
    });
    expect(logged.ok()).toBe(true);
    const h = { "X-CSRF-Token": (await logged.json()).csrf_token };
    const me = await checkJson(mine, users + "me");
    expect(me.username).toBe(username);
    await test.step("read and edit the authenticated profile and query account lists", async () => {
      expect(
        (
          await mine.patch(tagUri, {
            headers: h,
            data: { name: "Review " + suffix },
          })
        ).status(),
      ).toBe(200);
      expect((await checkJson(mine, tagUri)).name).toBe("Review " + suffix);
      expect((await checkJson(mine, users + "me")).id).toBe(me.id);
      expect(
        (await checkJson(root, users + "active-and-inactive/" + username))
          .is_deleted,
      ).toBe(false);
      expect((await checkJson(root, users)).data).toBeInstanceOf(Array);
      expect(await checkJson(mine, "/api/v1/auth/me")).toMatchObject({
        username,
        user_id: me.id,
        is_superuser: false,
      });
    });
    await test.step("grant and revoke an actual permission through an isolated role", async () => {
      const all = await checkJson(root, "/api/v1/permissions");
      expect(Object.values(all.permissions).flat()).toContain("user.read");
      const r = await root.post(roles, {
        headers: ah,
        data: { name: role, permissions: [] },
      });
      expect(r.status()).toBe(201);
      roleId = (await r.json()).id;
      const uri = roles + roleId;
      expect((await checkJson(root, uri)).name).toBe(role);
      expect(
        (
          await root.patch(uri, {
            headers: ah,
            data: { description: "updated " + suffix },
          })
        ).status(),
      ).toBe(200);
      expect((await checkJson(root, uri)).description).toBe(
        "updated " + suffix,
      );
      expect(
        (
          await root.put(uri + "/permissions", {
            headers: ah,
            data: { permissions: ["user.read"] },
          })
        ).status(),
      ).toBe(200);
      expect(
        (await root.post(uri + "/users/" + me.id, { headers: ah })).status(),
      ).toBe(201);
      expect(
        (await checkJson(mine, "/api/v1/permissions/me")).permissions,
      ).toContain("user.read");
      expect(
        (await checkJson(root, users + me.id + "/roles")).some(
          (item: { id: number }) => item.id === roleId,
        ),
      ).toBe(true);
      expect(
        (await checkJson(root, roles)).data.some(
          (item: { id: number }) => item.id === roleId,
        ),
      ).toBe(true);
    });
    await test.step("issue, use, update, account for and revoke a verified user's API key", async () => {
      const payload = { name: "qa-key-" + suffix, permissions: ["user.read"] };
      expect(
        (await mine.post(keys, { headers: h, data: payload })).status(),
      ).toBe(403);
      // Email delivery is not part of this platform's acceptance; mark the address verified directly.
      fixtureSql(
        `UPDATE user_account SET email_verified = true WHERE username = '${username}';`,
      );
      const r = await mine.post(keys, { headers: h, data: payload });
      expect(r.status()).toBe(201);
      const created = await r.json();
      keyId = created.id;
      expect(Number.isInteger(keyId)).toBe(true);
      const credential = created.api_key;
      expect(typeof credential).toBe("string");
      const uri = keys + keyId;
      const meta = await checkJson(mine, uri);
      expect(meta.name).toBe(payload.name);
      expect(JSON.stringify(meta).includes(credential)).toBe(false);
      expect(
        (await checkJson(mine, keys)).data.some(
          (item: { id: number }) => item.id === keyId,
        ),
      ).toBe(true);
      const header = { "X-API-Key": credential };
      const principal = await keyClient.get(users + "me", { headers: header });
      expect(principal.status()).toBe(200);
      expect((await principal.json()).id).toBe(me.id);
      expect(
        (
          await mine.patch(uri, {
            headers: h,
            data: {
              name: "updated-key-" + suffix,
              usage_limits: { requests_per_minute: 2 },
            },
          })
        ).status(),
      ).toBe(200);
      expect(
        (await checkJson(mine, uri)).usage_limits.requests_per_minute,
      ).toBe(2);
      const reads = [];
      for (let i = 0; i < 3; i++)
        reads.push(
          (await keyClient.get(users + "me", { headers: header })).status(),
        );
      expect(reads).toContain(429);
      expect(
        (await checkJson(mine, uri + "/usage")).data.length,
      ).toBeGreaterThan(0);
      const stats = await checkJson(mine, uri + "/analytics");
      expect(stats.api_key_id).toBe(keyId);
      expect(stats.successful_requests).toBeGreaterThan(0);
      const summary = await checkJson(mine, keys + "summary/user");
      expect(summary).toMatchObject({
        user_id: me.id,
        total_keys: 1,
        active_keys: 1,
      });
      expect(summary.total_requests).toBeGreaterThan(0);
      expect((await mine.delete(uri, { headers: h })).status()).toBe(204);
      keyId = undefined;
      expect(
        (await keyClient.get(users + "me", { headers: header })).status(),
      ).toBe(401);
    });
    await test.step("assign a disposable tier, observe its route quota and change its rule", async () => {
      fixtureSql(
        "BEGIN; INSERT INTO user_tier(name,created_at,is_deleted) VALUES ('" +
          tier +
          "',now(),false); INSERT INTO user_rate_limit(tier_id,name,path,\"limit\",period,created_at,is_deleted) SELECT id,'" +
          rule +
          "','/api/v1/permissions/me',3,60,now(),false FROM user_tier WHERE name='" +
          tier +
          "'; COMMIT;",
      );
      tierCreated = true;
      const ts = "/api/v1/tiers/",
        rules = "/api/v1/rate-limits/";
      const seeded = await checkJson(root, ts + tier);
      expect(seeded.name).toBe(tier);
      expect(
        (await checkJson(root, ts)).data.some(
          (x: { name: string }) => x.name === tier,
        ),
      ).toBe(true);
      expect(
        (
          await root.patch(tagUri + "/tier", {
            headers: ah,
            data: { tier_id: seeded.id },
          })
        ).status(),
      ).toBe(200);
      expect(JSON.stringify(await checkJson(mine, tagUri + "/tier"))).toContain(
        tier,
      );
      expect(
        JSON.stringify(await checkJson(mine, tagUri + "/rate-limits")),
      ).toContain("/api/v1/permissions/me");
      expect(
        (await checkJson(root, rules)).data.some(
          (x: { name: string }) => x.name === rule,
        ),
      ).toBe(true);
      const statuses = [];
      for (let i = 0; i < 4; i++)
        statuses.push((await mine.get("/api/v1/permissions/me")).status());
      expect(statuses).toContain(429);
      expect(
        (
          await root.patch(rules + rule, { headers: ah, data: { limit: 100 } })
        ).status(),
      ).toBe(200);
      expect((await checkJson(root, rules + rule)).limit).toBe(100);
      expect((await mine.get("/api/v1/permissions/me")).status()).toBe(200);
      expect((await root.delete(rules + rule, { headers: ah })).status()).toBe(
        200,
      );
      expect((await root.get(rules + rule)).status()).toBe(404);
    });
    await test.step("change a verified account password and reauthenticate", async () => {
      const url = "/api/v1/auth/change-password",
        next = "Qb8!" + randomUUID();
      expect(
        (
          await mine.post(url, {
            headers: h,
            data: { current_password: next, new_password: next },
          })
        ).status(),
      ).toBe(401);
      expect(
        (
          await mine.post(url, {
            headers: h,
            data: { current_password: password, new_password: next },
          })
        ).status(),
      ).toBe(200);
      expect(
        (
          await mine.post("/api/v1/auth/login", {
            form: { username, password },
          })
        ).status(),
      ).toBe(401);
      const valid = await mine.post("/api/v1/auth/login", {
        form: { username, password: next },
      });
      expect(valid.status()).toBe(200);
      h["X-CSRF-Token"] = (await valid.json()).csrf_token;
      expect((await checkJson(mine, users + "me")).id).toBe(me.id);
    });
    await test.step("remove role membership, deactivate and delete the fixture user", async () => {
      expect(
        (
          await root.delete(roles + roleId + "/users/" + me.id, { headers: ah })
        ).status(),
      ).toBe(200);
      expect(
        (await checkJson(mine, "/api/v1/permissions/me")).permissions,
      ).not.toContain("user.read");
      expect(
        (await root.delete(roles + roleId, { headers: ah })).status(),
      ).toBe(200);
      expect((await root.get(roles + roleId)).status()).toBe(404);
      roleId = undefined;
      expect((await root.delete(tagUri, { headers: ah })).status()).toBe(200);
      expect((await mine.get(users + "me")).status()).toBe(401);
      expect(
        (await checkJson(root, users + "active-and-inactive/" + username))
          .is_deleted,
      ).toBe(true);
      expect(
        (await root.delete(users + "db/" + username, { headers: ah })).status(),
      ).toBe(200);
      userCreated = false;
      expect(
        (await root.get(users + "active-and-inactive/" + username)).status(),
      ).toBe(404);
    });
  } finally {
    if (keyId) {
      const res = await mine.get("/api/v1/auth/check-auth");
      if ((await res.json()).authenticated) {
        const ct = await mine.post("/api/v1/auth/csrf/refresh");
        if (ct.ok())
          await mine.delete(keys + keyId, {
            headers: { "X-CSRF-Token": (await ct.json()).csrf_token },
          });
      }
    }
    if (roleId) await root.delete(roles + roleId, { headers: ah });
    if (userCreated)
      await root.delete(users + "db/" + username, { headers: ah });
    if (tierCreated)
      fixtureSql(
        "BEGIN; DELETE FROM user_rate_limit WHERE name='" +
          rule +
          "' AND tier_id=(SELECT id FROM user_tier WHERE name='" +
          tier +
          "'); DELETE FROM user_tier WHERE name='" +
          tier +
          "'; COMMIT;",
      );
    await Promise.all([mine.dispose(), keyClient.dispose()]);
  }
});
