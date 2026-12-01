import React from 'react';
import { act, renderHook } from '@testing-library/react';
import { Provider as JotaiProvider, createStore } from 'jotai';
import type { ResumeSubmitTransport } from '../ApprovalContext';
import ApprovalProvider, {
  ResumeSubmitContext,
  useApprovalContext,
  useResumeSubmit,
} from '../ApprovalContext';

const makeTransport = (): ResumeSubmitTransport => ({
  submitToolApproval: jest.fn(async () => {}),
  submitAskAnswer: jest.fn(async () => {}),
});

const createWrapper = (transport: ResumeSubmitTransport | null) =>
  function ResumeWrapper({ children }: { children: React.ReactNode }) {
    const [jotaiStore] = React.useState(() => createStore());
    return (
      <JotaiProvider store={jotaiStore}>
        <ResumeSubmitContext.Provider value={transport}>
          <ApprovalProvider>{children}</ApprovalProvider>
        </ResumeSubmitContext.Provider>
      </JotaiProvider>
    );
  };

const decide = (result: { current: { approval: ReturnType<typeof useApprovalContext> } }) => {
  result.current.approval.registerToolCall('action-1', 'call-1');
  result.current.approval.setDecision('action-1', 'call-1', {
    tool_call_id: 'call-1',
    decision: 'approve',
  });
};

describe('resume submission through the session transport', () => {
  test('a tool approval and an ask answer go to the transport with what was decided', async () => {
    const transport = makeTransport();
    const { result } = renderHook(
      () => ({ approval: useApprovalContext(), resume: useResumeSubmit() }),
      { wrapper: createWrapper(transport) },
    );
    act(() => decide(result));
    await act(async () => {
      result.current.resume.submitToolApproval('action-1');
      result.current.resume.submitAskAnswer('ask-1', 'answer');
    });

    expect(transport.submitToolApproval).toHaveBeenCalledWith('action-1', [
      { tool_call_id: 'call-1', decision: 'approve' },
    ]);
    expect(transport.submitAskAnswer).toHaveBeenCalledWith('ask-1', 'answer');
  });

  test('a decision that is not ready is not sent', async () => {
    const transport = makeTransport();
    const { result } = renderHook(
      () => ({ approval: useApprovalContext(), resume: useResumeSubmit() }),
      { wrapper: createWrapper(transport) },
    );
    await act(async () => result.current.resume.submitToolApproval('action-1'));

    expect(transport.submitToolApproval).not.toHaveBeenCalled();
  });

  test('without a transport nothing is sent and nothing throws', async () => {
    const { result } = renderHook(
      () => ({ approval: useApprovalContext(), resume: useResumeSubmit() }),
      { wrapper: createWrapper(null) },
    );
    act(() => decide(result));
    await act(async () => {
      result.current.resume.submitToolApproval('action-1');
      result.current.resume.submitAskAnswer('ask-1', 'answer');
    });

    expect(result.current.approval.getStatus('action-1')).toBe('idle');
  });

  test('the transport can be replaced and cleared while mounted', async () => {
    const first = makeTransport();
    const second = makeTransport();
    let transport: ResumeSubmitTransport | null = first;
    const { result, rerender } = renderHook(() => useResumeSubmit(), {
      wrapper: ({ children }) => {
        const Wrapper = createWrapper(transport);
        return <Wrapper>{children}</Wrapper>;
      },
    });
    await act(async () => result.current.submitAskAnswer('a', 'one'));
    transport = second;
    rerender();
    await act(async () => result.current.submitAskAnswer('b', 'two'));
    transport = null;
    rerender();
    await act(async () => result.current.submitAskAnswer('c', 'three'));

    expect(first.submitAskAnswer).toHaveBeenCalledWith('a', 'one');
    expect(second.submitAskAnswer).toHaveBeenCalledWith('b', 'two');
    expect(first.submitAskAnswer).toHaveBeenCalledTimes(1);
    expect(second.submitAskAnswer).toHaveBeenCalledTimes(1);
  });
});
