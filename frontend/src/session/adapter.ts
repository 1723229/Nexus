/**
 * From the entries of the session store to what the chat UI reads: for each turn, the id of its reply message and that
 * message's content parts, dense and in the order the items happened.
 *
 * The same function builds the live view and the one after a reload, because both come from the same entries: the stored
 * events of the journal, and in front of the live end the open streaming slots. A reply's content is not stored with the
 * message (the message row keeps its text only), so a reloaded conversation shows its reasoning and tool calls from here.
 *
 * Content parts (LibreChat's shapes, which the components already render):
 *   assistant_text       -> {type: 'text', text}
 *   assistant_reasoning  -> {type: 'think', think}
 *   tool_call            -> {type: 'tool_call', tool_call: {id, name, args, output, progress}}; progress 1 is finished
 *   permission_*         -> the approval of the tool call that asked, on its tool_call part
 * Each part carries streamedIndex, its position, so a slot replaced by its stored event keeps the key React renders it by.
 *
 * Slots carry no turn id on the wire, so they belong to the newest turn, the one that is running.
 */
import { ContentTypes } from 'librechat-data-provider';
import type { Agents, TMessageContentParts } from 'librechat-data-provider';
import type { SessionEventRecord } from './frames';
import type { UIEntry } from './slots';

export interface ApprovalOption {
  optionId: string;
  name: string;
  kind: string;
}

/** A permission request of an agent, seen from the tool call that asked. */
export interface Approval {
  /** What a permission_response names. */
  actionId: string;
  options: ApprovalOption[];
  /** Undefined while it waits for a person; set by permission_resolved. */
  resolution?: { optionId: string | null; outcome: string; reason: string };
}

export type ChatPart = TMessageContentParts & { streamedIndex?: number };

/** What the approval controls of a tool card read (Agents.ToolCall.approval): no decision yet means it waits for a person. */
export interface UiApproval {
  actionId: string;
  allowed_decisions: Array<'approve' | 'reject'>;
  /** An approval may be given for the rest of the conversation: the agent offered an allow_always option. */
  allow_always?: boolean;
  decision?: 'approve' | 'reject';
  reason?: string;
}

const ALLOWING = new Set(['allow_once', 'allow_always']);
const REJECTING = new Set(['reject_once', 'reject_always']);

export function uiApproval(approval: Approval): UiApproval {
  const kinds = approval.options.map((option) => option.kind);
  const allowed: UiApproval['allowed_decisions'] = [];
  if (kinds.some((kind) => ALLOWING.has(kind))) {
    allowed.push('approve');
  }
  if (kinds.some((kind) => REJECTING.has(kind))) {
    allowed.push('reject');
  }
  const shown: UiApproval = { actionId: approval.actionId, allowed_decisions: allowed };
  if (kinds.includes('allow_always')) {
    shown.allow_always = true;
  }
  if (approval.resolution) {
    const chosen = approval.options.find((option) => option.optionId === approval.resolution?.optionId);
    shown.decision = chosen && ALLOWING.has(chosen.kind) ? 'approve' : 'reject';
    if (approval.resolution.outcome === 'cancelled') {
      shown.reason = approval.resolution.reason;
    }
  }
  return shown;
}

export interface TurnView {
  turnId: number | null;
  /** The id of the reply message: the stored one once the turn ended, else the one the answer will take. */
  replyId: string | null;
  inputMessageId: string | null;
  finished: boolean;
  /** When the turn ended, from its closing event; what makes its reply a stored message and not a placeholder. */
  finishedAt: string | null;
  status: string | null;
  errorMessage: string | null;
  parts: ChatPart[];
  /** Approvals by tool call id, for a component that wants to ask which one waits. */
  approvals: Record<string, Approval>;
}

type Payload = Record<string, unknown>;

const text = (value: unknown): string => (typeof value === 'string' ? value : '');

/** The words of an ACP tool call's content blocks, joined; empty when it has none. */
function outputOf(payload: Payload): string {
  const blocks = Array.isArray(payload.content) ? payload.content : [];
  const words = blocks
    .map((block) => {
      const inner = (block as { content?: { type?: string; text?: unknown } } | null)?.content;
      return inner?.type === 'text' ? text(inner.text) : '';
    })
    .filter(Boolean);
  if (words.length) {
    return words.join('\n');
  }
  const raw = payload.raw_output;
  if (raw == null) {
    return '';
  }
  return typeof raw === 'string' ? raw : JSON.stringify(raw);
}

