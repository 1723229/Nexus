/**
 * The addresses of the session endpoints, built from the same base the data provider uses, so a deployment under a path
 * prefix reaches REST and the socket alike. No credential is ever part of an address: the socket signs in with its first
 * frame.
 */
import { apiBaseUrl } from 'librechat-data-provider';

export function eventsUrl(conversationId: string, query: Record<string, string | number> = {}): string {
  const search = new URLSearchParams(Object.entries(query).map(([key, value]) => [key, String(value)])).toString();
  return `${apiBaseUrl()}/api/conversations/${encodeURIComponent(conversationId)}/events${search ? `?${search}` : ''}`;
}

/** The websocket address of a conversation: wss on https pages, ws otherwise, on the page's own host. */
export function sessionSocketUrl(
  conversationId: string,
  location: Pick<Location, 'protocol' | 'host'> = window.location,
): string {
  const scheme = location.protocol === 'https:' ? 'wss:' : 'ws:';
  return `${scheme}//${location.host}${apiBaseUrl()}/api/conversations/${encodeURIComponent(conversationId)}/session`;
}
