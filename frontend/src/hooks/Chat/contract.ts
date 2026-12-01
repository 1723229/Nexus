import type {
  TUser,
  TModelSpec,
  RetentionMode,
  TConversation,
  TEphemeralAgent,
} from 'librechat-data-provider';
import type { NewConversationParams } from '@librechat/chat/react';
import type { SetStateAction, Dispatch } from 'react';
import type { MessagesEditing } from '~/Providers/MessagesViewContext';
import type { Artifact, PtcTrace } from '~/common';

export type {
  ChatContract,
  RegenerateTarget,
  ChatViewContract,
  ChatFilesContract,
  ChatAbortContract,
  ChatMessagesContract,
  NewConversationOptions,
  ChatSubmissionContract,
  ChatConversationContract,
} from '@librechat/chat/react';

/** Public surface of `useAddedResponse`, served through `AddedChatContext`. */
export type AddedChatContract = {
  /** The added pane's conversation, or `null` when multi-convo is off. */
  conversation: TConversation | null;
  /** Replaces or updates the added pane's conversation. */
  setConversation: Dispatch<SetStateAction<TConversation | null>>;
  /** Builds and stores a conversation for the added pane from a template and/or preset. */
  generateConversation: (params?: NewConversationParams) => TConversation;
};

/** The deployment settings the chat hooks act on, resolved by the host from its startup config.
 *  An unset timeout falls back to the chat's own default. */
export type ChatConfig = {
  /** How long the deployment keeps conversations; forced temporary retention hides the paths
   *  that would keep one. */
  retentionMode?: RetentionMode;
  /** Whether replies offer rating feedback; off until the deployment has answered. */
  feedbackEnabled: boolean;
  /** Whether a running chat can be renamed, because the deployment protects a manual title from
   *  the pending generated one. */
  canRenameRunningChat: boolean;
  /** Model specs the deployment offers, for presets and token limits a spec carries. */
  modelSpecs?: TModelSpec[];
  /** Whether the deployment has answered with its config; until then the fields above are
   *  defaults, and a decision that depends on them (a rebuilt turn's retention) waits. A host
   *  that leaves it unset has no config to wait for. */
  loaded?: boolean;
  /** Whether the deployment tracks token balances, refreshed after each turn. */
  balanceEnabled?: boolean;
};

/** The signed-in account, as far as the chat reads it. */
export type ChatAuth = {
  /** Fills user variables such as `{{current_user}}` in a conversation's prompt prefix. */
  user?: TUser;
  /** Bearer token the chat's streams and run aborts authenticate with. */
  token?: string;
  isAuthenticated?: boolean;
};

/**
 * App-global preferences the chat reads but does not own. The host supplies them, so the chat
 * hooks never reach into the app's state store for shell settings. A preference belongs here only
 * once every chat reader of it takes it from here: a reader left on the store would act on a
 * different value than a host that supplies its own.
 */
export type ChatSettings = {
  /** Closes the artifacts panel, called when the active conversation changes. */
  resetVisibleArtifacts: () => void;
  /** Whether composer text and attachments are kept as drafts across navigation. */
  saveDrafts: boolean;
  /** Whether new turns are sent as a temporary chat that the server does not retain. */
  isTemporary: boolean;
  /** Turns temporary chat on or off for the next conversation. */
  setIsTemporary: Dispatch<SetStateAction<boolean>>;
  /** Reads the ephemeral agent (tool toggles) staged for a conversation, `null` when none. */
  getEphemeralAgent: (conversationId: string) => TEphemeralAgent | null;
  /** The conversation open in the added (multi-convo) pane, `null` when there is none. */
  addedConversation: TConversation | null;
  config: ChatConfig;
  auth: ChatAuth;
  /** A hook, stable across renders: the conversation a pane shows, subscribed so the reader
   *  re-renders when the pane moves to another conversation. `null` before the pane has one. */
  usePaneConversation: (index: string | number) => TConversation | null;
  /** A hook, stable across renders: a pane's conversation and its setter, for the chat that
   *  renders into that pane. Mounting it registers the pane with the app's pane list. */
  usePaneConversationState: (index: string | number) => PaneConversationState;
};

/** The conversation a chat pane shows, and the setter that replaces or updates it. */
export type PaneConversationState = {
  conversation: TConversation | null;
  setConversation: Dispatch<SetStateAction<TConversation | null>>;
};

export type {
  MessagePartsHost,
  MessagePartsUser,
  MessagePartsToast,
  MessagePartMessage,
  MessagePartsImageProps,
  MessagePartsMarkdownProps,
  MessagePartsFilePreviewProps,
  MessagePartsUserTextPreferences,
} from '@librechat/chat/react';

/** The artifact panel as one tool artifact card drives it. */
export type MessagePartArtifactPanel = {
  /** The artifact the panel is focused on, if any. */
  currentArtifactId: string | null;
  /** The panel's stored entry for the card's artifact, if registered. */
  registered: Artifact | undefined;
  /** Stores or replaces the card's artifact in the panel. Stable across renders. */
  register: (artifact: Artifact) => void;
  /** Focuses an artifact and reveals the panel. Stable across renders. */
  open: (artifactId: string) => void;
  /** Clears the focus and hides the panel. Stable across renders. */
  close: () => void;
  /**
   * Reads and clears the one-shot "deferred preview just resolved" flag for a file in a message.
   * Stable across renders.
   */
  consumeJustResolved: (messageId: string, fileId: string) => boolean;
};

/** The host members of parts the app still owns, whose types the app still owns too. */
declare module '@librechat/chat/react' {
  interface MessagePartsHost {
    /** Live inner-call trace of one programmatic tool call in one message. */
    usePtcTrace: (messageId: string, toolCallId: string) => PtcTrace;
    /** The artifact panel, scoped to one artifact. */
    useArtifactPanel: (artifactId: string) => MessagePartArtifactPanel;
    /** The messages view an inline editor reads and writes; only rendered inside one. */
    useMessagesEditing: () => MessagesEditing;
    /** The messages view's `ask`, or one that does nothing outside a messages view. */
    useMessagesAsk: () => MessagesEditing['ask'];
  }
}
