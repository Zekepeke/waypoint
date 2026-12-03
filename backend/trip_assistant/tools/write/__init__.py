"""Edit tools (Story 9): each builds on the turn's change draft (trip_assistant/changes/) for the traveler to preview
and approve, mapped onto the existing apply_plan_edits, /dates, /preferences, /budget and /must-visit services.
Nothing here writes to the trip: a change is applied only when the traveler approves its preview.

The order here is the order the model sees them in, after the read-only tools; keep it stable.
"""

from trip_assistant.tools.registry import AnyTool
from trip_assistant.tools.write.events import ProposeEvent
from trip_assistant.tools.write.plan import ProposePlanChange, RelaxDay
from trip_assistant.tools.write.replan import ReplanDay
from trip_assistant.tools.write.trip import ProposeTripChange

WRITE_TOOLS: list[AnyTool] = [ProposePlanChange(), RelaxDay(), ProposeTripChange(), ReplanDay(), ProposeEvent()]
