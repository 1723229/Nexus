import type { ComposerHintState } from '../hint';
import { composeHint } from '../hint';

/** Echoes the key so assertions read against the key, not English copy. */
const localize = ((key: string, options?: Record<string, string | number>) =>
  options ? `${key}:${options[0] ?? options.count}` : key) as Parameters<typeof composeHint>[1];

const baseState: ComposerHintState = {
  hasText: false,
  isSubmitting: false,
  duringRunActive: false,
  /** The common case: the epoch has landed, so the run is reachable. The
   *  pre-epoch window is exercised explicitly below. */
  canControlGeneration: true,
  duringRunAction: 'queue' as const,
  canSteer: true,
  answerModeActive: false,
  uploadingCount: 0,
  enterToSend: true,
  idleActions: { prompts: true, mentions: true, attach: true },
};

const hint = (overrides: Partial<ComposerHintState>, isMac = true, altEnterInterrupt = true) =>
  composeHint({ ...baseState, ...overrides }, localize, isMac, undefined, altEnterInterrupt).text;

const kindOf = (overrides: Partial<ComposerHintState>) =>
  composeHint({ ...baseState, ...overrides }, localize, true).kind;

describe('composeHint', () => {
  it('shows discovery affordances on an untouched composer', () => {
    expect(hint({})).toBe(
      'com_ui_composer_hint_prompts · com_ui_composer_hint_mentions · com_ui_composer_hint_attach',
    );
  });

  /* The hint is also the textarea's description, so an affordance the
     composer would refuse is named to screen-reader users as if it worked. */
  it('names only the idle affordances that act', () => {
    expect(hint({ idleActions: { prompts: false, mentions: true, attach: true } })).toBe(
      'com_ui_composer_hint_mentions · com_ui_composer_hint_attach',
    );
    expect(hint({ idleActions: { prompts: true, mentions: false, attach: false } })).toBe(
      'com_ui_composer_hint_prompts',
    );
    expect(hint({ idleActions: { prompts: false, mentions: false, attach: false } })).toBe('');
  });

  it('switches to send/newline once there is text', () => {
    expect(hint({ hasText: true })).toBe('com_ui_composer_hint_typing');
  });

  /* The stop button sits beside the composer, so a plain running reply names
     no key; the copy is ambient, shown only to users who keep tips on. */
  it('names no stop key while generating with an empty composer', () => {
    expect(hint({ isSubmitting: true })).toBe('com_ui_composer_hint_running');
    expect(kindOf({ isSubmitting: true })).toBe('tip');
  });

  describe('during a run with text', () => {
    it('falls back to the running copy when the modifiers have no text to act on', () => {
      expect(hint({ duringRunActive: true, hasText: false, isSubmitting: true })).toBe(
        'com_ui_composer_hint_running',
      );
    });

    /* `isSubmitting` flips the moment the user sends, but the start POST
       installs the generation epoch a beat later. Through that window every
       chord that reaches the live run refuses, so naming them would point at
       keys that do nothing. Queueing is local and keeps working. */
  });

  describe('with Enter bound to a newline', () => {
    it('names the chord as the send key while typing', () => {
      const result = hint({ hasText: true, enterToSend: false });
      expect(result).toContain('⌘⏎');
      expect(result).toContain('com_ui_composer_hint_send');
      expect(result).toContain('com_ui_composer_hint_newline');
      expect(result).not.toContain('com_ui_composer_hint_typing');
    });

    it('names only the newline key once the send binding is cleared', () => {
      const result = composeHint(
        { ...baseState, hasText: true, enterToSend: false },
        localize,
        true,
        { customized: true, display: '' },
      ).text;
      expect(result).toBe('⏎ com_ui_composer_hint_newline');
    });

  });

  describe('kind', () => {
    it('marks the ambient copy as a tip, so a conversation can drop it', () => {
      expect(kindOf({})).toBe('tip');
      expect(kindOf({ hasText: true })).toBe('tip');
    });

  });

  describe('precedence', () => {
    it('lets a paused question outrank every other state', () => {
      expect(
        hint({
          answerModeActive: true,
          hasText: true,
          isSubmitting: true,
          duringRunActive: true,
          uploadingCount: 3,
        }),
      ).toBe('com_ui_composer_hint_answer');
    });

    it('reports uploads ahead of the during-run modifiers', () => {
      expect(hint({ uploadingCount: 2, duringRunActive: true, hasText: true })).toBe(
        'com_ui_composer_hint_uploading:2',
      );
      /* One file is one file, not "1 file(s)". */
      expect(hint({ uploadingCount: 1, duringRunActive: true, hasText: true })).toBe(
        'com_ui_composer_hint_uploading_one:1',
      );
    });

    it('stops reporting uploads once they settle', () => {
      expect(hint({ uploadingCount: 0, hasText: true })).toBe('com_ui_composer_hint_typing');
    });
  });
});

