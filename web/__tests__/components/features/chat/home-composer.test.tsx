import { useRef } from "react";
import { fireEvent, screen, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { renderWithProviders } from "test-utils";
import { ChatAddFileButton } from "#/components/features/chat/chat-add-file-button";
import { ChatResources } from "#/components/features/skills/chat-resources";
import { useResourceChoices } from "#/stores/resource-choices";
import { I18nKey } from "#/i18n/declaration";
import { skillStarterPrompt } from "#/components/features/skills/skill-starter-prompt";

vi.mock("#/hooks/query/use-skill-registry", () => ({
  useRegistrySkills: () => ({
    isSuccess: true,
    data: [
      {
        id: 5,
        name: "motion-design",
        published: { id: 18, triggers: ["Use this skill for a specific task"] },
        bindings: [{ name: "motion-design", scope: "global", enabled: true }],
      },
      {
        id: 7,
        name: "motion-design",
        published: { id: 22 },
        bindings: [{ name: "motion-design", scope: "user", enabled: true }],
      },
      { id: 8, name: "draft-only", published: null, bindings: [] },
    ],
  }),
}));
vi.mock("#/hooks/query/use-mcp-registry", () => ({
  useMcpServers: () => ({
    isSuccess: true,
    data: [{ id: 7, version_id: 34, name: "motion-design" }],
  }),
}));

function HomeComposer() {
  const input = useRef<HTMLDivElement>(null);
  return (
    <>
      <ChatResources inputRef={input} />
      <div ref={input} contentEditable role="textbox" aria-label="Prompt" />
      <ChatAddFileButton
        handleFileIconClick={() => {}}
        resourceInputRef={input}
      />
    </>
  );
}

afterEach(() => useResourceChoices.getState().clear());

it("uses the skill's first supplied example or a generic prompt", () => {
  const t = vi.fn(() => "Use the selected skill");
  expect(
    skillStarterPrompt(t, "motion-design", ["", "Read the design notes"]),
  ).toBe("Read the design notes");
  expect(t).not.toHaveBeenCalled();
  expect(skillStarterPrompt(t, "motion-design", [])).toBe(
    "Use the selected skill",
  );
  expect(t).toHaveBeenCalledWith(I18nKey.RESOURCE$USE_NAME_TO, {
    name: "motion-design",
  });
});

function openResourcePicker() {
  fireEvent.click(screen.getByTestId("chat-plus-button"));
  fireEvent.click(screen.getByTestId("choose-chat-resources"));
  return screen.getByTestId("new-chat-resources");
}

it("fills and focuses the editor, keeps edited text, and pins Skill and MCP versions independently", () => {
  renderWithProviders(<HomeComposer />);
  const input = screen.getByRole("textbox");
  fireEvent.click(
    within(openResourcePicker()).getAllByRole("button", {
      name: I18nKey.RESOURCE$SKILL_NAME,
    })[0],
  );
  expect(input).toHaveFocus();
  expect(input).toHaveTextContent("Use this skill for a specific task");
  input.textContent = "Use my edited brief";
  fireEvent.input(input);
  fireEvent.click(
    within(openResourcePicker()).getByRole("button", {
      name: I18nKey.RESOURCE$SERVER_NAME,
    }),
  );
  expect(input).toHaveTextContent("Use my edited brief");
  expect(input).toHaveFocus();
  expect(useResourceChoices.getState().choices).toEqual([
    { kind: "skill", resource_id: 5, version_id: 18, name: "motion-design" },
    { kind: "mcp", resource_id: 7, version_id: 34, name: "motion-design" },
  ]);
  fireEvent.click(
    screen.getByRole("button", {
      name: `${I18nKey.MODEL$REMOVE} ${I18nKey.RESOURCE$SKILL_NAME}`,
    }),
  );
  expect(
    useResourceChoices.getState().choices.map((item) => item.kind),
  ).toEqual(["mcp"]);
  expect(input).toHaveTextContent("Use my edited brief");
});

it("returns keyboard focus to the plus button on Escape", () => {
  renderWithProviders(<HomeComposer />);
  const plus = screen.getByTestId("chat-plus-button");
  expect(openResourcePicker()).toBeVisible();
  fireEvent.keyDown(document, { key: "Escape" });
  expect(screen.queryByTestId("new-chat-resources")).toBeNull();
  expect(plus).toHaveFocus();
});
