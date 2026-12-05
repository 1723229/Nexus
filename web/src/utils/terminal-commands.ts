import type { AgentEvent } from "#/types/agent-server/core";
import {
  isACPToolCallEvent,
  isExecuteBashActionEvent,
  isExecuteBashObservationEvent,
} from "#/types/agent-server/type-guards";

import { getACPDisplayBlocks } from "#/components/conversation-events/chat/event-content-helpers/get-acp-tool-call-content";

export type Command = { content: string; type: "input" | "output" };

export function getTerminalCommands(events: AgentEvent[]): Command[] {
  const inputs = new Set<string>();
  return events.flatMap((event): Command[] => {
    if (isACPToolCallEvent(event) && event.tool_kind === "execute") {
      const commands: Command[] = [];
      const input = event.raw_input as {
        command?: unknown;
        cmd?: unknown;
      } | null;
      const cmd = input?.command ?? input?.cmd;
      if (!inputs.has(event.tool_call_id) && cmd) {
        const line =
          Array.isArray(cmd) && cmd.every((part) => typeof part === "string")
            ? cmd.join(" ")
            : cmd;
        if (typeof line === "string") {
          inputs.add(event.tool_call_id);
          commands.push({ content: line, type: "input" });
        }
      }
      if (event.status === "completed" || event.status === "failed") {
        const output = getACPDisplayBlocks(event).flatMap((block) =>
          block.type === "text" ? [block.text] : [],
        );
        const raw = event.raw_output as {
          stdout?: unknown;
          stderr?: unknown;
          output?: unknown;
        } | null;
        if (!output.length && raw) {
          if (typeof raw === "string") output.push(raw);
          else
            for (const stream of [raw.stdout, raw.stderr, raw.output]) {
              if (typeof stream === "string" && stream) output.push(stream);
            }
        }
        if (output.length)
          commands.push({ content: output.join("\n"), type: "output" });
      }
      return commands;
    }
    if (isExecuteBashActionEvent(event)) {
      return [{ content: event.action.command, type: "input" }];
    }
    if (isExecuteBashObservationEvent(event)) {
      return [
        {
          content: event.observation.content
            .filter((content) => content.type === "text")
            .map((content) => content.text)
            .join("\n"),
          type: "output",
        },
      ];
    }
    return [];
  });
}
