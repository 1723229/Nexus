import { describe, expect, it } from "vitest";
import {
  getPinnedHomeRouteKey,
  PINNED_HOME_ROUTE_KEY,
} from "#/hooks/use-pinned-home-route";

describe("getPinnedHomeRouteKey", () => {
  it("scopes the storage key by backend", () => {
    expect(getPinnedHomeRouteKey("backend-a")).toBe(
      `${PINNED_HOME_ROUTE_KEY}:backend-a:-`,
    );
    expect(getPinnedHomeRouteKey("backend-a")).not.toBe(
      getPinnedHomeRouteKey("backend-b"),
    );
  });
});
