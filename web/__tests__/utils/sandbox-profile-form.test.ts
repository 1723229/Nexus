import { describe, expect, it } from "vitest";
import type { SandboxProfile } from "#/api/sandbox-profile-service/sandbox-profile-service.api";
import {
  buildProfileInput,
  buildProfilePatch,
  emptyProfileForm,
  environmentToText,
  formFromProfile,
  parseEnvironment,
  validateProfileForm,
} from "#/utils/sandbox-profile-form";

const profile: SandboxProfile = {
  id: 1,
  name: "tools",
  description: "d",
  build_status: "ready",
  is_default: false,
  cpu_millicores: 1000,
  memory_mib: 768,
  pids_limit: 256,
  dockerfile: "FROM nexus-sandbox-base:latest\nRUN true\n",
  build_files: { "a.sh": "echo a" },
  environment: { A: "1" },
  image_tag: "nexus-sandbox-profile-tools:abc",
  build_log: null,
  probed_at: null,
};

describe("parseEnvironment", () => {
  it("reads NAME=value lines, keeps the value as typed and skips blank lines", () => {
    expect(parseEnvironment("A=1\n\nB=two words\nC=a=b\nD=")).toEqual({
      A: "1",
      B: "two words",
      C: "a=b",
      D: "",
    });
  });

  it("refuses a line that is not a variable assignment", () => {
    expect(parseEnvironment("nonsense")).toBeNull();
    expect(parseEnvironment("=x")).toBeNull();
    expect(parseEnvironment("1A=x")).toBeNull();
    expect(parseEnvironment("has-dash=x")).toBeNull();
  });

  it("round-trips through the text form", () => {
    expect(parseEnvironment(environmentToText({ A: "1", B: "x y" }))).toEqual({
      A: "1",
      B: "x y",
    });
  });
});

describe("validateProfileForm", () => {
  const ok = { ...emptyProfileForm("FROM test-base\n"), name: "p" };

  it("accepts a name and the defaults", () => {
    expect(validateProfileForm(ok)).toBeNull();
  });

  it("names the first thing wrong", () => {
    expect(validateProfileForm({ ...ok, name: "has space" })).toBe("name");
    expect(validateProfileForm({ ...ok, dockerfile: "  " })).toBe("dockerfile");
    expect(validateProfileForm({ ...ok, environment: "x" })).toBe(
      "environment",
    );
    expect(validateProfileForm({ ...ok, cpu: "1.5" })).toBe("cpu");
    expect(validateProfileForm({ ...ok, memory: "" })).toBe("memory");
    expect(validateProfileForm({ ...ok, pids: "-1" })).toBe("pids");
  });

  it("refuses a file without a path and the same path twice, and skips an empty row", () => {
    const files = (rows: { path: string; content: string }[]) => ({
      ...ok,
      files: rows,
    });
    expect(validateProfileForm(files([{ path: "", content: "x" }]))).toBe(
      "files",
    );
    expect(
      validateProfileForm(
        files([
          { path: "a", content: "1" },
          { path: "a", content: "2" },
        ]),
      ),
    ).toBe("files");
    expect(validateProfileForm(files([{ path: "", content: "" }]))).toBeNull();
  });
});

describe("buildProfileInput and buildProfilePatch", () => {
  it("builds the request body from the form", () => {
    const values = {
      ...formFromProfile(profile),
      description: " ",
      files: [{ path: "b.sh", content: "echo b" }],
    };

    expect(buildProfileInput(values)).toEqual({
      name: "tools",
      description: null,
      dockerfile: profile.dockerfile,
      build_files: { "b.sh": "echo b" },
      environment: { A: "1" },
      cpu_millicores: 1000,
      memory_mib: 768,
      pids_limit: 256,
    });
  });

  it("sends nothing for an untouched form", () => {
    expect(buildProfilePatch(profile, formFromProfile(profile))).toEqual({});
  });

  it("sends only what changed, so a limit change does not reset the build", () => {
    const values = { ...formFromProfile(profile), memory: "1024" };

    expect(buildProfilePatch(profile, values)).toEqual({ memory_mib: 1024 });
  });

  it("sends the build files and the Dockerfile when they change", () => {
    const values = {
      ...formFromProfile(profile),
      dockerfile: `${profile.dockerfile}ENV X=1\n`,
      files: [{ path: "a.sh", content: "echo changed" }],
    };

    expect(Object.keys(buildProfilePatch(profile, values)).sort()).toEqual([
      "build_files",
      "dockerfile",
    ]);
  });
});
