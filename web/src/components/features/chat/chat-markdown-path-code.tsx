import React, { createContext, useContext } from "react";
import type { ExtraProps } from "react-markdown";
import { fromMarkdown } from "mdast-util-from-markdown";
import { visit } from "unist-util-visit";
import { ArrowUpRight, FileText, Paperclip } from "lucide-react";
import ConversationService from "#/api/conversation-service/conversation-service.api";
import { useOptionalConversationId } from "#/hooks/use-conversation-id";
import { useWorkspaceFiles } from "#/hooks/query/use-workspace-files";
import { openWorkspaceFile } from "#/services/canvas-ui";
import {
  getPathBasename,
  looksLikeWorkspaceFilePath,
  toFilesTabPath,
} from "#/utils/path-utils";
import { cn } from "#/utils/utils";
import { code as defaultCode } from "../markdown/code";
import { anchor as defaultAnchor } from "../markdown/anchor";
import { readChatAttachmentNote } from "#/utils/chat-attachment-note";

/** True while rendering Markdown descendants of an existing `<a>`. */
const InMarkdownLinkContext = createContext(false);
export const ReplyWorkspaceLinksContext = createContext<string[]>([]);

/**
 * Workspace paths available for chat Markdown linking. Absent outside
 * ChatInterface (e.g. unit tests) so ChatCode never requires QueryClient.
 */
export const WorkspaceFilesForChatContext = createContext<string[] | undefined>(
  undefined,
);

/** Fetches workspace files once for the chat tree and exposes them to path links. */
export function WorkspaceFilesForChatProvider({
  children,
}: {
  children: React.ReactNode;
}) {
  const { data } = useWorkspaceFiles();
  return (
    <WorkspaceFilesForChatContext.Provider value={data}>
      {children}
    </WorkspaceFilesForChatContext.Provider>
  );
}

type CodeProps = React.ClassAttributes<HTMLElement> &
  React.HTMLAttributes<HTMLElement> &
  ExtraProps;

type AnchorProps = React.ClassAttributes<HTMLAnchorElement> &
  React.AnchorHTMLAttributes<HTMLAnchorElement> &
  ExtraProps;

type StrongProps = React.ClassAttributes<HTMLElement> &
  React.HTMLAttributes<HTMLElement> &
  ExtraProps;

/** Flatten React children to plain text, or null if mixed nodes. */
function getPlainText(children: React.ReactNode): string | null {
  if (children == null || typeof children === "boolean") return "";
  if (typeof children === "string" || typeof children === "number") {
    return String(children);
  }
  if (Array.isArray(children)) {
    const parts = children.map(getPlainText);
    if (parts.some((part) => part === null)) return null;
    return parts.join("");
  }
  return null;
}

/**
 * Only link paths that currently exist in the conversation workspace.
 * workingDir comes from ConversationService — same source as navigate_to_file.
 */
function matchWorkspacePath(candidate: string, files: string[] | undefined) {
  if (
    !files?.length ||
    !candidate ||
    /^(?![A-Za-z]:[\\/])(?:[\w+.-]+:|[/\\]{2})/.test(candidate)
  )
    return null;
  const workingDir =
    ConversationService.getCurrentConversation()?.workspace?.working_dir;
  const normalized = toFilesTabPath(candidate, workingDir);
  if (
    !normalized ||
    normalized.split("/").some((part) => !part || part === "..")
  )
    return null;
  return files.includes(normalized) ? normalized : null;
}

function useExistingWorkspacePath(candidate: string): string | null {
  const files = useContext(WorkspaceFilesForChatContext);
  return looksLikeWorkspaceFilePath(candidate)
    ? matchWorkspacePath(candidate, files)
    : null;
}

