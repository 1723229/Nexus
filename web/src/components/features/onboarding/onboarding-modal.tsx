import React from "react";
import { useTranslation } from "react-i18next";
import { ModalBackdrop } from "#/components/shared/modals/modal-backdrop";
import {
  MODAL_MAX_WIDTH_VIEWPORT,
  modalWidthClassName,
} from "#/components/shared/modals/modal-body";
import { I18nKey } from "#/i18n/declaration";
import { cn } from "#/utils/utils";
import { OnboardingProgressBar } from "./onboarding-progress-bar";
import {
  ChooseAgentStep,
  type OnboardingAgentId,
} from "./steps/choose-agent-step";
import { SetupAcpSecretsStep } from "./steps/setup-acp-secrets-step";
import { SayHelloStep } from "./steps/say-hello-step";

/** The three steps, in order: pick an agent, give it credentials, say hello. */
type OnboardingPhase = "agent" | "setup" | "hello";

const PHASE_ORDER: readonly OnboardingPhase[] = ["agent", "setup", "hello"];

interface SlideProps {
  /** Index of this slide in the step sequence. */
  index: number;
  /** Index of the currently visible step. */
  currentStep: number;
  children: React.ReactNode;
}

/**
 * One step panel inside the slide rail.
 *
 * Only the active slide is in normal flow — it drives the surrounding
 * container's height. Inactive slides are absolutely positioned so
 * they don't add their height to the modal box (which previously made
 * the modal "overhang" with empty space sized to the tallest step).
 *
 * Each slide is translated horizontally by `(index - currentStep) *
 * 100%` so the active step sits at offset 0, with prior steps off to
 * the left and upcoming steps off to the right. Changes to
 * `currentStep` smoothly animate the transform.
 */
function Slide({ index, currentStep, children }: SlideProps) {
  const isActive = index === currentStep;
  const offsetPct = (index - currentStep) * 100;
  return (
    <div
      data-testid={`onboarding-slide-${index}`}
      data-active={isActive}
      aria-hidden={!isActive}
      style={
        { "--onboarding-slide-offset": `${offsetPct}%` } as React.CSSProperties
      }
      className={cn(
        "w-full translate-x-(--onboarding-slide-offset) transition-transform duration-300 ease-out",
        // Inactive slides are taken out of flow so the rail's height
        // tracks just the active step; they stay overlaid via inset-0
        // so they slide in/out of view across the same horizontal box.
        !isActive && "pointer-events-none absolute inset-0",
      )}
    >
      {children}
    </div>
  );
}

interface OnboardingModalProps {
  /** Called when the user dismisses the modal (skip / X / launch). */
  onClose: () => void;
  /** Optional slide index for dev preview (`?previewOnboardingStep=`). */
  initialStep?: number;
  /** When true, skip/close does not persist onboarding completion. */
  isPreview?: boolean;
}

/**
 * Top-level onboarding modal for first-time users: choose an agent, give it
 * credentials unless the administrator already supplies a default, then say hello
 * (which creates a fresh conversation and closes).
 *
 * Each step lives in its own slide and the rail is translated horizontally by
 * step index, so moving between steps animates the new step in from the right.
 */
export function OnboardingModal({
  onClose,
  initialStep = 0,
  isPreview = false,
}: OnboardingModalProps) {
  const { t } = useTranslation("nexus");
  const [phase, setPhase] = React.useState<OnboardingPhase>(
    () =>
      PHASE_ORDER[Math.min(Math.max(initialStep, 0), PHASE_ORDER.length - 1)],
  );
  const [selectedAgentId, setSelectedAgentId] =
    React.useState<OnboardingAgentId>("claude-code");

  const totalSteps = PHASE_ORDER.length;
  const currentStep = PHASE_ORDER.indexOf(phase);

  const goNext = React.useCallback(() => {
    setPhase(
      (prev) =>
        PHASE_ORDER[Math.min(PHASE_ORDER.indexOf(prev) + 1, totalSteps - 1)],
    );
  }, [totalSteps]);
  const goBack = React.useCallback(() => {
    setPhase((prev) => PHASE_ORDER[Math.max(PHASE_ORDER.indexOf(prev) - 1, 0)]);
  }, []);

  return (
    // No `onClose`: the flow must only be dismissed via explicit actions
    // (the skip button or launching), never by an errant backdrop click or Escape.
    <ModalBackdrop aria-label={t(I18nKey.ONBOARDING$TITLE)}>
      <div className="relative flex flex-col items-center gap-4">
        <section
          data-testid="onboarding-modal"
          data-current-step={currentStep}
          data-preview={isPreview ? "true" : undefined}
          className={cn(
            "flex flex-col gap-6 overflow-hidden rounded-2xl border border-contrast/10 bg-base-secondary shadow-2xl",
            modalWidthClassName("lg"),
            MODAL_MAX_WIDTH_VIEWPORT,
            "onboarding-viewport-height",
          )}
        >
          <header className="flex flex-col gap-3 px-7 pt-7 shrink-0">
            <OnboardingProgressBar
              currentStep={currentStep}
              totalSteps={totalSteps}
            />
          </header>

          <div
            data-testid="onboarding-scroll-area"
            className="min-h-0 overflow-y-auto custom-scrollbar-always px-7 pb-7"
          >
            <div
              data-testid="onboarding-slide-rail"
              data-current-step={currentStep}
              className="relative overflow-clip"
            >
              <Slide index={0} currentStep={currentStep}>
                <ChooseAgentStep
                  selectedAgentId={selectedAgentId}
                  onSelect={setSelectedAgentId}
                  onNext={goNext}
                />
              </Slide>
              <Slide index={1} currentStep={currentStep}>
                <SetupAcpSecretsStep
                  providerKey={selectedAgentId}
                  isActive={phase === "setup"}
                  onBack={goBack}
                  onNext={goNext}
                />
              </Slide>
              <Slide index={2} currentStep={currentStep}>
                <SayHelloStep
                  onBack={goBack}
                  onClose={onClose}
                  onLaunched={onClose}
                />
              </Slide>
            </div>
          </div>
        </section>

        {currentStep < totalSteps - 1 ? (
          <button
            type="button"
            data-testid="onboarding-skip"
            onClick={onClose}
            className="rounded-md px-3 py-2 text-sm text-muted transition-colors hover:bg-contrast/5 hover:text-contrast cursor-pointer"
          >
            {t(I18nKey.ONBOARDING$SKIP)}
          </button>
        ) : null}
      </div>
    </ModalBackdrop>
  );
}
