import { MemoryRouter } from "react-router";
import { renderHook } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { describe, expect, it } from "vitest";
import { CURRENT_USER_QUERY_KEY } from "#/hooks/query/use-current-user";
import { useSettingsNavItems } from "#/hooks/use-settings-nav-items";

function renderFor(user: { is_superuser: boolean }, path = "/settings") {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  queryClient.setQueryData(CURRENT_USER_QUERY_KEY, user);
  const wrapper = ({ children }: { children: ReactNode }) => (
    <MemoryRouter initialEntries={[path]}>
      <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
    </MemoryRouter>
  );
  return renderHook(() => useSettingsNavItems(), { wrapper });
}

describe("useSettingsNavItems", () => {
  it("lists account, appearance, model and context pages for a member", () => {
    const { result } = renderFor({ is_superuser: false });

    expect(
      result.current.map((entry) =>
        entry.type === "item" ? entry.item.to : null,
      ),
    ).toEqual([
      "/settings/account",
      "/settings/appearance",
      "/settings/llm",
      "/settings/agent-context",
    ]);
  });

  it("lists the platform administration pages including sandbox operations", () => {
    const { result } = renderFor({ is_superuser: true }, "/manage");

    expect(
      result.current.map((entry) =>
        entry.type === "item" ? entry.item.to : null,
      ),
    ).toEqual([
      "/manage/executors",
      "/manage/users",
      "/manage/sandbox",
      "/manage/models",
    ]);
  });
});
