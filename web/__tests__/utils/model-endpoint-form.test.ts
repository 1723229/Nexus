import { describe, expect, it } from "vitest";
import type { ModelEndpoint } from "#/api/model-endpoint-service/model-endpoint-service.api";
import {
  buildEndpointInput,
  buildEndpointPatch,
  emptyEndpointForm,
  formFromEndpoint,
  parseModels,
  validateEndpointForm,
} from "#/utils/model-endpoint-form";

const stored: ModelEndpoint = {
  id: 1,
  agent_kind: "codex",
  name: "main",
  base_url: "https://models.example.com",
  api_key_masked: "sk-a••••1234",
  default_model: "big",
  models: ["big", "small"],
  enabled: true,
  is_default: false,
};

describe("parseModels", () => {
  it("splits on commas and drops blanks", () => {
    expect(parseModels(" a, b ,, c ")).toEqual(["a", "b", "c"]);
    expect(parseModels("")).toEqual([]);
  });
});

describe("validateEndpointForm", () => {
  it("needs a name, and a key when adding", () => {
    expect(validateEndpointForm(emptyEndpointForm(), false)).toBe("name");
    expect(
      validateEndpointForm({ ...emptyEndpointForm(), name: "x" }, false),
    ).toBe("key");
    expect(
      validateEndpointForm({ ...emptyEndpointForm(), name: "x" }, true),
    ).toBeNull();
  });
});

describe("buildEndpointInput", () => {
  it("trims the text and turns an empty model into null", () => {
    expect(
      buildEndpointInput({
        ...emptyEndpointForm(),
        name: " main ",
        api_key: " sk-1 ",
        default_model: " ",
        models: "a, b",
      }),
    ).toEqual({
      agent_kind: "claude-code",
      name: "main",
      api_key: "sk-1",
      base_url: "",
      default_model: null,
      models: ["a", "b"],
      enabled: true,
      is_default: false,
    });
  });
});

describe("buildEndpointPatch", () => {
  it("sends nothing for an untouched form, and never the stored key", () => {
    expect(buildEndpointPatch(stored, formFromEndpoint(stored))).toEqual({});
  });

  it("sends a key only when a new one was typed", () => {
    const values = { ...formFromEndpoint(stored), api_key: "sk-new" };

    expect(buildEndpointPatch(stored, values)).toEqual({ api_key: "sk-new" });
  });

  it("sends what changed, the model list included", () => {
    const values = {
      ...formFromEndpoint(stored),
      default_model: "",
      models: "big",
      is_default: true,
    };

    expect(buildEndpointPatch(stored, values)).toEqual({
      default_model: null,
      models: ["big"],
      is_default: true,
    });
  });
});
