# Wave 4 — Frontend assistant panel (commit 4)

First: read `frontend/AGENTS.md` and the relevant `frontend/node_modules/next/dist/docs/` pages (Next 16.3,
React 19.2). Don't edit `frontend/AGENTS.md` / `frontend/CLAUDE.md`.

## Facts from exploration

- Trip page: `src/app/trip-planning/page.tsx` (client component, ~3,700 lines), route `/trip-planning?id=<tripId>`.
- API helper `request<T>()` in `src/lib/api.ts` is private and always `res.json()`s → add a separate streaming helper.
  Reuse `currentToken()` (L96), `API_BASE_URL` (L3), the `{error:{code,message,field}}` → `ApiError` mapping.
- No streaming anywhere yet. Use `fetch` + `res.body.getReader()` + `TextDecoder`; EventSource can't send Bearer.
- Selection: `selectLocation(location)` (page L1445) opens the card detail and centres the Mapbox pin;
  `locations.find(l => l.placeId === pid)`; card DOM id `plan-visit-${location.id}`; preview via `setViewingStopId`.
- Styles: `.wp-chat`, `.wp-bubble`, `.wp-bubble--user` exist unused in `src/styles/theme.css` (L272–274);
  legacy utilities on this page: `bg-panel`, `text-muted`, `text-amber`, `border-border`, `rounded-xl`.
  Existing right-side map overlay ("Additional Activities", `absolute top-4 right-14`) — coordinate placement.
- Header: `src/components/planning/PlanningHeader.tsx` — add an "Assistant" toggle.

## Files

- `src/lib/assistant.ts`: types mirroring the backend schemas; `listConversations`, `createConversation`,
  `getConversation`, `renameConversation`, `deleteConversation`; `streamAssistantMessage(tripId, cid, content,
  handlers, signal)` parsing `event:`/`data:` frames.
- `src/components/assistant/AssistantPanel.tsx` (slide-over, Escape closes, focus management),
  `ConversationSwitcher.tsx`, `MessageList.tsx` (renders `[[place:id|Name]]` as buttons), `Composer.tsx`
  (draft kept on error, Retry), `ToolStatus.tsx`, `index.ts` barrel.
- Opening the panel creates a new conversation lazily (on first send) so empty ones don't pile up; past ones in
  the switcher.

## Done when

`npm run lint` + `npm run build` clean; manual run: ask the three verification questions, refresh → history
there, other trip → its own conversations, kill backend mid-question → error + Retry keeps the draft.
