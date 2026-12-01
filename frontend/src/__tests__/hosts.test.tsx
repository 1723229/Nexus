import React from "react";
import { join } from "path";
import { readFileSync } from "fs";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { agentAuthor, useParentAuthor } from "@librechat/chat/react";

jest.mock("~/components/Chat/Messages/MessageIcon", () => ({
  __esModule: true,
  default: ({ iconData }: { iconData?: { modelLabel?: string } }) => (
    <span data-testid="app-message-icon">{iconData?.modelLabel}</span>
  ),
}));

/** The registrations the app entry performs, loaded the way `App.jsx` loads them. Nothing here
 *  imports a message component, so the hosts cannot arrive as a side effect of one. */
const ENTRY_HOSTS = [
  "~/Providers/MessagePartsHostContext",
  "~/Providers/SubagentsHostContext",
];
/** The row hosts import the message renderer, so the surfaces that draw rows load them. */
const ROW_HOSTS = [
  "~/Providers/MessagesHostContext",
  "~/components/Chat/Messages/Content/register",
];
const ROW_HOSTS_MODULE = "~/components/Chat/Messages/hosts";
const ROW_SURFACES = [
  "components/Chat/Messages/load.tsx",
  "components/Chat/Presentation.tsx",
  "routes/ShareRoute.tsx",
  "routes/Search.tsx",
];
ENTRY_HOSTS.forEach((path) => jest.requireActual(path));
jest.requireActual(ROW_HOSTS_MODULE);

const readSource = (path: string) =>
  readFileSync(join(__dirname, "..", path), "utf8");

function ParentAuthor() {
  const author = useParentAuthor("conversation", "message", "Parent agent");
  return (
    <>
      <span data-testid="parent-name">{author.name}</span>
      {author.icon}
    </>
  );
}

describe("app host registration", () => {
  it("registers the light default hosts from the app entry", () => {
    const entry = readSource("App.jsx");
    for (const path of ENTRY_HOSTS) {
      expect(entry).toContain(`import '${path}';`);
    }
    for (const path of ROW_HOSTS) {
      expect(entry).not.toContain(`import '${path}';`);
    }
  });

  it("keeps the flat thread flag on the messages host", () => {
    const { FLAT_THREAD } = jest.requireActual<
      typeof import("~/components/Chat/Messages/Thread/flag")
    >("~/components/Chat/Messages/Thread/flag");
    const { appMessagesHost } = jest.requireActual<
      typeof import("~/Providers/MessagesHostContext")
    >("~/Providers/MessagesHostContext");
    expect(appMessagesHost.useFlatThread()).toBe(FLAT_THREAD);
  });

  it("registers the row hosts on every surface that draws message rows", () => {
    const hosts = readSource("components/Chat/Messages/hosts.ts");
    for (const path of ROW_HOSTS) {
      expect(hosts).toContain(`import '${path}';`);
    }
    for (const surface of ROW_SURFACES) {
      expect(readSource(surface)).toMatch(
        /(?:'\.\/hosts'|'~\/components\/Chat\/Messages\/hosts')/,
      );
    }
  });

  it("renders subagent authors through the app hosts the entry registers", () => {
    render(
      <QueryClientProvider client={new QueryClient()}>
        <ParentAuthor />
        {agentAuthor(undefined, "Child agent").icon}
      </QueryClientProvider>,
    );

    expect(screen.getByTestId("parent-name")).toHaveTextContent("Parent agent");
    expect(
      screen.getAllByTestId("app-message-icon").map((node) => node.textContent),
    ).toEqual(["Parent agent", "Child agent"]);
  });
});
