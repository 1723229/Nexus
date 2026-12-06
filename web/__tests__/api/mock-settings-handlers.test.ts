import { describe, expect, it } from "vitest";
import SettingsService from "#/api/settings-service/settings-service.api";

describe("public preference schemas", () => {
  it("offers only the personal memory setting", async () => {
    const schema = await SettingsService.getSettingsSchema();
    expect(schema.sections.flatMap((s) => s.fields.map((f) => f.key))).toEqual([
      "agent_context.load_memory",
    ]);
  });
  it("has no conversation configuration fields", async () => {
    expect(
      (await SettingsService.getConversationSettingsSchema()).sections,
    ).toEqual([]);
  });
});
