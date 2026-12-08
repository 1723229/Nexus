import React from "react";
import { useTranslation } from "react-i18next";
import { FolderOpen } from "lucide-react";
import styles from "./files-workspace.module.css";

import { CopyToClipboardButton } from "#/components/shared/buttons/copy-to-clipboard-button";
import { I18nKey } from "#/i18n/declaration";
import { copyToClipboard } from "#/utils/copy-to-clipboard";
import { displayErrorToast } from "#/utils/custom-toast-handlers";

interface WorkspacePathProps {
  path?: string | null;
}

export function WorkspacePath({ path }: WorkspacePathProps) {
  const { t } = useTranslation("nexus");
  const [isCopied, setIsCopied] = React.useState(false);
  const workspacePath = path?.trim();

  React.useEffect(() => {
    if (!isCopied) return undefined;

    const timeout = window.setTimeout(() => setIsCopied(false), 2000);
    return () => window.clearTimeout(timeout);
  }, [isCopied]);

  if (!workspacePath) return null;

  const handleCopy = async () => {
    if (await copyToClipboard(workspacePath)) {
      setIsCopied(true);
    } else {
      displayErrorToast(t(I18nKey.CHAT_INTERFACE$CHAT_MESSAGE_COPY_FAILED));
    }
  };

  return (
    <div className={styles.path} data-testid="files-tab-workspace-path">
      <FolderOpen size={14} className="shrink-0" aria-hidden />
      <span className="shrink-0">{t(I18nKey.WORKSPACE$TITLE)}</span>
      <span
        className="min-w-0 flex-1 truncate font-mono text-foreground"
        data-testid="files-tab-workspace-path-value"
        title={workspacePath}
      >
        {workspacePath}
      </span>
      <CopyToClipboardButton
        isHidden={false}
        isDisabled={isCopied}
        onClick={handleCopy}
        mode={isCopied ? "copied" : "copy"}
      />
    </div>
  );
}
