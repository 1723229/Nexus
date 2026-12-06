import { useTranslation } from "react-i18next";
import { I18nKey } from "#/i18n/declaration";
import { ImagePreview } from "#/components/features/images/image-preview";
import { getPathBasename } from "#/utils/path-utils";
import { downloadBlob } from "#/utils/utils";
import type { ACPToolAttachment } from "../event-content-helpers/get-acp-tool-call-content";

function webResource(uri: string) {
  try {
    const url = new URL(uri);
    return ["https:", "http:"].includes(url.protocol) &&
      !url.username &&
      !url.password
      ? url.href
      : undefined;
  } catch {
    return undefined;
  }
}

export function ACPToolAttachments({
  attachments,
}: {
  attachments: ACPToolAttachment[];
}) {
  const { t } = useTranslation("nexus");
  return (
    <div
      className="flex min-w-0 flex-col items-start gap-2"
      data-testid="acp-tool-attachments"
    >
      {attachments.map((attachment, index) => {
        if (attachment.type === "image")
          return <ImagePreview key={index} src={attachment.src} size="large" />;
        if (attachment.type === "audio") {
          return (
            // The ACP audio block contains samples and a MIME type.
            // eslint-disable-next-line jsx-a11y/media-has-caption
            <audio
              key={index}
              className="max-w-full"
              src={attachment.src}
              controls
              preload="none"
              aria-label={t(I18nKey.ACP_TOOL$AUDIO_OUTPUT)}
            />
          );
        }
        if (attachment.type === "terminal") {
          return (
            <span key={index} className="break-all text-muted">
              {t(I18nKey.COMMON$TERMINAL)} · {attachment.id}
            </span>
          );
        }
        if (attachment.type !== "resource") return null;
        const href = webResource(attachment.uri);
        const data = attachment.data;
        if (data) {
          return (
            <button
              key={index}
              type="button"
              className="max-w-full cursor-pointer break-all text-start underline"
              onClick={() => {
                const bytes = Uint8Array.from(atob(data), (character) =>
                  character.charCodeAt(0),
                );
                const filename = getPathBasename(attachment.name) || "resource";
                downloadBlob(
                  new Blob([bytes], {
                    type: attachment.mimeType || "application/octet-stream",
                  }),
                  filename,
                );
              }}
            >
              {t(I18nKey.FILES$DOWNLOAD)} · {attachment.name}
            </button>
          );
        }
        return href ? (
          <a
            key={index}
            href={href}
            target="_blank"
            rel="noopener noreferrer"
            className="max-w-full break-all underline"
          >
            {attachment.name}
          </a>
        ) : (
          <span
            key={index}
            title={attachment.uri}
            className="max-w-full break-all text-muted"
          >
            {attachment.name}
          </span>
        );
      })}
    </div>
  );
}