const TERMINAL = new Set(['completed', 'failed']);

function toolPart(payload: Payload): ChatPart {
  const id = text(payload.tool_call_id);
  const finished = TERMINAL.has(text(payload.status));
  const output = outputOf(payload);
  return {
    type: ContentTypes.TOOL_CALL,
    tool_call: {
      id,
      name: text(payload.title) || text(payload.kind) || 'tool',
      args: (payload.raw_input as Record<string, unknown> | string | undefined) ?? {},
      ...(output ? { output } : {}),
      progress: finished ? 1 : 0.1,
    },
  } as ChatPart;
}

const isToolPart = (part: ChatPart, toolCallId: string): boolean =>
  part.type === ContentTypes.TOOL_CALL && (part.tool_call as { id?: string }).id === toolCallId;

function options(payload: Payload): ApprovalOption[] {
  const raw = Array.isArray(payload.options) ? payload.options : [];
  return raw.map((option) => {
    const item = option as { option_id?: unknown; name?: unknown; kind?: unknown };
    return { optionId: text(item.option_id), name: text(item.name), kind: text(item.kind) };
  });
}

class Builder {
  turns: TurnView[] = [];
  private byTurn = new Map<number, TurnView>();
  private byRequest = new Map<string, string>();

  turn(turnId: number | null): TurnView {
    const key = turnId ?? -1;
    let view = this.byTurn.get(key);
    if (view === undefined) {
      view = {
        turnId,
        replyId: null,
        inputMessageId: null,
        finished: false,
        finishedAt: null,
        status: null,
        errorMessage: null,
        parts: [],
        approvals: {},
      };
      this.byTurn.set(key, view);
      this.turns.push(view);
    }
    return view;
  }

  /** The newest turn: where the open slots belong. */
  get current(): TurnView {
    return this.turns.length ? this.turns[this.turns.length - 1] : this.turn(null);
  }

  /** Put a part at its position, or in place of the part that item already has. */
  place(view: TurnView, key: string, part: ChatPart, keys: Map<string, number>): void {
    const at = keys.get(key);
    if (at === undefined) {
      keys.set(key, view.parts.length);
      view.parts.push({ ...part, streamedIndex: view.parts.length } as ChatPart);
    } else {
      view.parts[at] = { ...part, streamedIndex: at } as ChatPart;
    }
  }

  attach(view: TurnView, toolCallId: string, approval: Approval, keys: Map<string, number>): void {
    view.approvals[toolCallId] = approval;
    const at = keys.get('item:' + toolCallId);
    if (at !== undefined) {
      const part = view.parts[at] as { tool_call: Record<string, unknown> };
      view.parts[at] = { ...part, tool_call: { ...part.tool_call, approval: uiApproval(approval) } } as unknown as ChatPart;
    }
  }

  remember(requestId: string, toolCallId: string): void {
    this.byRequest.set(requestId, toolCallId);
  }

  toolCallOf(requestId: string): string | undefined {
    return this.byRequest.get(requestId);
  }
}

