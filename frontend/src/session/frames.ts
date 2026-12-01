/**
 * Frames of the session websocket, /api/conversations/{id}/session (backend: modules/session/protocol.py), and the
 * commands a client may send over it. The frame set follows OpenHands (MIT), src/types/agent-server/session-frames.ts.
 *
 * Server frames are plain JSON objects. A client ignores a frame type it does not know, so the protocol may grow.
 * `sync` comes first and says where the history ends; `durable` frames are stored events that carry their seq; the
 * others are transient and never stored.
 */
export type ItemKind = 'text' | 'reasoning';

/** One stored event of a conversation, as REST /events and the durable frame both give it. */
export interface SessionEventRecord {
  seq: number;
  event_id: string;
  event_type: string;
  turn_id: number | null;
  attempt_number: number | null;
  item_id: string | null;
  item_kind: string | null;
  schema_version: number;
  /** Null when the stored payload was damaged, or was too large to send. */
  payload: Record<string, unknown> | null;
  created_at: string | null;
}

/** Sent once, first. replay_from is the seq the replay that follows starts after; null means live frames only. */
export interface SyncFrame {
  type: 'sync';
  last_seq: number;
  replay_from: number | null;
}

/** A stored event. truncated says its payload was left out because it was too large for one frame. */
export interface DurableFrame {
  type: 'durable';
  event: SessionEventRecord;
  truncated?: boolean;
}

/** A text or reasoning item has opened. item_id is the id its durable event will carry. */
export interface ItemStartedFrame {
  type: 'item_started';
  item_id: string;
  kind: ItemKind;
  attempt: number;
}

/** One masked piece of an open item. order counts from 0 within the item and attempt. */
export interface DeltaFrame {
  type: 'delta';
  item_id: string;
  kind: ItemKind;
  attempt: number;
  order: number;
  content: string;
}

/** An opened item ended without a durable event, so nothing is coming to replace its provisional text. */
export interface ItemAbortedFrame {
  type: 'item_aborted';
  item_id: string;
  attempt: number;
  reason: string;
}

/** The answer to a command; what else it carries depends on the command. */
export interface AckFrame {
  type: 'ack';
  client_request_id: string | null;
  turn_id?: number | null;
  message_id?: string;
  status?: string;
}

/** A problem with a command or the socket. A command's error repeats its client_request_id. */
export interface ErrorFrame {
  type: 'error';
  code: string;
  message: string;
  client_request_id: string | null;
}

export type SessionFrame =
  | SyncFrame
  | DurableFrame
  | ItemStartedFrame
  | DeltaFrame
  | ItemAbortedFrame
  | AckFrame
  | ErrorFrame;

const FRAME_TYPES = new Set<string>(['sync', 'durable', 'item_started', 'delta', 'item_aborted', 'ack', 'error']);

/** Narrow a decoded socket message to a known frame, or null for anything this client does not recognise. */
export function asSessionFrame(value: unknown): SessionFrame | null {
  if (typeof value !== 'object' || value === null) {
    return null;
  }
  const { type } = value as { type?: unknown };
  return typeof type === 'string' && FRAME_TYPES.has(type) ? (value as SessionFrame) : null;
}

interface CommandBase {
  /** The ack or error that answers the command repeats this; the server also keeps a repeated one from running twice. */
  client_request_id: string;
}

export interface PromptCommand extends CommandBase {
  type: 'prompt';
  text: string;
  parent_message_id?: string | null;
  model?: string | null;
  reasoning_effort?: string | null;
}

export interface StopCommand extends CommandBase {
  type: 'stop';
}

export interface RetryCommand extends CommandBase {
  type: 'retry';
  turn_id: number;
}

export interface SetModelCommand extends CommandBase {
  type: 'set_model';
  value: string;
}

/** The empty string is the agent's own default. */
export interface SetReasoningEffortCommand extends CommandBase {
  type: 'set_reasoning_effort';
  value: string;
}

export interface PermissionResponseCommand extends CommandBase {
  type: 'permission_response';
  request_id: string;
  option_id: string;
}

export type SessionCommand =
  | PromptCommand
  | StopCommand
  | RetryCommand
  | SetModelCommand
  | SetReasoningEffortCommand
  | PermissionResponseCommand;

/** Close codes the server uses; the first two are final, so a client must not reconnect after them. */
export const CLOSE_UNAUTHORIZED = 4401;
export const CLOSE_NOT_FOUND = 4004;
export const CLOSE_FORBIDDEN_ORIGIN = 4403;
export const CLOSE_OVERLOADED = 1013;
