"""Read-only tools: each looks up one slice of the trip (a day, a place, nearby places, weather, budget) so the
model asks for what a question needs instead of reading the whole plan. They never change anything.

Filled in by Wave 3; the assistant routes register everything in READ_TOOLS.
"""

from trip_assistant.tools.registry import AnyTool

READ_TOOLS: list[AnyTool] = []
