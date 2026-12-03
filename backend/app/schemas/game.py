"""The photo guessing game: a round shows a place's photo (or street view), the player drops a pin and may name the
city, and the guess is scored by distance with a bonus for the right city. See app/services/game.py."""

from __future__ import annotations

from datetime import date
from typing import Annotated, Optional

from pydantic import Field, StringConstraints

from app.schemas.trips import Pace, TripOut
from recommendation_system.schemas.common import CamelModel

CityGuess = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


class GameRoundOut(CamelModel):
    """A new round. Nothing in it names or locates the place: the photo comes through photo_path (served by the API,
    so the image's own address, which names the file, never reaches the browser), and the credit waits for the
    guess. street_view_image_id is a Mapillary image for the 360° viewer, when the place has one."""

    round_id: str
    photo_path: str
    street_view_image_id: Optional[str] = None


class GuessIn(CamelModel):
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)
    city: Optional[CityGuess] = None  # the city the player names, for the bonus


class GameLocation(CamelModel):
    lat: float
    lng: float


class GamePlaceReveal(CamelModel):
    """The place, shown once the round is guessed."""

    place_id: str
    name: str
    summary: str
    type: str  # what kind of place it is, as shown on its card: "Old town", "National park", "Shrine"
    city: str
    country: str
    location: GameLocation
    photo_credit: Optional[str] = None  # shown with the photo, as its CC BY-SA license requires
    photo_credit_url: Optional[str] = None


class GuessResult(CamelModel):
    distance_km: float
    distance_points: int  # 0 to MAX_DISTANCE_POINTS
    city_named: bool
    city_correct: bool
    city_bonus: int  # CITY_BONUS when the named city is right, else 0
    points: int  # distance_points + city_bonus
    max_points: int
    place: GamePlaceReveal


class VerdictIn(CamelModel):
    keep: bool  # true puts the place in the suitcase, false tosses it (either can be changed later)


class VerdictOut(CamelModel):
    kept: bool
    suitcase_size: int


class SuitcaseOut(CamelModel):
    places: list[GamePlaceReveal]  # newest first


class GameTripIn(CamelModel):
    """What the suitcase can't say: when, how much, and how full the days are. A starting city (picked from
    /locations/autocomplete) lets the trip look for flights, as on the trip form."""

    start_date: date
    end_date: date
    budget: float = Field(gt=0)
    pace: Pace = "moderate"
    name: Optional[Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]] = None
    starting_city: Optional[Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]] = None
    starting_city_place_id: Optional[Annotated[str, StringConstraints(min_length=1, max_length=300)]] = None


class GameTripSkip(CamelModel):
    """A kept place that didn't become a must-visit, and why."""

    place_id: str
    name: str
    reason: str


class GameTripOut(CamelModel):
    """The trip made from the suitcase, not yet planned: generate it with POST /trips/{id}/generate."""

    trip: TripOut
    destination: str
    must_visit: list[str]  # the kept places it will include, by name
    styles: list[str]  # trip styles from the kinds of places kept; empty means the usual defaults
    skipped: list[GameTripSkip]
