import React from "react";
import type { Components } from "react-markdown";
import SkillService, {
  type SkillFileInfo,
  type SkillVersion,
} from "#/api/skill-registry/skill-registry.api";
import { isValidSkillPath, type PickedFile } from "#/utils/skill-registry-form";
import { downloadBlob } from "#/utils/utils";
import { displayErrorToast } from "#/utils/custom-toast-handlers";
import styles from "./skill-library.module.css";
import { ArrowLeft } from "lucide-react";
import { useTranslation } from "react-i18next";
import { MarkdownRenderer } from "#/components/features/markdown/markdown-renderer";
import { I18nKey } from "#/i18n/declaration";

export function SkillIcon({ name, large }: { name: string; large?: boolean }) {
  const [first = "", second] = name.trim().split(/\s+/);
  const initials = second ? `${first[0]}${second[0]}` : first.slice(0, 2);
  let hash = 0;
  for (let index = 0; index < name.length; index++)
    hash = (hash * 31 + name.charCodeAt(index)) >>> 0;
  return (
    <span
      aria-hidden="true"
      className={`${styles.icon} ${large ? styles.largeIcon : ""}`}
      data-accent={hash % 10}
    >
      {initials.toUpperCase()}
    </span>
  );
}

export function SkillPageHeading({
  children,
  ...props
}: React.HTMLAttributes<HTMLHeadingElement>) {
  const heading = React.useRef<HTMLHeadingElement>(null);
  React.useLayoutEffect(() => {
    heading.current?.focus({ preventScroll: true });
  }, []);
  return (
    <h1 {...props} ref={heading} tabIndex={-1}>
      {children}
    </h1>
  );
}

export function SkillBackButton({
  onClick,
  testId,
  disabled,
  label,
}: {
  onClick: () => void;
  testId: string;
  disabled?: boolean;
  label?: string;
}) {
  const { t } = useTranslation("nexus");
  return (
    <button
      type="button"
      data-testid={testId}
      onClick={onClick}
      disabled={disabled}
      className="mb-6 inline-flex min-h-9 items-center gap-2 rounded-lg px-2 text-sm text-text-secondary hover:bg-interactive-hover"
    >
      <ArrowLeft size={16} aria-hidden />
      {label ?? t(I18nKey.SKILLREG$BACK_TO_SKILLS)}
    </button>
  );
}

type BundledFile = PickedFile | SkillFileInfo;

/** All references in SKILL.md resolve from the root of its own package. */
function bundledPath(url: string) {
  if (!url || /^(?:[a-z][a-z\d+.-]*:|[/\\])/i.test(url)) return null;
  try {
    const decoded = decodeURIComponent(url.split(/[?#]/, 1)[0]);
    const parts: string[] = [];
    for (const part of decoded.split("/")) {
      if (part === ".") continue;
      if (part === "..") {
        if (!parts.length) return null;
        parts.pop();
      } else parts.push(part);
    }
    const path = parts.join("/");
    return isValidSkillPath(path) ? path : null;
  } catch {
    return null;
  }
}

function fileBlob(
  file: BundledFile,
  version?: SkillVersion,
  signal?: AbortSignal,
) {
  if ("bytes" in file)
    return Promise.resolve(
      new Blob([file.bytes.slice().buffer], {
        type: "application/octet-stream",
      }),
    );
  return SkillService.file(version!, file.path, signal);
}

export function SkillFileLink({
  file,
  version,
  children,
}: {
  file: BundledFile;
  version?: SkillVersion;
  children: React.ReactNode;
}) {
  const { t } = useTranslation("nexus");
  const name = file.path.split("/").pop()!;
  const download = async () => {
    try {
      downloadBlob(await fileBlob(file, version), name);
    } catch {
      displayErrorToast(t(I18nKey.ERROR$GENERIC));
    }
  };
  if ("bytes" in file)
    return (
      <button
        type="button"
        className="text-link underline"
        onClick={() => void download()}
      >
        {children}
      </button>
    );
  return (
    <a
      href={SkillService.fileUrl(version!, file.path)}
      download={name}
      onClick={(event) => {
        event.preventDefault();
        void download();
      }}
    >
      {children}
    </a>
  );
}

const imageTypes: Record<string, string> = {
  png: "image/png",
  jpg: "image/jpeg",
  jpeg: "image/jpeg",
  gif: "image/gif",
  webp: "image/webp",
  avif: "image/avif",
  bmp: "image/bmp",
  ico: "image/x-icon",
};

function BundledImage({
  file,
  version,
  alt,
  type,
}: {
  file: BundledFile;
  version?: SkillVersion;
  alt: string;
  type: string;
}) {
  const [src, setSrc] = React.useState<string>();
  React.useEffect(() => {
    const controller = new AbortController();
    let url: string | undefined;
    setSrc(undefined);
    void fileBlob(file, version, controller.signal)
      .then((blob) => {
        if (!controller.signal.aborted) {
          url = URL.createObjectURL(blob.slice(0, blob.size, type));
          setSrc(url);
        }
      })
      .catch(() => {});
    return () => {
      controller.abort();
      if (url) URL.revokeObjectURL(url);
    };
  }, [file, version, type]);
  return src ? <img src={src} alt={alt} /> : <span>{alt}</span>;
}

export function SkillMarkdown({
  content,
  testId,
  version,
  uploads,
}: {
  content: string;
  testId: string;
  version?: SkillVersion;
  uploads?: PickedFile[];
}) {
  const components = React.useMemo<Components>(() => {
    const files = new Map<string, BundledFile>(
      (uploads ?? version?.files ?? [])
        .filter((file) => isValidSkillPath(file.path))
        .map((file) => [file.path, file]),
    );
    return {
      h1: "h2",
      h2: "h3",
      h3: "h4",
      h4: "h5",
      h5: "h6",
      a: ({ href = "", children }) => {
        const file = files.get(bundledPath(href) ?? "");
        if (file)
          return (
            <SkillFileLink file={file} version={version}>
              {children}
            </SkillFileLink>
          );
        if (/^(https?:\/\/|mailto:)/i.test(href))
          return (
            <a href={href} target="_blank" rel="noopener noreferrer">
              {children}
            </a>
          );
        return <span>{children}</span>;
      },
      img: ({ src, alt = "" }) => {
        const file =
          typeof src === "string"
            ? files.get(bundledPath(src) ?? "")
            : undefined;
        if (!file) return <span>{alt}</span>;
        const type = imageTypes[file.path.split(".").pop()!.toLowerCase()];
        return typeof type === "string" ? (
          <BundledImage file={file} version={version} alt={alt} type={type} />
        ) : (
          <SkillFileLink file={file} version={version}>
            {alt || file.path}
          </SkillFileLink>
        );
      },
    };
  }, [version, uploads]);
  return (
    <div className={styles.markdown} data-testid={testId}>
      <MarkdownRenderer
        content={content}
        components={components}
        allowHtml={false}
      />
    </div>
  );
}
