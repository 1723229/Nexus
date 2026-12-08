import { useId, useState } from "react";
import { LoaderCircle, ScrollText } from "lucide-react";
import { Button, Dialog, DialogTrigger, Popover } from "react-aria-components";
import { useTranslation } from "react-i18next";
import { useContextWindowUsage } from "#/hooks/use-context-window-usage";
import { useSelectConversationTab } from "#/hooks/use-select-conversation-tab";
import { useCompactContextAction } from "#/hooks/use-compact-context-action";
import { StyledTooltip } from "#/components/shared/buttons/styled-tooltip";
import { useAgentServerUIAppearance } from "#/components/providers/agent-server-ui-root";
import { I18nKey } from "#/i18n/declaration";
import { cn } from "#/utils/utils";
import { chatInputIconButtonClassName } from "#/utils/form-control-classes";
import { getContextWindowUsagePercentage } from "#/utils/format-token-count";
import { getContextFillTone } from "#/components/features/conversation/usage-panel/context-meter";
import { ContextWindowRing } from "./context-window-ring";
import styles from "../composer.module.css";

const TONE_BAR_CLASS = {
  neutral: "bg-[var(--nx-context-window-foreground)]",
  warning: "bg-feedback-warning",
  danger: "bg-status-error",
} as const;

const TONE_LABEL_CLASS = {
  neutral: "text-foreground",
  warning: "text-feedback-warning",
  danger: "text-feedback-error",
} as const;

export function ContextWindowMeter() {
  const { t, i18n } = useTranslation("nexus");
  const appearance = useAgentServerUIAppearance();
  const usage = useContextWindowUsage();
  const { navigateToTab } = useSelectConversationTab();
  const [isOpen, setOpen] = useState(false);
  const descriptionId = useId();
  const { handleCompact, isCompacting, isDisabled, description } =
    useCompactContextAction(usage?.perTurnToken ?? 0);

  if (!usage) {
    return null;
  }

  const usagePercentage = getContextWindowUsagePercentage(
    usage.perTurnToken,
    usage.contextWindow,
  );
  const language = i18n.resolvedLanguage || i18n.language;
  const percent = new Intl.NumberFormat(language, { style: "percent" }).format(
    usagePercentage / 100,
  );
  const compact = new Intl.NumberFormat(language, {
    notation: "compact",
    maximumFractionDigits: 1,
  });
  const number = new Intl.NumberFormat(language);
  const tokenCount = (value: number | null) =>
    value === null ? "—" : number.format(value);
  const title = t(I18nKey.CONVERSATION$CONTEXT_WINDOW);
  const tone = getContextFillTone(usagePercentage);

  return (
    <DialogTrigger isOpen={isOpen} onOpenChange={setOpen}>
      <StyledTooltip
        content={t(I18nKey.CHAT_INTERFACE$SHOW_CONTEXT)}
        placement="top"
        isDisabled={isOpen}
      >
        <Button
          className={cn(
            chatInputIconButtonClassName,
            "size-8 data-[pressed]:bg-contrast/10 aria-expanded:bg-contrast/10",
          )}
          aria-label={`${t(I18nKey.CHAT_INTERFACE$CONTEXT_WINDOW_METER_LABEL)} ${percent}`}
          data-testid="context-window-meter"
        >
          <ContextWindowRing percentage={usagePercentage} />
        </Button>
      </StyledTooltip>

      <Popover
        placement="top"
        offset={8}
        className={styles.contextPopover}
        data-theme={appearance}
      >
        <Dialog
          aria-label={title}
          data-testid="context-window-meter-popover"
          className="flex flex-col gap-3 text-sm outline-none"
        >
          <div className="flex items-baseline justify-between gap-2 text-muted">
            <span>
              {title}{" "}
              <strong className={TONE_LABEL_CLASS[tone]}>{percent}</strong>
            </span>
            <span
              className="shrink-0 tabular-nums"
              title={`${number.format(usage.perTurnToken)} / ${number.format(usage.contextWindow)}`}
            >
              {compact.format(usage.perTurnToken)} /{" "}
              {compact.format(usage.contextWindow)}
            </span>
          </div>
          <Button
            data-testid="context-window-meter-bar-button"
            aria-label={`${t(I18nKey.COMMON$USAGE)} ${percent}`}
            className="relative h-2 w-full cursor-pointer overflow-hidden rounded-full bg-contrast/8 focus-visible:ring-2 focus-visible:ring-contrast"
            onPress={() => {
              setOpen(false);
              navigateToTab("usage");
            }}
          >
            <span
              className={cn(
                "absolute inset-y-0 start-0 rounded-full",
                TONE_BAR_CLASS[tone],
              )}
              style={{
                width: `${usagePercentage}%`,
                minWidth: usagePercentage > 0 ? 2 : 0,
              }}
            />
          </Button>
          <dl className="grid grid-cols-2 gap-x-4 text-muted">
            <div className="flex min-w-0 items-baseline justify-between gap-2">
              <dt>{t(I18nKey.CHAT_CONTEXT$TOTAL_INPUT)}</dt>
              <dd className="font-semibold tabular-nums text-foreground">
                {tokenCount(usage.inputTokens)}
              </dd>
            </div>
            <div className="flex min-w-0 items-baseline justify-between gap-2">
              <dt>{t(I18nKey.CHAT_CONTEXT$TOTAL_OUTPUT)}</dt>
              <dd className="font-semibold tabular-nums text-foreground">
                {tokenCount(usage.outputTokens)}
              </dd>
            </div>
          </dl>
          <div className="border-t border-contrast/10 pt-3">
            <Button
              data-testid="context-window-compact-button"
              isDisabled={isDisabled}
              aria-busy={isCompacting}
              aria-describedby={descriptionId}
              className="flex min-h-9 w-full cursor-pointer items-center justify-center gap-2 rounded-xl border border-contrast/12 px-3 font-medium hover:bg-contrast/5 focus-visible:ring-2 focus-visible:ring-contrast disabled:cursor-not-allowed disabled:opacity-50"
              onPress={handleCompact}
            >
              {isCompacting ? (
                <LoaderCircle
                  className="size-4 motion-safe:animate-spin"
                  aria-hidden
                />
              ) : (
                <ScrollText className="size-4" aria-hidden />
              )}
              {t(I18nKey.CONVERSATION$COMPACT_CONTEXT)}
            </Button>
            <span id={descriptionId} className="sr-only">
              {description}
            </span>
          </div>
        </Dialog>
      </Popover>
    </DialogTrigger>
  );
}
