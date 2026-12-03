"""Read-only tools: each looks up one slice of the trip (a day, a place, nearby places, ideas to add or swap,
weather, budget, the trip's settings and people, its route, travel between places, a schedule check, the flight, the hotel),
or searches for any place on the trip, or reads a file the traveler shared, so the model asks for what a question needs instead of reading the whole
plan. They never change anything.

The order here is the order the model sees them in; keep it stable (it's part of the cacheable prompt prefix).
"""

from trip_assistant.tools.read.attachments import ReadSharedFile
from trip_assistant.tools.read.events import FindEvents
from trip_assistant.tools.read.hotel import GetHotel
from trip_assistant.tools.read.itinerary import FindInItinerary, GetDay, GetPlaceDetails
from trip_assistant.tools.read.places import PlacesNear
from trip_assistant.tools.read.search import SearchPlaces
from trip_assistant.tools.read.suggestions import GetSuggestions
from trip_assistant.tools.read.trip_facts import GetBudget, GetWeather
from trip_assistant.tools.read.trip_info import CheckSchedule, GetFlight, GetRoute, GetTravelTime, GetTripDetails
from trip_assistant.tools.registry import AnyTool

READ_TOOLS: list[AnyTool] = [
    GetDay(), FindInItinerary(), GetPlaceDetails(), PlacesNear(), GetSuggestions(), GetWeather(), GetBudget(),
    GetTripDetails(), GetRoute(), GetTravelTime(), CheckSchedule(), GetFlight(), SearchPlaces(),
    GetHotel(), ReadSharedFile(), FindEvents(),
]
