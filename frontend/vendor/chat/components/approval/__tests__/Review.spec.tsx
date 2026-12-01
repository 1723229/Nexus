/**
 * @jest-environment jsdom
 */
import React, { useEffect } from 'react';
import { Provider as JotaiProvider, createStore } from 'jotai';
import { act, fireEvent, render, screen } from '@testing-library/react';
import type { Agents } from 'librechat-data-provider';
import type { ApprovalRequestRenderProps, ApprovalReviewCopy } from '../Review';
import type { ResumeSubmitTransport } from '../context';
import { pendingApprovalActionFamily } from '../../../react/approval';
import { PendingToolApprovalButton, PendingToolApprovalPanel } from '../Review';
import { composerOverlayCountFamily } from '../../../react/overlay';
import ApprovalProvider, { ResumeSubmitContext, useApprovalContext } from '../context';

const localize: ApprovalReviewCopy = (key, values) => {
  const labels: Record<string, string> = {
    com_ui_review_action: 'Review 1 action',
    com_ui_review_actions: `Review ${values?.[0]} actions`,
    com_ui_review_run_command: 'Run command',
    com_ui_review_create_file: `Create ${values?.[0]}`,
    com_ui_review_create_file_generic: 'Create file',
    com_ui_review_edit_file: `Edit ${values?.[0]}`,
    com_ui_review_edit_file_generic: 'Edit file',
    com_ui_proposed_command: 'Proposed command',
    com_ui_proposed_contents: 'Proposed contents',
    com_ui_proposed_replacements: 'Proposed replacements',
    com_ui_proposed_arguments: 'Proposed arguments',
    com_ui_decisions_selected: `${values?.[0]} of ${values?.[1]} decisions selected`,
    com_ui_approve: 'Approve',
    com_ui_reject: 'Reject',
    com_ui_continue: 'Continue',
    com_ui_submitting: 'Submitting',
    com_ui_collapse: 'Collapse',
  };
  return labels[key] ?? key;
};

function FakeRequest({ approval, toolCallId }: ApprovalRequestRenderProps) {
  const { registerToolCall, unregisterToolCall, setDecision } = useApprovalContext();
  useEffect(() => {
    registerToolCall(approval.actionId, toolCallId);
    return () => unregisterToolCall(approval.actionId, toolCallId);
  }, [approval.actionId, toolCallId, registerToolCall, unregisterToolCall]);
  return (
    <button
      type="button"
      onClick={() =>
        setDecision(approval.actionId, toolCallId, {
          tool_call_id: toolCallId,
          decision: 'approve',
        })
      }
    >
      Approve
    </button>
  );
}

function renderRequest(props: ApprovalRequestRenderProps) {
  return <FakeRequest {...props} />;
}

jest.mock('@librechat/client', () => ({
  Button: jest
    .requireActual('react')
    .forwardRef(
      (
        { children, ...props }: React.ButtonHTMLAttributes<HTMLButtonElement>,
        ref: React.Ref<HTMLButtonElement>,
      ) => (
        <button ref={ref} {...props}>
          {children}
        </button>
      ),
    ),
  TextareaAutosize: (props: React.TextareaHTMLAttributes<HTMLTextAreaElement>) => (
    <textarea {...props} />
  ),
  TooltipAnchor: ({ render }: { render: React.ReactNode }) => render,
}));

const pendingAction: Agents.PendingAction = {
  actionId: 'action-1',
  streamId: 'stream-1',
  conversationId: 'conversation-1',
  createdAt: 1000,
  payload: {
    type: 'tool_approval',
    action_requests: [
      {
        name: 'create_file',
        source: 'librechat_code',
        tool_call_id: 'call-1',
        arguments: { path: 'src/new.ts', content: 'export const value = 1;' },
      },
      {
        name: 'bash_tool',
        source: 'librechat_code',
        tool_call_id: 'call-2',
        arguments: { command: 'npm test -- new' },
      },
    ],
    review_configs: [
      {
        action_name: 'create_file',
        tool_call_id: 'call-1',
        allowed_decisions: ['approve', 'reject'],
      },
      {
        action_name: 'bash_tool',
        tool_call_id: 'call-2',
        allowed_decisions: ['approve', 'reject'],
      },
    ],
  },
};

