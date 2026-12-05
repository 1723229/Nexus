import { HttpError } from "@nexus/client";
import { afterEach, beforeAll, describe, expect, it } from "vitest";
import i18n from "#/i18n";
import { apiErrorCode, translatedApiError } from "#/utils/api-error-code";
import { getApiErrorMessage } from "#/utils/api-error-message";
import { launchErrorMessage } from "#/utils/launch-error";

const body = (code: string, detail = "English words from the server") => ({
  detail,
  code,
  support_id: "ab12cd34",
});

beforeAll(async () => {
  i18n.addResourceBundle(
    "en",
    "nexus",
    { API_ERROR$SANDBOX_LIMIT_REACHED: "Too many running conversations." },
    true,
    true,
  );
  i18n.addResourceBundle(
    "zh-CN",
    "nexus",
    { API_ERROR$SANDBOX_LIMIT_REACHED: "运行中的对话已达上限。" },
    true,
    true,
  );
});

afterEach(async () => {
  await i18n.changeLanguage("en");
});

describe("apiErrorCode", () => {
  it.each([
    [{ code: "sandbox_limit_reached" }, "sandbox_limit_reached"],
    [{ code: "a1_b2" }, "a1_b2"],
    [{ detail: "no code here" }, null],
    [{ code: 7 }, null],
    [{ code: "Has Spaces" }, null],
    [{ code: "UPPER" }, null],
    [{ code: "" }, null],
    [null, null],
    ["a string", null],
    [undefined, null],
  ])("reads %j as %j", (value, expected) => {
    expect(apiErrorCode(value)).toBe(expected);
  });
});

describe("translatedApiError", () => {
  it("answers in the reader's language when the code is translated", async () => {
    await i18n.changeLanguage("zh-CN");

    expect(translatedApiError(body("sandbox_limit_reached"))).toBe(
      "运行中的对话已达上限。",
    );
  });

  it("answers in English when that is the reader's language", () => {
    expect(translatedApiError(body("sandbox_limit_reached"))).toBe(
      "Too many running conversations.",
    );
  });

  it("answers nothing for a code nobody has translated, so the caller keeps the server's English", () => {
    expect(translatedApiError(body("a_brand_new_failure"))).toBeNull();
  });

  it("answers nothing for a body without a code", () => {
    expect(translatedApiError({ detail: "old server" })).toBeNull();
  });

  it("never turns a code into a lookup of some other key", () => {
    expect(translatedApiError(body("../../etc"))).toBeNull();
  });
});

describe("the readers that show a server error", () => {
  it("getApiErrorMessage prefers the translation to the server's English", async () => {
    await i18n.changeLanguage("zh-CN");
    const error = new HttpError(
      429,
      "Too Many Requests",
      body("sandbox_limit_reached"),
    );

    expect(getApiErrorMessage(error, "fallback")).toBe(
      "运行中的对话已达上限。",
    );
  });

  it("getApiErrorMessage keeps the server's English for an untranslated code", () => {
    const error = new HttpError(
      409,
      "Conflict",
      body("a_brand_new_failure", "Something new happened."),
    );

    expect(getApiErrorMessage(error, "fallback")).toBe(
      "Something new happened.",
    );
  });

  it("getApiErrorMessage still reads a response that has no code", () => {
    const error = new HttpError(404, "Not Found", { detail: "Old wording." });

    expect(getApiErrorMessage(error, "fallback")).toBe("Old wording.");
  });

  it("launchErrorMessage prefers the translation to the server's English", async () => {
    await i18n.changeLanguage("zh-CN");
    const error = new HttpError(
      429,
      "Too Many Requests",
      body("sandbox_limit_reached"),
    );

    expect(launchErrorMessage(error, "fallback")).toBe(
      "运行中的对话已达上限。",
    );
  });

  it("launchErrorMessage keeps the server's English for an untranslated code", () => {
    const error = new HttpError(
      503,
      "Service Unavailable",
      body("a_brand_new_failure", "Please try again."),
    );

    expect(launchErrorMessage(error, "fallback")).toBe("Please try again.");
  });
});
