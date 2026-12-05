import { expect, login, test } from "./fixtures";

test("agent context uses the active schema and explains when that schema is unavailable", async ({
  page,
}) => {
  await login(page, "user");
  await page.route("**/api/settings/agent-schema", (route) =>
    route.fulfill({ status: 404, json: { detail: "QA: schema unavailable" } }),
  );
  await page.goto("/settings/agent-context");
  await expect(page.getByTestId("sdk-schema-unavailable")).toBeVisible({
    timeout: 20000,
  });
  await expect(page.getByTestId("save-button")).toHaveCount(0);
  await page.unroute("**/api/settings/agent-schema");
  const [real] = await Promise.all([
    page.waitForResponse(
      (r) =>
        new URL(r.url()).pathname === "/api/settings/agent-schema" &&
        r.status() === 200,
    ),
    page.reload(),
  ]);
  const schema = await real.json();
  const section = schema.sections.find(
    (s: { key: string }) => s.key === "agent_context",
  );
  expect(section?.fields.map((f: { key: string }) => f.key)).toContain(
    "agent_context.load_memory",
  );
  await expect(
    page.getByTestId("sdk-settings-agent_context.load_memory"),
  ).toBeAttached();
  await expect(page.getByTestId("sdk-schema-unavailable")).toHaveCount(0);
});
