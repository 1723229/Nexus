import { describe, expect, it } from "vitest";
import { shouldUseInstallationRepos } from "#/utils/utils";

describe("shouldUseInstallationRepos", () => {
  it("returns false for null/undefined provider", () => {
    expect(shouldUseInstallationRepos(undefined)).toBe(false);
    expect(shouldUseInstallationRepos(null)).toBe(false);
  });

  it("always uses installations for bitbucket variants", () => {
    expect(shouldUseInstallationRepos("bitbucket")).toBe(true);
    expect(shouldUseInstallationRepos("bitbucket_data_center")).toBe(true);
  });

  it.each(["github", "azure_devops", "gitlab", "forgejo"] as const)(
    "never uses installations for %s",
    (provider) => {
      expect(shouldUseInstallationRepos(provider)).toBe(false);
    },
  );
});
