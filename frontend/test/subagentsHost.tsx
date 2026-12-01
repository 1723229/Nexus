import React, { useMemo } from "react";
import { SubagentsHostProvider, useSubagentsHost } from "@librechat/chat/react";
import { useParentSubagentIndex } from "~/data-provider/Subagents/parents";

/** Serves the parent subagent index from the app's real query on top of whatever subagents host
 *  is registered, for specs that render the subagent provider without the app shell. Import it
 *  after the spec's module mocks so the query uses them. */
export function SubagentIndexHostProvider({
  children,
}: {
  children?: React.ReactNode;
}) {
  const base = useSubagentsHost();
  const host = useMemo(() => ({ ...base, useParentSubagentIndex }), [base]);
  return <SubagentsHostProvider host={host}>{children}</SubagentsHostProvider>;
}
