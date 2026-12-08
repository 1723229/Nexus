import { useId, useRef, useState, type CSSProperties } from "react";
import { ChevronDown, CircleHelp, LoaderCircle } from "lucide-react";
import { Button, Dialog, DialogTrigger, Popover } from "react-aria-components";
import { useTranslation } from "react-i18next";
import {
  type ACPEffortChoice,
  labelForAcpEffort,
} from "#/constants/acp-providers";
import { useAgentServerUIAppearance } from "#/components/providers/agent-server-ui-root";
import { I18nKey } from "#/i18n/declaration";
import styles from "../composer.module.css";

const effortLabels: Partial<Record<string, I18nKey>> = {
  none: I18nKey.CHAT_EFFORT$NONE,
  minimal: I18nKey.CHAT_EFFORT$MINIMAL,
  low: I18nKey.CHAT_EFFORT$LOW,
  medium: I18nKey.CHAT_EFFORT$MEDIUM,
  high: I18nKey.CHAT_EFFORT$HIGH,
  xhigh: I18nKey.CHAT_EFFORT$EXTRA_HIGH,
  max: I18nKey.CHAT_EFFORT$MAX,
  ultra: I18nKey.CHAT_EFFORT$ULTRA,
  auto: I18nKey.CHAT_EFFORT$AUTO,
  default: I18nKey.CHAT_EFFORT$DEFAULT,
};
const modeValues = new Set(["auto", "default"]);

export interface EffortPickerProps {
  choices: readonly ACPEffortChoice[];
  current: string | null;
  select: (value: string) => void;
  disabled?: boolean;
  isSaving?: boolean;
  error?: string;
  home?: boolean;
}

export function EffortPicker({
  choices,
  current,
  select,
  disabled = false,
  isSaving = false,
  error,
  home = false,
}: EffortPickerProps) {
  const { t } = useTranslation("nexus");
  const appearance = useAgentServerUIAppearance();
  const helpId = useId();
  const [preview, setPreview] = useState<number | null>(null);
  const [helpPinned, setHelpPinned] = useState(false);
  const dragging = useRef(false);
  if (!choices.length) return null;

  const label = (value: string | null) => {
    const key = value ? effortLabels[value] : undefined;
    return key
      ? t(key)
      : (labelForAcpEffort(value, choices) ?? t(I18nKey.CHAT_EFFORT$DEFAULT));
  };
  const title = t(I18nKey.CHAT_EFFORT$TITLE);
  const level = label(current);
  const graded = choices.filter(({ value }) => !modeValues.has(value));
  const modes = choices.filter(({ value }) => modeValues.has(value));
  const selectedIndex = graded.findIndex(({ value }) => value === current);
  const shownIndex =
    preview === null
      ? Math.max(0, selectedIndex)
      : Math.min(preview, graded.length - 1);
  const setLevel = (value: string) => {
    if (!disabled && !isSaving && value !== current) select(value);
  };
  const modeButton = ({ value }: ACPEffortChoice) => (
    <Button
      key={value}
      isDisabled={disabled || isSaving}
      aria-pressed={current === value}
      className={styles.effortMode}
      onPress={() => setLevel(value)}
    >
      {label(value)}
    </Button>
  );

  return (
    <DialogTrigger
      onOpenChange={() => {
        dragging.current = false;
        setPreview(null);
        setHelpPinned(false);
      }}
    >
      <Button
        className={styles.effortTrigger}
        isDisabled={disabled}
        aria-label={t(I18nKey.CHAT_EFFORT$CURRENT, { level })}
        isPending={isSaving}
      >
        <span>{level}</span>
        {isSaving ? (
          <LoaderCircle
            size={13}
            className="motion-safe:animate-spin"
            aria-hidden
          />
        ) : (
          <ChevronDown className={styles.effortChevron} size={13} aria-hidden />
        )}
      </Button>
      <Popover
        placement={home ? "bottom" : "top"}
        offset={8}
        data-theme={appearance}
        className={styles.effortPopover}
      >
        <Dialog aria-label={title} className={styles.effortDialog}>
          {graded.length > 1 && (
            <div
              className={styles.effortTrack}
              style={
                {
                  "--effort-progress": shownIndex / (graded.length - 1),
                } as CSSProperties
              }
              data-inactive={selectedIndex < 0 && preview === null}
            >
              <div className={styles.effortTicks} aria-hidden>
                {graded.map(({ value }, index) => (
                  <span
                    key={value}
                    data-active={
                      (selectedIndex >= 0 || preview !== null) &&
                      index <= shownIndex
                    }
                  />
                ))}
              </div>
              <input
                type="range"
                className={styles.effortSlider}
                data-testid="effort-track"
                aria-label={title}
                aria-valuetext={label(
                  preview === null ? current : graded[shownIndex].value,
                )}
                min={0}
                max={graded.length - 1}
                value={shownIndex}
                disabled={disabled || isSaving}
                onChange={(event) => {
                  const index = event.currentTarget.valueAsNumber;
                  if (dragging.current) setPreview(index);
                  else setLevel(graded[index].value);
                }}
                onPointerDown={(event) => {
                  if (event.button !== 0) return;
                  dragging.current = true;
                  event.currentTarget.setPointerCapture(event.pointerId);
                }}
                onPointerUp={(event) => {
                  if (!dragging.current) return;
                  dragging.current = false;
                  setPreview(null);
                  setLevel(graded[event.currentTarget.valueAsNumber].value);
                }}
                onPointerCancel={() => {
                  dragging.current = false;
                  setPreview(null);
                }}
                onLostPointerCapture={() => {
                  if (!dragging.current) return;
                  dragging.current = false;
                  setPreview(null);
                }}
              />
            </div>
          )}
          <div className={styles.effortFooter}>
            <span>{title}</span>
            {graded.length === 1 && modeButton(graded[0])}
            {modes.map(modeButton)}
            <div className={styles.effortHelpAnchor} data-pinned={helpPinned}>
              <button
                type="button"
                aria-label={t(I18nKey.CHAT_EFFORT$HELP_LABEL)}
                aria-describedby={helpId}
                aria-pressed={helpPinned}
                className={styles.effortHelp}
                onClick={() => setHelpPinned((open) => !open)}
              >
                <CircleHelp size={15} aria-hidden />
              </button>
              <div
                id={helpId}
                role="tooltip"
                className={styles.effortHelpTooltip}
              >
                {t(I18nKey.CHAT_EFFORT$HELP)}
              </div>
            </div>
          </div>
          {error && (
            <p role="alert" className="text-feedback-error">
              {error}
            </p>
          )}
        </Dialog>
      </Popover>
    </DialogTrigger>
  );
}
