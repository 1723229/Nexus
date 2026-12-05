import { describe, expect, it } from "vitest";
import { HttpError } from "@nexus/client/client/http-client";
import {
  isRetryableLaunchError,
  launchErrorMessage,
} from "#/utils/launch-error";

const capacity = new HttpError(429, "Too Many Requests", {
  detail:
    "You have reached the limit of running conversations. Try again once one has stopped.",
});

describe("launchErrorMessage", () => {
  it("shows the API's own sentence instead of the status line", () => {
    expect(launchErrorMessage(capacity, "fallback")).toBe(
      "You have reached the limit of running conversations. Try again once one has stopped.",
    );
  });

  it("falls back when the API gave no readable body", () => {
    expect(
      launchErrorMessage(new HttpError(502, "Bad Gateway", null), "fallback"),
    ).toBe("fallback");
  });

  it("keeps the message of an ordinary error and falls back for anything else", () => {
    expect(launchErrorMessage(new Error("upload failed"), "fallback")).toBe(
      "upload failed",
    );
    expect(launchErrorMessage("boom", "fallback")).toBe("fallback");
  });
});

describe("isRetryableLaunchError", () => {
  it.each([408, 429, 502, 503, 504])("treats %i as worth retrying", (code) => {
    expect(isRetryableLaunchError(new HttpError(code, "x", null))).toBe(true);
  });

  it.each([400, 401, 403, 404, 422])("does not retry %i", (code) => {
    expect(isRetryableLaunchError(new HttpError(code, "x", null))).toBe(false);
  });

  it("does not retry a plain error", () => {
    expect(isRetryableLaunchError(new Error("x"))).toBe(false);
  });
});
