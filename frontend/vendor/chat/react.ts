/** React bindings for the core `Chat`: providers and `useChat`. Populated as the hooks move in. */
export * from './react/chat';
export { useAttachmentHandler } from './react/live/attachments';
export type { AttachmentHandler } from './react/live/attachments';
export {
  activeRunFamily,
  useLiveAttachments,
  messageAttachmentsMapAtom,
  conversationAttachmentsFamily,
} from './react/live/atoms';
export { sandboxStartingByToolCallId } from './react/live/sandbox';
export { ptcTraceKey, ptcTraceByToolCallId, EMPTY_PTC_TRACE, PTC_TRACE_MAX_ENTRIES } from './react/live/ptc';
export { phaseReceipts } from './react/live/receipts';
export * from './react/subagents';
export * from './react/usage';
export * from './react/thread';
export * from './react/latest';
export * from './react/approval';
export { MessageContext, MessagePartIndex, useMessageContext } from './react/message';
export {
  useMessagePartsHost,
  MessagePartsHostProvider,
  setDefaultMessagePartsHost,
} from './react/host';
export type {
  MessagePartsHost,
  MessagePartsUser,
  MessagePartsToast,
  MessagePartsShare,
  ContentPartsSlotProps,
  MessagePartMessage,
  MessagePartsMarkdownProps,
  MessagePartsImageProps,
  MessagePartsFilePreviewProps,
  MessagePartsUserTextPreferences,
  ToolCallChrome,
  ToolCallLocalize,
  ToolCallProgressProps,
  ToolCallInfoProps,
  ToolCallIconProps,
} from './react/host';
export { emptyToolCallChrome } from './react/host';
export {
  getReasoningStateKey,
  pendingQuotesByConvoId,
  pendingManualSkillsByConvoId,
  clearPendingComposerContext,
  pendingReasoningOverrideFamily,
  clearPendingReasoningOverrides,
} from './react/composer';
export {
  submissionByIndex,
  clearSubmissions,
  useSubmission,
  useClearSubmissions,
  isSubmittingFamily,
  anySubmittingAtom,
  resetSubmitting,
  useIsSubmitting,
} from './react/submission';
export type { PaneIndex, SubmissionAtom } from './react/submission';
export {
  submissionStartFamily,
  showStopButtonByIndex,
  abortScrollFamily,
  launchedConversationFamily,
} from './react/generation';
export { presetFamily, filesFamily, optionSettingsFamily } from './react/pane';
export type { PaneOptionSettings } from './react/pane';
export { useSnapshot } from './react/snapshot';
export type { Subscribe, SnapshotOptions } from './react/snapshot';
export { composerLiftFamily } from './react/lift';
export { showSkillsPopoverFamily } from './react/skills';
export { useComposerOverlay, composerOverlayCountFamily } from './react/overlay';
export { default as useTimeTick } from './react/tick';
export { default as useGenerationsByLatest } from './react/messages/generations';
export type { Generations, TUseGenerations } from './react/messages/generations';
export { default as useConversationSeen } from './react/messages/useConversationSeen';
export {
  reconcileMessageContentLayout,
  getRenderedContentMaxScrollTop,
  scheduleMessageContentLayoutReconcile,
} from './react/messages/messageLayout';
export {
  useMessagesHost,
  MessagesHostProvider,
  setDefaultMessagesHost,
  MessageIconSlot,
} from './react/messages/host';
export type {
  ForkEvents,
  MessageCopy,
  MessagesHost,
  MarkdownVariant,
  MessageCopyInput,
  MessageFeedbackWrite,
  MessageFeedbackEvents,
  ForkPreferences,
  ForkConversation,
  ActivitySlotProps,
  ReportNearBottom,
  SeenReply,
  ReplyProofSource,
  ConversationSeenSource,
  MessageIconData,
  MessageIconProps,
  MessageAudioProps,
  MessageAudioButtonProps,
  MessageSlotProps,
  WakeupSlotProps,
  MessageBodySlotProps,
} from './react/messages/host';
export { default as useStreamedAttachments } from './react/messages/useStreamedAttachments';
export { default as useMessageProcess } from './react/messages/useMessageProcess';
export type { MessageProcess } from './react/messages/useMessageProcess';
export { default as useContentMetadata } from './react/messages/useContentMetadata';
export type { ContentMetadataResult } from './react/messages/useContentMetadata';
export { default as useMemoizedChatContext } from './react/messages/useMemoizedChatContext';
export type { MemoizedChatContext } from './react/messages/useMemoizedChatContext';
export type {
  TMessageChatContext,
  TMessageProps,
  ThreadMessageProps,
} from './react/messages/types';
export {
  areMessageFilesEqual,
  areMessageFieldsEqual,
  isSameTailRelation,
  areMessageRowPropsEqual,
} from './react/messages/equal';
export { AuthorContext, useAuthorContext } from './react/messages/author';
export type { TMessageAuthor } from './react/messages/author';
export { ErrorSourceProvider, useErrorSource } from './react/messages/error';
export type { ErrorSource } from './react/messages/error';
export { MessageSurfaceContext } from './react/messages/surface';
export {
  MessagesViewContext,
  MessagesViewProvider,
  useMessagesSubmission,
  useMessagesOperations,
  useMessagesViewContext,
  useMessagesIsSubmitting,
  useMessagesConversation,
  MessagesOperationsContext,
  MessagesSubmittingContext,
  useIsMessagesViewReadOnly,
  useOptionalMessagesOperations,
  useOptionalMessagesConversation,
} from './react/messages/view';
export { PartsPreviewContext, useIsPartsPreview } from './react/parts/preview';
export type {
  MessagesEditing,
  MessagesOperations,
  MessagesSubmission,
  MessagesConversation,
  MessagesViewContextValue,
} from './react/messages/view';
export type { MessageSurface } from './react/messages/surface';
export {
  GeneratedToolLabelContext,
  SoleToolContext,
  LoneGroupContext,
  useToolExpansion,
  useToolAutoExpand,
  useToolDisclosure,
  reasoningDisclosure,
  ToolDisclosureContext,
  useToolContentPending,
  useToolContentRequest,
  useReasoningDisclosure,
  ToolContentQueryContext,
  ToolDisclosureKeyContext,
  ToolContentPendingContext,
  ToolContentRequestContext,
  toolPanelSpacingClassName,
  ReasoningDisclosureContext,
} from './react/parts/disclosure';
export type {
  ToolDisclosures,
  ToolContentQuery,
  ReasoningDisclosures,
} from './react/parts/disclosure';
export { boundIntentLabel, getToolCallIntent, useToolCallIntent } from './react/parts/intent';
export { default as useFollowScroll } from './react/parts/useFollowScroll';
export { default as useRowHandoff } from './react/parts/handoff';
export {
  askAnswerTextAtom,
  useAskAnswerHost,
  useLiveAskPauses,
  askSubmitStatusAtom,
  askAnswerCheckedAtom,
  AskAnswerHostProvider,
  askAnswerSelectionAtom,
  expandedAskActionsAtom,
  releasedComposerTextAtom,
} from './react/parts/ask';
export type {
  LiveAskPauses,
  AskAnswerStatus,
  AskAnswerSubmit,
  ReleasedComposerStash,
} from './react/parts/ask';
export { default as useComposerItems } from './react/items';
export type { ComposerItem, ComposerItemKind } from './react/items';
export { useFilesHost, FilesHostProvider } from './react/files';
export type {
  FilesHost,
  FileDeleteScope,
  FileMapSetter,
  KnownFilesQuery,
  AttachmentPreview,
  AttachmentArtifact,
  AttachmentDownloadTarget,
} from './react/files';
export { default as useReducedMotion } from './react/motion';
export { default as useElementSize, useElementSizeSelect } from './react/size';
export { default as useAudioLevels, frameLevel } from './react/levels';
export { default as useInitPopoverInput } from './react/popover';
export { useComposerHost, ComposerHostProvider } from './react/input';
export type {
  ComposerHost,
  CommandListRow,
  CommandListProps,
  ComposerShortcutAction,
} from './react/input';
export { emptyPaletteSources } from './react/palette';
export type {
  PaletteSection,
  PaletteModeView,
  PaletteEntryView,
  PaletteAttachView,
  PaletteListProps,
  PaletteListHandle,
  PaletteSources,
  PaletteSourcesInput,
  PaletteStatusView,
  PaletteCatalogSection,
} from './react/palette';
export {
  RowMountProvider,
  useProgressiveRowMount,
  completeProgressiveRowMounts,
} from './react/messages/useProgressiveRowMount';
export type { RowMountWindow } from './react/messages/useProgressiveRowMount';
export { reachRow, revealOffscreenRows } from './react/messages/offscreen';
export {
  default as useScrollbarGutter,
  useScrollbarGutterSeed,
  SCROLLBAR_GUTTER_PROPERTY,
} from './react/messages/useScrollbarGutter';

/** Part disclosure and layout helpers moved from the app. */
export { default as useProgress } from './react/parts/useProgress';
export { default as useThrottledValue } from './react/parts/useThrottledValue';
export { default as useLazyCollapseBody } from './react/parts/useLazyCollapseBody';
