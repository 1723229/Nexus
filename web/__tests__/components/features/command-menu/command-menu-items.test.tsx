import { describe, expect, it, vi } from "vitest";

import { createCommandMenuItems } from "#/components/features/command-menu/command-menu-items";
import { OSS_NAV_ITEMS } from "#/constants/settings-nav";

function createItems({
  includeDesktopSidebarToggle = true,
  includeAdminPages = false,
  toggleSidebar = vi.fn(),
}: {
  includeDesktopSidebarToggle?: boolean;
  includeAdminPages?: boolean;
  toggleSidebar?: () => void;
} = {}) {
  return createCommandMenuItems({
    toggleSidebar,
    includeDesktopSidebarToggle,
    includeAdminPages,
  });
}

describe("the command menu", () => {
  it("offers every place of the app once", () => {
    expect(createItems().map((item) => item.id)).toEqual([
      "new-chat",
      "extensions",
      "automations",
      "projects",
      "settings",
      "llm-settings",
      "agent-context-settings",
      "/settings/account",
      "/settings/appearance",
      "toggle-sidebar",
    ]);
  });

  it("offers an entry for every page of the settings nav that is not for administrators only", () => {
    const routes = createItems().map((item) => item.to);

    expect(routes).toEqual(
      expect.arrayContaining(
        OSS_NAV_ITEMS.filter((navItem) => !navItem.adminOnly).map(
          (navItem) => navItem.to,
        ),
      ),
    );
  });
});

describe("the command menu administrator pages", () => {
  it("leaves the platform pages out for an ordinary account", () => {
    const routes = createItems().map((item) => item.to);

    expect(routes).not.toContain("/manage/models");
    expect(routes).not.toContain("/manage/sandbox");
  });

  it("offers an entry for every administrator page of the settings nav", () => {
    const routes = createItems({ includeAdminPages: true }).map(
      (item) => item.to,
    );

    expect(routes).toEqual(
      expect.arrayContaining(
        OSS_NAV_ITEMS.filter((navItem) => navItem.adminOnly).map(
          (navItem) => navItem.to,
        ),
      ),
    );
  });

  it("offers one link to sandbox operations for administrators", () => {
    const entries = createItems({ includeAdminPages: true }).filter((item) =>
      item.to?.startsWith("/manage/sandbox"),
    );

    expect(entries).toMatchObject([
      { to: "/manage/sandbox", titleKey: "SBOXADM$NAV" },
    ]);
  });
});

describe("the command menu sidebar action", () => {
  it("omits the desktop sidebar toggle when the sidebar rail is hidden", () => {
    const toggleSidebar = vi.fn();

    const items = createItems({
      includeDesktopSidebarToggle: false,
      toggleSidebar,
    });

    expect(items.find((item) => item.id === "toggle-sidebar")).toBeUndefined();
    expect(toggleSidebar).not.toHaveBeenCalled();
  });

  it("keeps the desktop sidebar toggle when the sidebar rail is visible", () => {
    const toggleSidebar = vi.fn();

    const toggleItem = createItems({
      includeDesktopSidebarToggle: true,
      toggleSidebar,
    }).find((item) => item.id === "toggle-sidebar");
    toggleItem?.perform?.();

    expect(toggleItem).toBeDefined();
    expect(toggleSidebar).toHaveBeenCalledOnce();
  });
});
