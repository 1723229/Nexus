import React from "react";
import { fireEvent, render, screen } from "@testing-library/react";
import { ChatContext } from "~/Providers/ChatContext";
import AskUserQuestions from "../AskUserQuestions";
import ApprovalProvider, { ResumeSubmitContext } from "../ApprovalContext";
import AskUserQuestion from "../AskUserQuestion";

const transport = {
  submitToolApproval: jest.fn(async () => {}),
  submitAskAnswer: jest.fn(async () => {}),
};

jest.mock("~/data-provider", () => ({
  useCachedMessages: () => ({ data: null }),
}));

const conversation = {
  conversation: { conversationId: "conversation-1", endpoint: "agents" },
  getMessages: () => [],
  setMessages: jest.fn(),
};

function renderQuestion() {
  return render(
    <ChatContext.Provider value={conversation as never}>
      <ResumeSubmitContext.Provider value={transport}>
        <ApprovalProvider>
          <AskUserQuestion
            actionId="ask-1"
            question={{
              question: "Which environment?",
              options: [{ label: "Staging", value: "staging" }],
            }}
          />
        </ApprovalProvider>
      </ResumeSubmitContext.Provider>
    </ChatContext.Provider>,
  );
}

describe("ask card adapters", () => {
  beforeEach(() => {
    transport.submitAskAnswer.mockClear();
  });

  test("restores a typed answer through the approval host after the card remounts", () => {
    const view = renderQuestion();
    fireEvent.change(
      screen.getByRole("textbox", { name: "Type your answer…" }),
      {
        target: { value: "Use staging first" },
      },
    );

    view.rerender(
      <ChatContext.Provider value={conversation as never}>
        <ResumeSubmitContext.Provider value={transport}>
          <ApprovalProvider>
            <AskUserQuestion
              key="again"
              actionId="ask-1"
              question={{ question: "Which environment?" }}
            />
          </ApprovalProvider>
        </ResumeSubmitContext.Provider>
      </ChatContext.Provider>,
    );

    expect(
      screen.getByRole("textbox", { name: "Type your answer…" }),
    ).toHaveValue("Use staging first");
  });

  test("submits a chosen option through the session transport", () => {
    renderQuestion();
    fireEvent.click(screen.getByRole("button", { name: /Staging/ }));

    expect(transport.submitAskAnswer).toHaveBeenCalledWith("ask-1", "staging");
  });

  test("submits a batch through the session transport", () => {
    render(
      <ChatContext.Provider value={conversation as never}>
        <ResumeSubmitContext.Provider value={transport}>
          <ApprovalProvider>
            <AskUserQuestions
              actionId="ask-batch"
              questions={[
                {
                  id: "confirm",
                  question: "Continue?",
                  options: [{ label: "Yes", value: "yes" }],
                },
              ]}
            />
          </ApprovalProvider>
        </ResumeSubmitContext.Provider>
      </ChatContext.Provider>,
    );

    fireEvent.click(screen.getByRole("button", { name: /Yes/ }));
    fireEvent.click(screen.getByRole("button", { name: "Submit" }));

    expect(transport.submitAskAnswer).toHaveBeenCalledWith("ask-batch", {
      confirm: "yes",
    });
  });
});
