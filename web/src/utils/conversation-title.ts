import { getPathBasename } from "#/utils/path-utils";
import { readChatAttachmentNote } from "./chat-attachment-note";

export function titleFromFirstMessage(message: string, attachment?: string) {
  const note = readChatAttachmentNote(message);
  const title = (note?.text ?? message).replace(/\s+/gu, " ").trim();
  const words = title || getPathBasename(attachment || note?.paths[0] || "");
  if (!words) return undefined;
  const characters = Array.from(words);
  if (characters.length <= 64) return words;
  return `${characters.slice(0, 63).join("").trimEnd()}…`;
}
