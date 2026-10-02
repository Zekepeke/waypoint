"""Step 3 of the pipeline: lay the selected places out into days.

stay.py        destination days / days at a road-trip stopping spot
regions.py     one section of bubbles per day, built around its pillar
road_trip.py   road trips: how the days split, and driving days with stops spaced along the route
day_clock.py   the minute-by-minute day for stays, with meals
"""

from recommendation_system.scheduling.context import PlanContext
from recommendation_system.scheduling.road_trip import allocate_days, plan_road_trip
from recommendation_system.scheduling.stay import plan_stay

__all__ = ["PlanContext", "allocate_days", "plan_road_trip", "plan_stay"]
