// @vitest-environment node
import { ESLint } from "eslint";
import { describe, expect, it } from "vitest";

const eslint = new ESLint({
  overrideConfig: [
    {
      languageOptions: { parserOptions: { project: null } },
      rules: { "@typescript-eslint/prefer-optional-chain": "off" },
    },
  ],
});
const arbitrary =
  'export function Probe() { return <div className="w-[123px]" />; }';
const severities = async (source: string, filePath: string) => {
  const [result] = await eslint.lintText(source, { filePath });
  expect(result.fatalErrorCount).toBe(0);
  return result.messages
    .filter((message) => message.ruleId === "shadcn/no-arbitrary-values")
    .map((message) => message.severity);
};

describe("Canvas arbitrary-value guard adoption", () => {
  it.each([
    "src/components/shared/modals/modal-backdrop.tsx",
    "src/components/features/chat/components/context-window-meter.tsx",
    "src/components/features/command-menu/command-menu.tsx",
    "src/components/features/settings/settings-nav-header.tsx",
    "src/utils/custom-toast-handlers.tsx",
    "src/utils/form-control-classes.ts",
    "src/components/features/chat/chat-status-indicator.tsx",
    "src/components/features/chat/components/context-window-ring.tsx",
    "src/components/features/chat/user-message-body.tsx",
    "src/components/features/conversation/conversation-main/conversation-main.tsx",
    "src/components/features/chat/drag-over.tsx",
    "src/components/features/onboarding/steps/say-hello-step.tsx",
    "src/components/features/chat/chat-markdown-path-code.tsx",
    "src/components/features/markdown/code.tsx",
    "src/components/features/markdown/markdown-table-scroll.tsx",
    "src/components/features/diff-viewer/commit-row.tsx",
    "src/components/features/diff-viewer/uncommitted-changes-row.tsx",
    "src/components/features/diff-viewer/editor-container.tsx",
    "src/components/features/files-tab/file-quick-row.tsx",
    "src/components/features/files-tab/workspace-file-discovery-settings.tsx",
    "src/components/features/conversation-panel/conversation-card/conversation-card.tsx",
    "src/utils/hover-reveal-classes.ts",
    "src/components/conversation-events/chat/task-tracking/task-list-section.tsx",
    "src/components/features/chat/tool-visualizers/primitives/markdown-file-preview.tsx",
    "src/components/features/markdown/headings.tsx",
    "src/components/shared/buttons/circle-plus-check-toggle.tsx",
    "src/utils/modal-classes.ts",
  ])("rejects an arbitrary value in migrated owner %s", async (filePath) => {
    const source = filePath.endsWith(".ts")
      ? 'import { cn } from "#/utils/utils"; export const probe = cn("w-[123px]");'
      : arbitrary;
    expect(await severities(source, filePath)).toEqual([2]);
  });

  it.each([
    "src/components/features/conversation/conversation-overview-panel.tsx",
    "src/components/features/mcp-logo-badge.tsx",
  ])("retains warnings in unadopted owner %s", async (filePath) => {
    expect(await severities(arbitrary, filePath)).toEqual([1]);
  });

  it("accepts the adopted named recipes and tokens", async () => {
    expect(
      await severities(
        'export function Probe() { return <div className="command-menu-panel menu-caption-text text-2xs z-60" />; }',
        "src/components/features/command-menu/command-menu.tsx",
      ),
    ).toEqual([]);
  });
});
