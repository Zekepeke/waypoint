import {
  getConversation,
  listConversations,
  type AssistantConversation,
  type AssistantMessage,
} from "@/lib/assistant";

/** The trip assistant's conversations, kept in memory for the session so the chat opens with its past
 * conversations already listed and a past conversation opens at once. The trip page prefetches the list, the
 * switcher prefetches a conversation as the pointer reaches it, and the panel still refreshes both in the
 * background, so anything changed on another device shows up a moment later. */

export type ConversationDetail = { conversation: AssistantConversation; messages: AssistantMessage[] };

const lists = new Map<string, AssistantConversation[]>();
const listRequests = new Map<string, Promise<AssistantConversation[]>>();
// Bumped by every local change to a trip's list, so a request started before it can't overwrite it.
const listVersions = new Map<string, number>();
const details = new Map<string, ConversationDetail>();
const detailRequests = new Map<string, Promise<ConversationDetail>>();

const detailKey = (tripId: string, conversationId: string) => `${tripId}/${conversationId}`;

export function cachedConversations(tripId: string): AssistantConversation[] | undefined {
  return lists.get(tripId);
}

/** The member's conversations on this trip. Joins a request already under way unless `fresh`. */
export function loadConversations(tripId: string, { fresh = false } = {}): Promise<AssistantConversation[]> {
  const pending = listRequests.get(tripId);
  if (pending && !fresh) return pending;
  const version = listVersions.get(tripId) ?? 0;
  const request = listConversations(tripId)
    .then((list) => {
      if ((listVersions.get(tripId) ?? 0) === version) lists.set(tripId, list);
      return lists.get(tripId) ?? list;
    })
    .finally(() => {
      if (listRequests.get(tripId) === request) listRequests.delete(tripId);
    });
  listRequests.set(tripId, request);
  return request;
}

export function prefetchConversations(tripId: string): void {
  if (!lists.has(tripId)) loadConversations(tripId).catch(() => undefined); // the panel reports errors itself
}

/** After a local rename, delete or new conversation. */
export function storeConversations(tripId: string, list: AssistantConversation[]): void {
  listVersions.set(tripId, (listVersions.get(tripId) ?? 0) + 1);
  lists.set(tripId, list);
}

export function cachedConversation(tripId: string, conversationId: string): ConversationDetail | undefined {
  return details.get(detailKey(tripId, conversationId));
}

export function loadConversation(tripId: string, conversationId: string): Promise<ConversationDetail> {
  const key = detailKey(tripId, conversationId);
  const pending = detailRequests.get(key);
  if (pending) return pending;
  const request = getConversation(tripId, conversationId)
    .then((detail) => {
      if (detailRequests.get(key) === request) details.set(key, detail); // not if forgotten meanwhile
      return detail;
    })
    .finally(() => {
      if (detailRequests.get(key) === request) detailRequests.delete(key);
    });
  detailRequests.set(key, request);
  return request;
}

export function prefetchConversation(tripId: string, conversationId: string): void {
  if (!details.has(detailKey(tripId, conversationId))) {
    loadConversation(tripId, conversationId).catch(() => undefined);
  }
}

/** After a turn is added to it, or it's deleted. */
export function forgetConversation(tripId: string, conversationId: string): void {
  details.delete(detailKey(tripId, conversationId));
  detailRequests.delete(detailKey(tripId, conversationId));
}

export function clearAssistantCache(): void {
  lists.clear();
  listRequests.clear();
  listVersions.clear();
  details.clear();
  detailRequests.clear();
}
