import { renderHook } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { useLlmConfigured } from "./use-llm-configured";

const status = vi.hoisted(() => ({
  value: { data: undefined, isLoading: false, isError: false } as {
    data: { source: string; model: string | null } | undefined;
    isLoading: boolean;
    isError: boolean;
  },
}));

vi.mock("#/hooks/query/use-model-status", () => ({
  useModelStatus: () => status.value,
}));

describe("useLlmConfigured", () => {
  beforeEach(() => {
    status.value = { data: undefined, isLoading: false, isError: false };
  });

  it("is undecided while the answer is on its way", () => {
    status.value = { data: undefined, isLoading: true, isError: false };
    expect(renderHook(() => useLlmConfigured()).result.current).toEqual({
      isConfigured: false,
      isLoading: true,
    });
  });

  it("is undecided when the answer could not be read at all", () => {
    status.value = { data: undefined, isLoading: false, isError: true };
    expect(renderHook(() => useLlmConfigured()).result.current.isLoading).toBe(
      true,
    );
  });

  it("is not configured without an effective route", () => {
    status.value = {
      data: { source: "none", model: null },
      isLoading: false,
      isError: false,
    };
    expect(renderHook(() => useLlmConfigured()).result.current).toEqual({
      isConfigured: false,
      isLoading: false,
    });
  });

  it.each(["personal", "global"])(
    "is configured with an effective %s route",
    (source) => {
      status.value = {
        data: { source, model: "ready" },
        isLoading: false,
        isError: false,
      };
      expect(renderHook(() => useLlmConfigured()).result.current).toEqual({
        isConfigured: true,
        isLoading: false,
      });
    },
  );
});
