import { CHAT_INTERFACE$AUGMENTED_PROMPT_FILES_TITLE as uploadTranslations } from "#/i18n/translation.json";

const uploadLabels = Object.values(uploadTranslations);

/** The composer records successful uploads in a localized suffix. */
export function readChatAttachmentNote(message: string) {
  for (const label of uploadLabels) {
    const delimiter = `${label}: `;
    const start = message.startsWith(delimiter)
      ? 0
      : message.lastIndexOf(`\n\n${delimiter}`) + 2;
    if (!message.startsWith(delimiter, start)) continue;
    const paths = message
      .slice(start + delimiter.length)
      .trim()
      .split(/\n\n+/)
      .map((path) => path.trim());
    if (paths.every(Boolean))
      return { text: message.slice(0, start).trimEnd(), paths };
  }
  return null;
}
