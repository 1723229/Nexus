import { describe, expect, it } from "vitest";
import {
  EMPTY_SKILL_FORM,
  EXECUTABLE_MODE,
  PLAIN_MODE,
  buildDraftPatch,
  buildSkillCreate,
  bytesToBase64,
  isValidSkillPath,
  looksExecutable,
  validateSkillForm,
} from "#/utils/skill-registry-form";

const bytes = (text: string) => new TextEncoder().encode(text);

describe("isValidSkillPath", () => {
  it.each(["run.sh", "scripts/run.sh", "a/b/c.txt", "a b/c d.txt"])(
    "accepts %s",
    (path) => expect(isValidSkillPath(path)).toBe(true),
  );

  it.each(["", "/etc/passwd", "../x", "a/../b", "a//b", "./a", "a\\b", "a/"])(
    "refuses %j",
    (path) => expect(isValidSkillPath(path)).toBe(false),
  );

  it("refuses a path over 500 characters", () => {
    expect(isValidSkillPath("a".repeat(501))).toBe(false);
  });
});

describe("validateSkillForm", () => {
  const valid = { ...EMPTY_SKILL_FORM, name: "report", content: "# Report" };

  it("accepts a name and some text", () => {
    expect(validateSkillForm(valid, { needsName: true })).toBeNull();
  });

  it("refuses a name with a space and empty text", () => {
    expect(
      validateSkillForm({ ...valid, name: "a b" }, { needsName: true }),
    ).toBe("name");
    expect(
      validateSkillForm({ ...valid, content: "  " }, { needsName: true }),
    ).toBe("content");
  });

  it("does not ask an existing draft for a name", () => {
    expect(
      validateSkillForm({ ...valid, name: "" }, { needsName: false }),
    ).toBeNull();
  });

  it("refuses a bad or repeated file path when files are sent", () => {
    const file = { path: "../x", executable: false, bytes: bytes("x") };
    expect(
      validateSkillForm({ ...valid, files: [file] }, { needsName: true }),
    ).toBe("file");
    const twice = { path: "a.sh", executable: false, bytes: bytes("x") };
    expect(
      validateSkillForm(
        { ...valid, files: [twice, twice] },
        { needsName: true },
      ),
    ).toBe("file");
  });

  it("ignores the files of a draft that keeps its own", () => {
    const file = { path: "../x", executable: false, bytes: bytes("x") };
    expect(
      validateSkillForm(
        { ...valid, files: [file], replaceFiles: false },
        { needsName: false },
      ),
    ).toBeNull();
  });
});

describe("bytesToBase64", () => {
  it("matches the standard encoding", () => {
    expect(bytesToBase64(bytes("echo ran\n"))).toBe(btoa("echo ran\n"));
  });

  it("encodes a large file without overflowing the stack", () => {
    const large = new Uint8Array(300_000).fill(65);
    expect(bytesToBase64(large)).toBe(btoa("A".repeat(300_000)));
  });

  it("keeps every byte value", () => {
    const all = Uint8Array.from({ length: 256 }, (_, index) => index);
    expect(atob(bytesToBase64(all)).charCodeAt(255)).toBe(255);
  });
});

describe("buildSkillCreate", () => {
  it("sends the mode the user chose for each file", () => {
    const input = buildSkillCreate({
      ...EMPTY_SKILL_FORM,
      name: " report ",
      description: " Write it ",
      content: "# Report",
      files: [
        { path: "run.sh", executable: true, bytes: bytes("a") },
        { path: "data.txt", executable: false, bytes: bytes("b") },
      ],
    });
    expect(input).toEqual({
      name: "report",
      scope: "user",
      description: "Write it",
      content: "# Report",
      files: [
        { path: "run.sh", mode: EXECUTABLE_MODE, content_base64: btoa("a") },
        { path: "data.txt", mode: PLAIN_MODE, content_base64: btoa("b") },
      ],
    });
  });

  it("leaves the description out when there is none", () => {
    expect(
      buildSkillCreate({ ...EMPTY_SKILL_FORM, name: "a", content: "x" }),
    ).not.toHaveProperty("description");
  });
});

describe("buildDraftPatch", () => {
  const current = { description: "Old", content: "# Old" };
  const same = {
    ...EMPTY_SKILL_FORM,
    description: "Old",
    content: "# Old",
  };

  it("sends nothing for an untouched form", () => {
    expect(buildDraftPatch(current, same)).toEqual({});
  });

  it("sends only what changed and never files that were kept", () => {
    expect(
      buildDraftPatch(current, {
        ...same,
        content: "# New",
        note: " why ",
        files: [{ path: "a", executable: false, bytes: bytes("x") }],
      }),
    ).toEqual({ content: "# New", note: "why" });
  });

  it("sends the whole file set when the user chose to replace it, even an empty one", () => {
    expect(buildDraftPatch(current, { ...same, replaceFiles: true })).toEqual({
      files: [],
    });
  });
});

describe("looksExecutable", () => {
  it("guesses from the extension or a shebang", () => {
    expect(looksExecutable("run.sh", bytes("echo"))).toBe(true);
    expect(looksExecutable("tool", bytes("#!/bin/sh"))).toBe(true);
    expect(looksExecutable("notes.txt", bytes("hello"))).toBe(false);
  });
});
