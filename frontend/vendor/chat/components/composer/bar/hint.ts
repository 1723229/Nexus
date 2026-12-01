import { useMemo } from 'react';
import { useLocalize } from '@librechat/client';
import { isMacPlatform, bindingDisplayString } from '../../../core/shortcuts';
import { useComposerHost } from '../../../react/input';

type LocalizeFunction = ReturnType<typeof useLocalize>;

/** The effective `submitMessage` binding, reduced to what the hints need.
 *  `customized` false means the stock modifier chord applies; a customized
 *  binding replaces it, and a cleared one leaves no chord at all. */
export interface SendBinding {
  customized: boolean;
  display: string;
}

const DEFAULT_SEND_BINDING: SendBinding = { customized: false, display: '' };

export interface ComposerHintState {
  hasText: boolean;
  isSubmitting: boolean;
  /** The composer is the answer box for a paused `ask_user_question`. */
  answerModeActive: boolean;
  uploadingCount: number;
  /** Plain Enter submits. When off, Enter inserts a newline and the modifier
   *  chord is what submits, which inverts every shortcut named below. */
  enterToSend: boolean;
  /** Which idle affordances act right now: `/` opens prompts, `@` opens the
   *  model mention, `+` attaches. The host resolves them from the same settings,
   *  permissions and attach target the composer obeys. */
  idleActions: { prompts: boolean; mentions: boolean; attach: boolean };
}

/**
 * `tip` is ambient discovery copy, true of the composer at all times. `state`
 * reports something happening right now. Only the first is worth permanent
 * space, so the two are distinguished here rather than at the call site.
 */
export type ComposerHintKind = 'tip' | 'state';

export interface ComposerHint {
  text: string;
  kind: ComposerHintKind;
}

const SEPARATOR = ' · ';

/**
 * Resolves the one line shown under the composer. Ordered most-specific first:
 * a paused question owns the composer outright, and an in-flight upload is the
 * most urgent transient state.
 *
 * Exported separately from the hook so the state matrix is testable without
 * rendering.
 */
export function composeHint(
  state: ComposerHintState,
  localize: LocalizeFunction,
  isMac: boolean,
  /** The live `submitMessage` binding, so the send chord named below follows
   *  the customization instead of asserting the stock one. */
  sendBinding: SendBinding = DEFAULT_SEND_BINDING,
): ComposerHint {
  if (state.answerModeActive) {
    return { text: localize('com_ui_composer_hint_answer'), kind: 'state' };
  }

  if (state.uploadingCount > 0) {
    return {
      text: localize(
        state.uploadingCount === 1
          ? 'com_ui_composer_hint_uploading_one'
          : 'com_ui_composer_hint_uploading',
        { count: state.uploadingCount },
      ),
      kind: 'state',
    };
  }

  if (state.isSubmitting) {
    /* The stop button is right there, so a plain running reply advertises
       nothing under the composer; the line stays as ambient copy for screen
       readers and for users who keep tips on. */
    return { text: localize('com_ui_composer_hint_running'), kind: 'tip' };
  }

  if (state.hasText) {
    if (!state.enterToSend) {
      const mod = isMac ? '⌘⏎' : 'Ctrl+⏎';
      const sendChord = sendBinding.customized ? sendBinding.display : mod;
      /* A cleared binding leaves no key that sends: name only what Enter does
         rather than a send key that does nothing. */
      const newline = `⏎ ${localize('com_ui_composer_hint_newline')}`;
      return {
        text: sendChord
          ? [`${sendChord} ${localize('com_ui_composer_hint_send')}`, newline].join(SEPARATOR)
          : newline,
        kind: 'tip',
      };
    }
    return { text: localize('com_ui_composer_hint_typing'), kind: 'tip' };
  }

  const { prompts, mentions, attach } = state.idleActions;
  const idle = [
    prompts && localize('com_ui_composer_hint_prompts'),
    mentions && localize('com_ui_composer_hint_mentions'),
    attach && localize('com_ui_composer_hint_attach'),
  ].filter((part): part is string => typeof part === 'string');
  return { text: idle.join(SEPARATOR), kind: 'tip' };
}

export default function useComposerHint(state: ComposerHintState): ComposerHint {
  const localize = useLocalize();
  const { useComposerBindings } = useComposerHost();
  const { submitOverride } = useComposerBindings();
  const sendBinding = useMemo<SendBinding>(
    () => ({
      customized: submitOverride !== undefined,
      display: submitOverride ? bindingDisplayString(submitOverride, isMacPlatform) : '',
    }),
    [submitOverride],
  );
  return composeHint(state, localize, isMacPlatform, sendBinding);
}
