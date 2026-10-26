import { auth } from "@/lib/firebase";
import {
  getConversation,
  listConversations,
  type AssistantConversation,
  type AssistantMessage,
} from "@/lib/assistant";

/** The trip assistant's conversations, kept so the chat opens with its past conversations already listed and a
 * past conversation opens at once. The list is also kept in localStorage (per member and trip), so it's there
 * straight after a reload; the trip page fetches it as soon as it knows who's signed in, the switcher prefetches a
 * conversation as the pointer reaches it, and the panel still refreshes both in the background, so anything
 * changed on another device shows up a moment later. Everything is keyed by the signed-in member: conversations
 * are private. */

/** localStorage key prefix; cleared with the account (lib/accountCleanup). */
export const STORED_LIST_PREFIX = "waypoint_assistant_v1:";

export type ConversationDetail = { conversation: AssistantConversation; messages: AssistantMessage[] };

const lists = new Map<string, AssistantConversation[]>();
const listRequests = new Map<string, Promise<AssistantConversation[]>>();
// Bumped by every local change to a trip's list, so a request started before it can't overwrite it.
const listVersions = new Map<string, number>();
const details = new Map<string, ConversationDetail>();
const detailRequests = new Map<string, Promise<ConversationDetail>>();

const uid = () => auth.currentUser?.uid ?? "";
const listKey = (tripId: string) => `${uid()}/${tripId}`;
const detailKey = (tripId: string, conversationId: string) => `${uid()}/${tripId}/${conversationId}`;

function readStoredList(tripId: string): AssistantConversation[] | undefined {
  if (!uid()) return undefined;
  try {
    const raw = localStorage.getItem(`${STORED_LIST_PREFIX}${listKey(tripId)}`);
    const list: unknown = raw ? JSON.parse(raw) : undefined;
    return Array.isArray(list) ? (list as AssistantConversation[]) : undefined;
  } catch {
    return undefined; // storage blocked or unreadable: the list loads as usual
  }
}

function keepList(tripId: string, list: AssistantConversation[]): void {
  lists.set(listKey(tripId), list);
  if (!uid()) return;
  try {
    localStorage.setItem(`${STORED_LIST_PREFIX}${listKey(tripId)}`, JSON.stringify(list));
  } catch {
    // Storage full or blocked: memory still has it.
  }
}

export function cachedConversations(tripId: string): AssistantConversation[] | undefined {
  const key = listKey(tripId);
  if (!lists.has(key)) {
    const stored = readStoredList(tripId);
    if (stored) lists.set(key, stored);
  }
  return lists.get(key);
}

/** The member's conversations on this trip. Joins a request already under way unless `fresh`. */
export function loadConversations(tripId: string, { fresh = false } = {}): Promise<AssistantConversation[]> {
  const key = listKey(tripId);
  const pending = listRequests.get(key);
  if (pending && !fresh) return pending;
  const version = listVersions.get(key) ?? 0;
  const request = listConversations(tripId)
    .then((list) => {
      if ((listVersions.get(key) ?? 0) === version) keepList(tripId, list);
      return lists.get(key) ?? list;
    })
    .finally(() => {
      if (listRequests.get(key) === request) listRequests.delete(key);
    });
  listRequests.set(key, request);
  return request;
}

/** Fetches the list ahead of the chat opening (the stored copy, if any, shows meanwhile). */
export function prefetchConversations(tripId: string): void {
  cachedConversations(tripId); // reads the stored copy into memory
  if (!listRequests.has(listKey(tripId))) loadConversations(tripId).catch(() => undefined); // the panel reports errors
}

/** After a local rename, delete or new conversation. */
export function storeConversations(tripId: string, list: AssistantConversation[]): void {
  const key = listKey(tripId);
  listVersions.set(key, (listVersions.get(key) ?? 0) + 1);
  keepList(tripId, list);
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
