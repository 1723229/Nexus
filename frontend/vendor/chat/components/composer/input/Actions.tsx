import type { MouseEvent, ReactNode, RefObject } from 'react';
import SendButton from '../SendButton';
import StopButton from '../StopButton';

export interface ComposerActionsProps {
  /** The draft, so the send button can tell an empty composer from one with something to send. */
  text: string;
  /** The button the composer's form submits through. */
  submitButtonRef: RefObject<HTMLButtonElement>;
  /** A turn is running in this conversation. */
  isSubmitting: boolean;
  /** The composer is the answer box of a paused ask, so it sends even while a turn runs. */
  answersAsk: boolean;
  /** Nothing to send to: no endpoint is selected. */
  hasEndpoint: boolean;
  /** Files ready to go with the next message. */
  fileCount: number;
  /** Send is unavailable for a reason other than a running turn (loading files, locked, ...). */
  sendDisabled: boolean;
  showStopButton: boolean;
  setShowStopButton: (value: boolean) => void;
  stop: (e: MouseEvent<HTMLButtonElement>) => void;
  canStop: boolean;
}

/** Send while idle; while a turn runs, Stop in its place. Nothing is sent to a turn that is running. */
export default function ComposerActions({
  text,
  submitButtonRef,
  isSubmitting,
  answersAsk,
  hasEndpoint,
  fileCount,
  sendDisabled,
  showStopButton,
  setShowStopButton,
  stop,
  canStop,
}: ComposerActionsProps): ReactNode {
  if (isSubmitting && !answersAsk && showStopButton) {
    return <StopButton stop={stop} setShowStopButton={setShowStopButton} canStop={canStop} />;
  }
  if (!hasEndpoint) {
    return null;
  }
  return (
    <SendButton
      ref={submitButtonRef}
      text={text}
      fileCount={fileCount}
      disabled={sendDisabled || (isSubmitting && !answersAsk)}
    />
  );
}
