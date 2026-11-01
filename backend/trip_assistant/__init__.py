"""Waypoint's trip assistant: a chat agent bound to one trip.

It answers questions about the trip from its stored itinerary and real place data (Story 8), and is laid out so
plain-language edits (Story 9) and attachments with conflict checks (Story 10) slot in beside it:

  llm/            provider-neutral chat types, the Groq client, a scripted fake for tests, turn cost logging
  conversations/  conversations and their messages in Firestore (trips/{tripId}/conversations)
  context/        the trip's stored data turned into compact facts the prompt and tools use
  prompts/        system rules and the fixed-order prompt assembly
  tools/          the tool registry; read/ holds read-only tools, write/ is reserved for Story 9's edit tools
  agent/          one conversation turn: model calls, tool calls, streamed events
  attachments/    Story 10: uploaded files turned into structured items
  conflicts/      Story 10: opening-hours, travel-time, weather and budget checks for proposed changes
  api/            the FastAPI routes under /trips/{tripId}/assistant

The recommendation system still makes the itineraries; the model only reads them here.
"""
