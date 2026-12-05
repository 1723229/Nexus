import { describe, expect, it } from "vitest";
import {
  formatModelNameForDisplay,
  formatModelPillLabel,
  formatNativeModelName,
} from "#/utils/format-model-name";

describe("formatNativeModelName", () => {
  it("strips the provider route prefix", () => {
    expect(formatNativeModelName("anthropic/[REDACTED]")).toBe("[REDACTED]");
    expect(formatNativeModelName("openai/gpt-4o")).toBe("gpt-4o");
  });

  it("strips nested routing prefixes to the last segment", () => {
    expect(formatNativeModelName("litellm_proxy/openai/gpt-4o")).toBe("gpt-4o");
  });

  it("returns the original string when there is no prefix", () => {
    expect(formatNativeModelName("gpt-4o")).toBe("gpt-4o");
  });

  it("falls back to the original string instead of returning empty (trailing slash)", () => {
    expect(formatNativeModelName("openai/")).toBe("openai/");
  });

  it("returns null for empty / nullish input", () => {
    expect(formatNativeModelName("")).toBeNull();
    expect(formatNativeModelName(null)).toBeNull();
    expect(formatNativeModelName(undefined)).toBeNull();
  });
});

describe("formatModelNameForDisplay", () => {
  it("returns the model unchanged", () => {
    expect(formatModelNameForDisplay("nexus/glm-5.2")).toBe("nexus/glm-5.2");
  });

  it("returns null for empty / nullish input", () => {
    expect(formatModelNameForDisplay("")).toBeNull();
    expect(formatModelNameForDisplay(null)).toBeNull();
    expect(formatModelNameForDisplay(undefined)).toBeNull();
  });
});

describe("formatModelPillLabel", () => {
  it("returns the model unchanged", () => {
    expect(formatModelPillLabel("nexus/deepseek-v4-flash")).toBe(
      "nexus/deepseek-v4-flash",
    );
  });

  it("returns null for empty / nullish input", () => {
    expect(formatModelPillLabel("")).toBeNull();
    expect(formatModelPillLabel(null)).toBeNull();
    expect(formatModelPillLabel(undefined)).toBeNull();
  });
});