function applyEvent(builder: Builder, keys: Map<TurnView, Map<string, number>>, event: SessionEventRecord): void {
  const view = builder.turn(event.turn_id);
  const slotKeys = keys.get(view) ?? new Map<string, number>();
  keys.set(view, slotKeys);
  const payload = (event.payload ?? {}) as Payload;
  switch (event.event_type) {
    case 'turn_started': {
      const input = text(payload.input_message_id) || null;
      view.inputMessageId = input;
      view.replyId = view.replyId ?? (input ? input + '_' : null);
      break;
    }
    case 'turn_finished':
      view.finished = true;
      view.finishedAt = event.created_at;
      view.status = text(payload.status) || null;
      view.errorMessage = text(payload.error_message) || null;
      view.replyId = text(payload.message_id) || view.replyId;
      break;
    case 'assistant_text':
      builder.place(view, 'item:' + event.item_id, { type: ContentTypes.TEXT, text: text(payload.text) } as ChatPart, slotKeys);
      break;
    case 'assistant_reasoning':
      builder.place(view, 'item:' + event.item_id, { type: ContentTypes.THINK, think: text(payload.text) } as ChatPart, slotKeys);
      break;
    case 'tool_call': {
      const id = text(payload.tool_call_id);
      const part = toolPart(payload);
      const approval = view.approvals[id];
      if (approval) {
        (part as unknown as { tool_call: Record<string, unknown> }).tool_call.approval = uiApproval(approval);
      }
      builder.place(view, 'item:' + id, part, slotKeys);
      break;
    }
    case 'permission_requested': {
      const id = text(payload.tool_call_id);
      const requestId = text(payload.request_id);
      builder.remember(requestId, id);
      builder.attach(view, id, { actionId: requestId, options: options(payload) }, slotKeys);
      break;
    }
    case 'permission_resolved': {
      const requestId = text(payload.request_id);
      const id = builder.toolCallOf(requestId);
      const current = id ? view.approvals[id] : undefined;
      if (id && current) {
        const resolution = {
          optionId: typeof payload.option_id === 'string' ? payload.option_id : null,
          outcome: text(payload.outcome),
          reason: text(payload.reason),
        };
        builder.attach(view, id, { ...current, resolution }, slotKeys);
      }
      break;
    }
    case 'session_error':
      builder.place(
        view,
        'seq:' + event.seq,
        { type: ContentTypes.ERROR, error: text(payload.message) || text(payload.code) } as ChatPart,
        slotKeys,
      );
      break;
    default:
      break;
  }
}

/** The turns of the entries, oldest first, each with the content parts of its reply. */
export function buildTurns(entries: UIEntry[]): TurnView[] {
  const builder = new Builder();
  const keys = new Map<TurnView, Map<string, number>>();
  for (const entry of entries) {
    if (entry.type === 'event') {
      applyEvent(builder, keys, entry.event);
      continue;
    }
    const view = builder.current;
    const slotKeys = keys.get(view) ?? new Map<string, number>();
    keys.set(view, slotKeys);
    const part =
      entry.kind === 'reasoning'
        ? ({ type: ContentTypes.THINK, think: entry.text } as ChatPart)
        : ({ type: ContentTypes.TEXT, text: entry.text } as ChatPart);
    builder.place(view, entry.key, part, slotKeys);
  }
  return builder.turns;
}

/** The content of each reply by its message id, for the turns that have a reply id and something to show. */
export function contentByReply(turns: TurnView[]): Map<string, ChatPart[]> {
  const byReply = new Map<string, ChatPart[]>();
  for (const turn of turns) {
    if (turn.replyId && turn.parts.length) {
      byReply.set(turn.replyId, turn.parts);
    }
  }
  return byReply;
}

/** Whether a turn is still running, that is, started and not finished: the composer shows its stop button by it. */
export function isRunning(turns: TurnView[]): boolean {
  return turns.length > 0 && !turns[turns.length - 1].finished;
}

/** The approval a running turn waits on, as the approval UI's PendingAction: the oldest request nobody has answered yet. */
export function pendingActionOf(turns: TurnView[], conversationId: string): Agents.PendingAction | null {
  const turn = turns.length ? turns[turns.length - 1] : undefined;
  if (!turn || turn.finished) {
    return null;
  }
  const waiting = Object.entries(turn.approvals).find(([, approval]) => approval.resolution === undefined);
  if (!waiting) {
    return null;
  }
  const [toolCallId, approval] = waiting;
  const part = turn.parts.find((candidate) => isToolPart(candidate, toolCallId)) as
    | { tool_call: { name?: string; args?: unknown } }
    | undefined;
  const shown = uiApproval(approval);
  return {
    actionId: approval.actionId,
    streamId: String(turn.turnId ?? ''),
    conversationId,
    responseMessageId: turn.replyId ?? undefined,
    createdAt: 0,
    payload: {
      type: 'tool_approval',
      action_requests: [
        {
          name: part?.tool_call.name ?? 'tool',
          arguments: (part?.tool_call.args as string | Record<string, unknown> | undefined) ?? {},
          tool_call_id: toolCallId,
        },
      ],
      review_configs: [
        {
          action_name: part?.tool_call.name ?? 'tool',
          tool_call_id: toolCallId,
          allowed_decisions: shown.allowed_decisions,
          ...(shown.allow_always ? { allow_always: true } : {}),
        },
      ],
    },
  } as Agents.PendingAction;
}
