/**
 * @jest-environment jsdom
 */
import React from 'react';
import { render, screen } from '@testing-library/react';
import type { ComposerActionsProps } from '../Actions';
import ComposerActions from '../Actions';

jest.mock('@librechat/client', () => ({
  ...jest.requireActual('@librechat/client'),
  useLocalize: () => (key: string) => key,
}));

jest.mock('@ariakit/react', () => ({
  ...jest.requireActual('@ariakit/react'),
  HovercardProvider: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
  HovercardAnchor: ({ render }: { render: React.ReactElement }) => render,
  Hovercard: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
}));

const renderActions = (props: Partial<ComposerActionsProps> = {}) =>
  render(
    <ComposerActions
      text=""
      submitButtonRef={React.createRef<HTMLButtonElement>()}
      isSubmitting={false}
      answersAsk={false}
      hasEndpoint
      fileCount={0}
      sendDisabled={false}
      showStopButton={false}
      setShowStopButton={jest.fn()}
      stop={jest.fn()}
      canStop
      {...props}
    />,
  );

const sendButton = () => screen.queryByTestId('send-button');
const stopButton = () => screen.queryByTestId('stop-generation-button');

describe('ComposerActions', () => {
  it('offers send when idle, and nothing without an endpoint', () => {
    const { unmount } = renderActions({ text: 'hello' });
    expect(sendButton()).toBeEnabled();
    unmount();

    renderActions({ hasEndpoint: false, text: 'hello' });
    expect(sendButton()).toBeNull();
    expect(stopButton()).toBeNull();
  });

  it('shows Stop in place of send while a turn runs', () => {
    renderActions({ isSubmitting: true, showStopButton: true, text: 'a second message' });
    expect(stopButton()).toBeVisible();
    expect(sendButton()).toBeNull();
  });

  it('does not send into a running turn: send stays disabled until Stop is shown', () => {
    renderActions({ isSubmitting: true, showStopButton: false, text: 'a second message' });
    expect(sendButton()).toBeDisabled();
    expect(stopButton()).toBeNull();
  });

  it('keeps send for the answer box of a paused ask, even while a turn runs', () => {
    renderActions({ isSubmitting: true, answersAsk: true, showStopButton: true, text: 'yes' });
    expect(sendButton()).toBeEnabled();
    expect(stopButton()).toBeNull();
  });

  it('disables send when the composer says it cannot send', () => {
    renderActions({ text: 'hello', sendDisabled: true });
    expect(sendButton()).toBeDisabled();
  });
});