function matchMarkdownLink(href: string, files: string[] | undefined) {
  if (/[?#]/.test(href)) return null;
  try {
    return matchWorkspacePath(decodeURIComponent(href), files);
  } catch {
    return null;
  }
}

export function useWorkspaceMessageFiles(
  message: string,
  kind?: "reply" | "upload",
) {
  const available = useContext(WorkspaceFilesForChatContext);
  return React.useMemo(() => {
    if (available?.length && kind === "reply" && message.includes("](")) {
      const paths = new Set<string>();
      visit(fromMarkdown(message), "link", (node) => {
        const path = matchMarkdownLink(node.url, available);
        if (path) paths.add(path);
      });
      return { body: message, paths: [...paths] };
    }
    const note =
      available?.length && kind === "upload"
        ? readChatAttachmentNote(message)
        : null;
    if (note) {
      const paths = note.paths.map((path) =>
        matchWorkspacePath(path, available),
      );
      if (paths.every((path): path is string => path !== null))
        return { body: note.text, paths: [...new Set(paths)] };
    }
    return { body: message, paths: [] };
  }, [message, kind, available]);
}

export function WorkspaceMessageFileList({
  paths,
  upload = false,
}: {
  paths: string[];
  upload?: boolean;
}) {
  const { conversationId } = useOptionalConversationId();
  if (!paths.length) return null;
  const Icon = upload ? Paperclip : FileText;
  return (
    <ul className="my-2 flex max-w-full flex-wrap gap-2">
      {paths.map((path) => (
        <li key={path} className="min-w-0 max-w-full">
          <button
            type="button"
            data-testid={
              upload ? "chat-uploaded-workspace-file" : "reply-workspace-file"
            }
            title={path}
            className="group flex min-h-10 max-w-full cursor-pointer items-center gap-2 rounded-lg border border-border bg-canvas-base py-1 ps-1 pe-2.5 text-start text-sm font-medium text-foreground hover:bg-surface focus-visible:outline-2 focus-visible:outline-focus [@media(pointer:coarse)]:min-h-11"
            onClick={() => openWorkspaceFile(path, conversationId)}
          >
            <span className="grid size-7 shrink-0 place-items-center rounded-md bg-surface-raised text-muted">
              <Icon size={15} aria-hidden />
            </span>
            <span className="truncate">{getPathBasename(path)}</span>
            <ArrowUpRight
              size={15}
              className="ms-1 shrink-0 text-muted group-hover:text-contrast"
              aria-hidden
            />
          </button>
        </li>
      ))}
    </ul>
  );
}

function ChatMarkdownPathLink({
  path,
  className,
  children,
}: {
  path: string;
  className?: string;
  children: React.ReactNode;
}) {
  const { conversationId } = useOptionalConversationId();

  return (
    <button
      type="button"
      data-testid="markdown-file-path-link"
      title={path}
      className={cn(
        className,
        "cursor-pointer rounded border border-surface-raised bg-surface-raised px-code-inline-x py-code-inline-y font-mono text-foreground hover:underline",
      )}
      onClick={(event) => {
        event.stopPropagation();
        openWorkspaceFile(path, conversationId);
      }}
    >
      {children}
    </button>
  );
}

/**
 * Chat-only inline code: existing workspace paths become Files-drawer buttons.
 * Nested under an existing Markdown link → stay plain `<code>`.
 */
export function ChatCode(props: CodeProps) {
  const { children, className } = props;
  const inLink = useContext(InMarkdownLinkContext);
  const match = /language-(\w+)/.exec(className || "");
  const codeString = String(children).replace(/\n$/, "");
  const isMultiline = String(children).includes("\n");
  const existingPath = useExistingWorkspacePath(
    !match && !isMultiline && !inLink ? codeString : "",
  );

  if (existingPath) {
    return (
      <ChatMarkdownPathLink path={existingPath} className={className}>
        {children}
      </ChatMarkdownPathLink>
    );
  }

  return defaultCode(props);
}

/**
 * Agents often emphasize paths with `**file.md**` instead of backticks.
 * Link those only when the whole strong span is an existing workspace file.
 */
export function ChatStrong(props: StrongProps) {
  const { children } = props;
  const inLink = useContext(InMarkdownLinkContext);
  const text = getPlainText(children)?.trim() ?? "";
  const existingPath = useExistingWorkspacePath(!inLink ? text : "");

  if (existingPath) {
    return (
      <ChatMarkdownPathLink path={existingPath}>
        {children}
      </ChatMarkdownPathLink>
    );
  }

  return <strong>{children}</strong>;
}

/** Marks descendants so nested path tokens are not turned into a button. */
export function ChatAnchor(props: AnchorProps) {
  const files = useContext(WorkspaceFilesForChatContext);
  const replyLinks = useContext(ReplyWorkspaceLinksContext);
  const path = props.href ? matchMarkdownLink(props.href, files) : null;
  return (
    <InMarkdownLinkContext.Provider value>
      {path ? (
        replyLinks.includes(path) ? (
          <span>{props.children}</span>
        ) : (
          <ChatMarkdownPathLink path={path}>
            {props.children}
          </ChatMarkdownPathLink>
        )
      ) : (
        defaultAnchor(props)
      )}
    </InMarkdownLinkContext.Provider>
  );
}
