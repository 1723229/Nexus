import { MessageEvent } from "#/types/agent-server/core";

export const parseMessageFromEvent = (event: MessageEvent): string => {
  const content = event.llm_message?.content;
  if (typeof content === "string") return content;
  return (content ?? [])
    .filter((block) => block.type === "text")
    .map((block) => block.text)
    .join("\n");
};