describe('PendingToolApproval', () => {
  test('reviews the authoritative batch beside the composer and can be collapsed', async () => {
    const jotaiStore = createStore();
    jotaiStore.set(pendingApprovalActionFamily('conversation-1'), pendingAction);
    render(
      <JotaiProvider store={jotaiStore}>
        <ApprovalProvider pendingAction={pendingAction}>
          <PendingToolApprovalPanel
            conversationId="conversation-1"
            localize={localize}
            renderRequest={renderRequest}
          />
          <PendingToolApprovalButton conversationId="conversation-1" localize={localize} />
        </ApprovalProvider>
      </JotaiProvider>,
    );

    expect(await screen.findByRole('region', { name: 'Review 2 actions' })).toBeInTheDocument();
    expect(jotaiStore.get(composerOverlayCountFamily('conversation-1'))).toBe(1);
    expect(screen.getByText(/Create src\/new\.ts/)).toBeInTheDocument();
    expect(screen.getByText('npm test -- new')).toBeInTheDocument();
    expect(screen.getByText('0 of 2 decisions selected')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Continue' })).toBeDisabled();

    const approvals = screen.getAllByRole('button', { name: 'Approve' });
    fireEvent.click(approvals[0]);
    expect(screen.getByRole('button', { name: 'Continue' })).toBeDisabled();
    fireEvent.click(approvals[1]);
    expect(screen.getByRole('button', { name: 'Continue' })).toBeEnabled();
    expect(screen.getByText('2 of 2 decisions selected')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Collapse' }));
    expect(screen.queryByRole('region', { name: 'Review 2 actions' })).not.toBeInTheDocument();
    expect(jotaiStore.get(composerOverlayCountFamily('conversation-1'))).toBe(0);
    expect(screen.getByTestId('pending-tool-approval-button')).toHaveAttribute(
      'aria-expanded',
      'false',
    );
  });

  describe('resuming through the host', () => {
    /** A transport whose submissions stay pending until the test settles them. */
    const createTransport = () => {
      const settle: Array<{ resolve: () => void; reject: (reason: unknown) => void }> = [];
      const submitToolApproval = jest.fn(
        () =>
          new Promise<void>((resolve, reject) => {
            settle.push({ resolve, reject });
          }),
      );
      const transport: ResumeSubmitTransport = { submitToolApproval, submitAskAnswer: jest.fn() };
      return { transport, submitToolApproval, settle };
    };

    const renderWithTransport = (transport: ResumeSubmitTransport | null) => {
      const jotaiStore = createStore();
      jotaiStore.set(pendingApprovalActionFamily('conversation-1'), pendingAction);
      render(
        <JotaiProvider store={jotaiStore}>
          <ResumeSubmitContext.Provider value={transport}>
            <ApprovalProvider pendingAction={pendingAction}>
              <PendingToolApprovalPanel
                conversationId="conversation-1"
                localize={localize}
                renderRequest={renderRequest}
              />
            </ApprovalProvider>
          </ResumeSubmitContext.Provider>
        </JotaiProvider>,
      );
      return jotaiStore;
    };

    const approveBoth = async () => {
      await screen.findByRole('region', { name: 'Review 2 actions' });
      for (const approve of screen.getAllByRole('button', { name: 'Approve' })) {
        fireEvent.click(approve);
      }
    };

    test('Continue sends the whole batch and holds the review as submitting until the host accepts it', async () => {
      const { transport, submitToolApproval, settle } = createTransport();
      renderWithTransport(transport);
      await approveBoth();

      fireEvent.click(screen.getByRole('button', { name: 'Continue' }));
      expect(submitToolApproval).toHaveBeenCalledTimes(1);
      expect(submitToolApproval).toHaveBeenCalledWith('action-1', [
        { tool_call_id: 'call-1', decision: 'approve' },
        { tool_call_id: 'call-2', decision: 'approve' },
      ]);
      expect(screen.getByRole('button', { name: 'Submitting' })).toBeDisabled();

      /* Closing the review is the session's doing, when the agent's permission_resolved event arrives; the panel
         only has to have sent the batch once and not offer it again. */
      await act(async () => settle[0].resolve());
      expect(submitToolApproval).toHaveBeenCalledTimes(1);
    });

    test('a failed submit keeps the batch and lets Continue retry', async () => {
      const { transport, submitToolApproval, settle } = createTransport();
      renderWithTransport(transport);
      await approveBoth();

      fireEvent.click(screen.getByRole('button', { name: 'Continue' }));
      await act(async () => settle[0].reject(new Error('offline')));
      expect(screen.getByText('2 of 2 decisions selected')).toBeInTheDocument();

      fireEvent.click(screen.getByRole('button', { name: 'Continue' }));
      expect(submitToolApproval).toHaveBeenCalledTimes(2);
    });

    test('Continue does nothing while the host has no transport', async () => {
      renderWithTransport(null);
      await approveBoth();

      fireEvent.click(screen.getByRole('button', { name: 'Continue' }));
      expect(screen.getByRole('button', { name: 'Continue' })).toBeEnabled();
    });
  });

  describe('collapsing from the keyboard', () => {
    function Harness() {
      const triggerRef = React.useRef<HTMLButtonElement>(null);
      return (
        <>
          <PendingToolApprovalPanel
            conversationId="conversation-1"
            triggerRef={triggerRef}
            localize={localize}
            renderRequest={renderRequest}
          />
          <PendingToolApprovalButton
            conversationId="conversation-1"
            triggerRef={triggerRef}
            localize={localize}
          />
        </>
      );
    }

    const renderPanel = () => {
      const jotaiStore = createStore();
      jotaiStore.set(pendingApprovalActionFamily('conversation-1'), pendingAction);
      render(
        <JotaiProvider store={jotaiStore}>
          <ApprovalProvider pendingAction={pendingAction}>
            <Harness />
          </ApprovalProvider>
        </JotaiProvider>,
      );
      return jotaiStore;
    };

    test('Escape collapses the panel, keeps decisions and returns focus to the toggle', async () => {
      renderPanel();
      await screen.findByRole('region', { name: 'Review 2 actions' });
      const approve = screen.getAllByRole('button', { name: 'Approve' })[0];
      fireEvent.click(approve);
      approve.focus();

      fireEvent.keyDown(approve, { key: 'Escape', isComposing: true });
      fireEvent.keyDown(approve, { key: 'Escape', keyCode: 229 });
      fireEvent.keyDown(approve, { key: 'Escape', shiftKey: true });
      expect(screen.getByRole('region', { name: 'Review 2 actions' })).toBeInTheDocument();

      fireEvent.keyDown(approve, { key: 'Escape' });
      expect(screen.queryByRole('region', { name: 'Review 2 actions' })).not.toBeInTheDocument();
      const toggle = screen.getByTestId('pending-tool-approval-button');
      expect(toggle).toHaveFocus();
      expect(toggle).toHaveAttribute('aria-expanded', 'false');

      fireEvent.click(toggle);
      expect(screen.getByText('1 of 2 decisions selected')).toBeInTheDocument();
    });

    test('the Collapse button also returns focus to the toggle', async () => {
      renderPanel();
      await screen.findByRole('region', { name: 'Review 2 actions' });
      fireEvent.click(screen.getByRole('button', { name: 'Collapse' }));
      expect(screen.getByTestId('pending-tool-approval-button')).toHaveFocus();
    });
  });
});
