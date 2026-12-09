from __future__ import annotations

import logging
from typing import Optional

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from google.api_core import exceptions as gcp_exceptions
from pydantic import BaseModel

logger = logging.getLogger(__name__)


class ErrorBody(BaseModel):
    code: str
    message: str
    field: Optional[str] = None
    # Only on trip_conflict (409): the version the trip is at now. Left out of every other error.
    currentVersion: Optional[int] = None


class ErrorResponse(BaseModel):
    error: ErrorBody


class DomainError(Exception):
    """Base class for errors that map to a fixed (status, code, message).

    Pass a message to replace the default one for this instance, e.g. to name the place at fault."""

    def __init__(self, message: Optional[str] = None) -> None:
        super().__init__(message or "")
        self.message = message


class MissingToken(DomainError): ...


class InvalidToken(DomainError): ...


class RequiresRecentLogin(DomainError): ...


class ServiceUnavailable(DomainError): ...


class UsernameTaken(DomainError): ...


class UserAlreadyExists(DomainError): ...


class ProfileIncomplete(DomainError): ...


class ProfileNotFound(DomainError): ...


# ---- recommendations ----


class LocationNotFound(DomainError): ...


class LocationNotAnArea(DomainError): ...


class TripTooShort(DomainError): ...


class PlacesUnavailable(DomainError): ...


# Past the day's Geoapify budget, a trip that would search a new city (recommendation_system/api/capacity.py). The
# message names the cities that can still be planned.
class AtCapacity(DomainError): ...


# ---- pinned items (Story 10) ----


class PinnedOutsideTripDates(DomainError): ...


class PinnedOverlap(DomainError): ...


class AlreadyPinned(DomainError): ...


class PinnedInvalidTime(DomainError): ...


class MustVisitOverlap(DomainError): ...


class PinnedItemNotFound(DomainError): ...


class VenueUnreachable(DomainError): ...


class PlanGenerationFailed(DomainError):
    """Generation failed on our side (the place search, a data source or the planner), not anything the traveler
    can change: nothing is saved, so the plan the trip had stays as it was."""


class RecommendationsNotGenerated(DomainError): ...


class MustVisitNotFound(DomainError): ...


class MustVisitOutsideTrip(DomainError): ...


class MustVisitIsArea(DomainError): ...


class MustVisitTooMany(DomainError): ...


class MustVisitExists(DomainError): ...


class MustVisitEntryNotFound(DomainError): ...


class NotYourMustVisit(DomainError): ...


class PlanEditInvalid(DomainError): ...


class PlanDayNotFound(DomainError): ...


# Regenerating one day (recommendation_system/api/regenerate_day.py): what it can't do yet, and a stale preview.
class DayConstraintsInvalid(DomainError): ...


class RegenerateRoadTrip(DomainError): ...


class RegenerateNotStayDay(DomainError): ...


class RegeneratePlaceholderPlan(DomainError): ...


class RegenerateSettingsChanged(DomainError): ...


class RegeneratePreviewChanged(DomainError): ...


class RegenerateTooFewPlaces(DomainError): ...


class PersonalPlanNotFound(DomainError): ...


class BudgetTooLow(DomainError): ...


class PreferencesInvalid(DomainError): ...


class StopsInvalid(DomainError): ...


# ---- trips ----


class TripNotFound(DomainError): ...


class TripAccessDenied(DomainError): ...


class FlightNotFound(DomainError): ...


class RouteNotComputable(DomainError): ...


# ---- members and invites (Story 11) ----


class NotAMember(DomainError): ...


class OwnerOnly(DomainError): ...


# ---- concurrent edits (Story 12) ----


class TripConflict(DomainError):
    """The trip changed since the caller last saw it (its version is not the expectedVersion they sent)."""

    def __init__(self, current_version: int, message: Optional[str] = None) -> None:
        super().__init__(message)
        self.current_version = current_version


class ExpectedVersionRequired(DomainError): ...


# ---- version history ----


class VersionNotFound(DomainError): ...


class VersionIsCurrent(DomainError): ...


class QueryTooShort(DomainError): ...


class CannotInviteSelf(DomainError): ...


class AlreadyAMember(DomainError): ...


class UserNotFound(DomainError): ...


class InviteNotFound(DomainError): ...


class InviteNotYours(DomainError): ...


class InviteNotPending(DomainError): ...


class RouteNotDrivable(DomainError): ...


class RateLimited(DomainError): ...


# ---- trip assistant ----


class ConversationNotFound(DomainError): ...


class AssistantUnavailable(DomainError): ...


class ChangeNotFound(DomainError): ...


class PlaceNotFound(DomainError): ...


class ChangeStale(DomainError): ...


class ChangeAlreadyDecided(DomainError): ...


class AttachmentUnsupported(DomainError): ...


class AttachmentTooLarge(DomainError): ...


class AttachmentUnreadable(DomainError): ...


class AttachmentNotFound(DomainError): ...


class RatingNotAllowed(DomainError): ...


class RatingInvalid(DomainError): ...


class TripPhotoTooLarge(DomainError): ...


class TripPhotoUnsupported(DomainError): ...


class TripPhotoUnreadable(DomainError): ...


class TripPhotoNotFound(DomainError): ...


class PackingItemNotFound(DomainError): ...


class PackingListFull(DomainError): ...


class InvalidAssignee(DomainError): ...


class NoItinerary(DomainError): ...


class PackingSectionNotFound(DomainError): ...


class PackingSectionExists(DomainError): ...


class PackingSectionsFull(DomainError): ...


class AlbumPhotoNotFound(DomainError): ...


class AlbumFull(DomainError): ...


class AlbumPhotoNotYours(DomainError): ...


class AlbumLocationInvalid(DomainError): ...


class TripNotFinished(DomainError): ...


class TripEnded(DomainError): ...


class WrappedSnapshotTooLarge(DomainError): ...


class TripAlreadyStarted(DomainError): ...


class TripNotTraveling(DomainError): ...


class DayNotCurrent(DomainError): ...


class DayLocked(DomainError): ...


# Group budget (Story S3-6): rooms, expenses and paying each other back.
class InvalidRooms(DomainError): ...


class SplitMismatch(DomainError): ...


class InvalidExpense(DomainError): ...


class ExpenseNotFound(DomainError): ...


class NotExpenseOwner(DomainError): ...


class SettlementNotFound(DomainError): ...


class TripActivityNotFound(DomainError): ...


class NotCheckedOff(DomainError): ...


class PlaceReviewNotFound(DomainError): ...


class TripReviewNeeded(DomainError): ...


class JournalEntryNotFound(DomainError): ...


class JournalEntryNotYours(DomainError): ...


# ---- photo guessing game (app/services/game.py) ----


class GameRoundNotFound(DomainError): ...


class GameRoundAlreadyGuessed(DomainError): ...


class GamePoolEmpty(DomainError): ...


class GamePhotoUnavailable(DomainError): ...


class GameRoundNotGuessed(DomainError): ...


class GameSuitcaseEmpty(DomainError): ...


class GameDestinationNotFound(DomainError): ...


# (HTTP status, code, message, field)
_ERRORS: dict[type[DomainError], tuple[int, str, str, Optional[str]]] = {
    MissingToken: (401, "MISSING_TOKEN", "Authentication is required.", None),
    InvalidToken: (401, "INVALID_TOKEN", "The authentication token is invalid or expired.", None),
    RequiresRecentLogin: (401, "REQUIRES_RECENT_LOGIN", "For your security, sign in again to confirm this change.", None),
    ServiceUnavailable: (503, "SERVICE_UNAVAILABLE", "The service is temporarily unavailable. Please try again.", None),
    UsernameTaken: (409, "USERNAME_TAKEN", "That username is taken. Choose a different username.", "username"),
    UserAlreadyExists: (409, "USER_ALREADY_EXISTS", "This account already has a profile.", None),
    ProfileIncomplete: (403, "PROFILE_INCOMPLETE", "Choose a username to finish setting up your account.", None),
    # GET /user/me: same code as ProfileIncomplete, but 404 because the resource itself is missing.
    ProfileNotFound: (404, "PROFILE_INCOMPLETE", "Choose a username to finish setting up your account.", None),
    LocationNotFound: (422, "LOCATION_NOT_FOUND", "We couldn't find one of the stops on this trip.", "stops"),
    LocationNotAnArea: (422, "LOCATION_NOT_AN_AREA", "Each stop must be a city, region or park picked from the location search.", "stops"),
    TripTooShort: (422, "TRIP_TOO_SHORT", "This trip is too short to cover the driving between its stops. Add days or remove a stop.", None),
    PlacesUnavailable: (503, "PLACES_UNAVAILABLE", "We couldn't reach the places service. Please try again.", None),
    AtCapacity: (503, "AT_CAPACITY", "We're at capacity for new cities today. Please try again tomorrow.", None),
    PlanGenerationFailed: (502, "plan_generation_failed", "We couldn't generate your plan. Try again.", None),
    PinnedOutsideTripDates: (422, "outside_trip_dates", "That day isn't one of this trip's days.", "date"),
    PinnedOverlap: (422, "pinned_overlap", "This overlaps another pinned item. Remove it first.", None),
    AlreadyPinned: (400, "already_pinned", "This event is already in your plan.", None),
    PinnedInvalidTime: (422, "invalid_time", "Give a start and an end time, with the end after the start.", None),
    MustVisitOverlap: (422, "must_visit_overlap", "This overlaps one of your must-visits. Move or remove it first.", None),
    PinnedItemNotFound: (404, "pinned_item_not_found", "That pinned item isn't on this trip.", None),
    VenueUnreachable: (422, "venue_unreachable", "You'll be too far from that venue that day.", None),
    MustVisitNotFound: (422, "MUST_VISIT_NOT_FOUND", "We couldn't find one of your must-visit places.", "mustVisit"),
    MustVisitOutsideTrip: (422, "MUST_VISIT_OUTSIDE_TRIP", "One of your must-visit places isn't on this trip.", "mustVisit"),
    MustVisitIsArea: (422, "MUST_VISIT_IS_AREA", "Must-visit places are specific places like sights or restaurants. Add towns and cities as stops instead.", "mustVisit"),
    MustVisitTooMany: (422, "MUST_VISIT_TOO_MANY", "That's more must-visit places than a trip can hold.", "mustVisit"),
    MustVisitExists: (400, "must_visit_exists", "That place is already on the must-visit list.", "mustVisit"),
    MustVisitEntryNotFound: (404, "must_visit_entry_not_found", "That must-visit place isn't on this trip's list.", None),
    NotYourMustVisit: (403, "not_your_must_visit", "Only the person who added a must-visit place, or the trip's owner, can remove it.", None),
    BudgetTooLow: (422, "BUDGET_TOO_LOW", "That budget is too low to plan this trip around.", "budget"),
    PreferencesInvalid: (422, "PREFERENCES_INVALID", "Those trip preferences can't be used for this trip.", "preferences"),
    StopsInvalid: (422, "STOPS_INVALID", "Those stops can't be used for this trip.", "stops"),
    PlanEditInvalid: (422, "PLAN_EDIT_INVALID", "That change doesn't fit this trip's plan. Reload the page and try again.", "days"),
    RecommendationsNotGenerated: (404, "NOT_GENERATED", "This trip has no recommendations yet. Generate a plan first.", None),
    PlanDayNotFound: (404, "PLAN_DAY_NOT_FOUND", "This trip has no plan for that day.", None),
    PersonalPlanNotFound: (404, "PERSONAL_PLAN_NOT_FOUND", "You have no personal plan for that day.", None),
    TripNotFound: (404, "TRIP_NOT_FOUND", "The requested trip was not found.", None),
    FlightNotFound: (404, "FLIGHT_NOT_FOUND", "That flight isn't on this trip.", None),
    TripAccessDenied: (403, "TRIP_ACCESS_DENIED", "You do not have access to this trip.", None),
    NotAMember: (403, "not_a_member", "You are not a member of this trip.", None),
    OwnerOnly: (403, "owner_only", "Only the trip's owner can do that.", None),
    TripConflict: (409, "trip_conflict", "This trip was just updated by someone else.", None),
    VersionNotFound: (404, "version_not_found", "That version of the trip wasn't found.", None),
    VersionIsCurrent: (400, "version_is_current", "That's the trip as it is now, so there's nothing to restore.", None),
    ExpectedVersionRequired: (400, "expected_version_required", "Send the trip version you are editing as expectedVersion.", "expectedVersion"),
    QueryTooShort: (400, "query_too_short", "Type at least 2 characters to search.", "q"),
    CannotInviteSelf: (400, "cannot_invite_self", "You can't invite yourself.", "uid"),
    AlreadyAMember: (400, "already_a_member", "That person is already on this trip.", "uid"),
    UserNotFound: (404, "user_not_found", "We couldn't find that user.", "uid"),
    InviteNotFound: (404, "invite_not_found", "That invite was not found.", None),
    InviteNotYours: (403, "invite_not_yours", "That invite was sent to someone else.", None),
    InviteNotPending: (409, "invite_not_pending", "That invite was already answered.", None),
    RouteNotComputable: (422, "ROUTE_NOT_COMPUTABLE", "At least two stops with valid locations are required to compute a driving route.", "stops"),
    RateLimited: (429, "RATE_LIMITED", "Too many requests. Please wait a minute and try again.", None),
    RouteNotDrivable: (422, "ROUTE_NOT_DRIVABLE", "This trip has no available routes between the selected destinations.", "stops"),
    # Another member's conversation is reported as missing too: conversations are private.
    ConversationNotFound: (404, "CONVERSATION_NOT_FOUND", "That conversation was not found.", None),
    AssistantUnavailable: (503, "ASSISTANT_UNAVAILABLE", "The trip assistant isn't available right now. Please try again.", None),
    # An assistant change set is private to the member it was proposed to, like the conversation it's in.
    ChangeNotFound: (404, "CHANGE_NOT_FOUND", "That change was not found.", None),
    PlaceNotFound: (404, "PLACE_NOT_FOUND", "That place isn't one of this trip's places.", None),
    DayConstraintsInvalid: (400, "DAY_CONSTRAINTS_INVALID", "Those settings for the day can't be used.", "constraints"),
    RegenerateRoadTrip: (400, "REGENERATE_ROAD_TRIP", "A road trip's days can't be rebuilt one at a time yet. Regenerate the whole trip instead.", None),
    RegenerateNotStayDay: (400, "REGENERATE_NOT_STAY_DAY", "Only a day spent at a destination can be rebuilt. Travel days and the way home can't.", None),
    RegeneratePlaceholderPlan: (400, "REGENERATE_PLACEHOLDER_PLAN", "This trip's plan was a placeholder. Regenerate the whole trip first.", None),
    RegenerateSettingsChanged: (400, "REGENERATE_SETTINGS_CHANGED", "This trip's dates, stops, styles, exclusions, must-visits or pace changed since its plan was made. Regenerate the whole trip first.", None),
    RegenerateTooFewPlaces: (400, "REGENERATE_TOO_FEW_PLACES", "Not enough places nearby fit these settings. Try without Indoor only.", "constraints"),
    RegeneratePreviewChanged: (409, "REGENERATE_PREVIEW_CHANGED", "This day would come out differently now. Preview it again before applying.", None),
    ChangeStale: (409, "CHANGE_STALE", "The trip changed after this was proposed, so it wasn't applied. Ask the assistant again for an up-to-date change.", None),
    ChangeAlreadyDecided: (409, "CHANGE_ALREADY_DECIDED", "This change was already applied, discarded or undone.", None),
    # Files shared in the assistant chat (trip_assistant/attachments): the type is decided from the file's content.
    AttachmentUnsupported: (415, "UNSUPPORTED_FILE", "Only images (PNG, JPEG or WebP), PDFs and .ics calendar files can be shared.", "file"),
    AttachmentTooLarge: (413, "FILE_TOO_LARGE", "That file is over 10 MB. Share a smaller one.", "file"),
    AttachmentUnreadable: (422, "UNREADABLE_FILE", "We couldn't read that file.", "file"),
    # Like conversations, a shared file is private to the member who shared it.
    AttachmentNotFound: (404, "ATTACHMENT_NOT_FOUND", "That file was not found.", None),
    # A trip's own cover photo (app/services/trip_photos.py): compressed in the browser first, checked again here.
    # Rating a shared trip (app/services/ratings.py): the message says why it can't be rated.
    RatingNotAllowed: (403, "RATING_NOT_ALLOWED", "This trip can't be rated.", None),
    RatingInvalid: (422, "RATING_INVALID", "Rate trips from 1 to 5 stars, in half stars.", "stars"),
    TripPhotoTooLarge: (413, "PHOTO_TOO_LARGE", "That photo is too large. Choose a smaller one.", "photo"),
    TripPhotoUnsupported: (415, "PHOTO_UNSUPPORTED", "Only JPEG, PNG or WebP photos can be used.", "photo"),
    TripPhotoUnreadable: (422, "PHOTO_UNREADABLE", "We couldn't read that photo. Try another one.", "photo"),
    TripPhotoNotFound: (404, "PHOTO_NOT_FOUND", "This trip has no photo of its own.", None),
    # The group packing list (app/services/packing.py).
    PackingItemNotFound: (404, "PACKING_ITEM_NOT_FOUND", "That item isn't on this packing list anymore.", None),
    PackingListFull: (422, "PACKING_LIST_FULL", "This packing list is full. Remove some items to add more.", None),
    InvalidAssignee: (422, "INVALID_ASSIGNEE", "Items can go to everyone, someone on this trip or one of the list's sections.", "assignee"),
    PackingSectionNotFound: (404, "PACKING_SECTION_NOT_FOUND", "That section isn't on this packing list anymore.", None),
    PackingSectionExists: (409, "PACKING_SECTION_EXISTS", "There's already a section with that name.", "name"),
    PackingSectionsFull: (422, "PACKING_SECTIONS_FULL", "This packing list has as many sections as it can hold. Delete one to make another.", None),
    NoItinerary: (409, "NO_ITINERARY", "This trip has no itinerary yet. Generate one first, then suggest a packing list from it.", None),
    AlbumPhotoNotFound: (404, "ALBUM_PHOTO_NOT_FOUND", "That photo isn't in the trip's album any more.", None),
    JournalEntryNotFound: (404, "JOURNAL_ENTRY_NOT_FOUND", "That journal entry isn't there any more.", None),
    JournalEntryNotYours: (403, "JOURNAL_ENTRY_NOT_YOURS",
                           "Only whoever wrote an entry, or the trip's owner, can remove it.", None),
    TripNotFinished: (409, "TRIP_NOT_FINISHED", "The photo album opens once the trip's planning is finished.", None),
    TripEnded: (409, "TRIP_ENDED", "This trip has ended, so it can't be changed any more.", None),
    WrappedSnapshotTooLarge: (413, "WRAPPED_TOO_LARGE", "This trip's Wrapped is too large to keep.", None),
    TripAlreadyStarted: (409, "TRIP_ALREADY_STARTED", "This trip has already been started.", None),
    TripNotTraveling: (409, "TRIP_NOT_TRAVELING", "Start the trip first.", None),
    DayNotCurrent: (409, "DAY_NOT_CURRENT", "That day isn't the trip's current day. Refresh to see where the trip is.",
                    None),
    DayLocked: (409, "DAY_LOCKED", "Only the current day's activities can be checked off.", None),
    InvalidRooms: (422, "INVALID_ROOMS", "Everyone on the trip needs exactly one room.", "rooms"),
    SplitMismatch: (422, "SPLIT_MISMATCH", "The shares don't add up to the expense's total.", "shares"),
    InvalidExpense: (422, "INVALID_EXPENSE", "That expense couldn't be saved. Check who paid and who's in it.", None),
    ExpenseNotFound: (404, "EXPENSE_NOT_FOUND", "That expense isn't on this trip anymore.", None),
    NotExpenseOwner: (403, "NOT_EXPENSE_OWNER",
                      "Only whoever added or paid for an expense, or the trip's owner, can change it.", None),
    SettlementNotFound: (404, "SETTLEMENT_NOT_FOUND", "That payment isn't on this trip anymore.", None),
    TripActivityNotFound: (404, "ACTIVITY_NOT_FOUND", "That activity isn't on that day of the trip.", None),
    NotCheckedOff: (409, "NOT_CHECKED_OFF", "Check a place off before reviewing it.", None),
    PlaceReviewNotFound: (404, "PLACE_REVIEW_NOT_FOUND", "You haven't reviewed that place.", None),
    TripReviewNeeded: (409, "TRIP_REVIEW_NEEDED", "Rate the trip before ending it.", None),
    AlbumLocationInvalid: (422, "ALBUM_LOCATION_INVALID", "That location couldn't be read. Pick it again.", "location"),
    AlbumFull: (409, "ALBUM_FULL", "This trip's album is full. Remove a few photos to add more.", None),
    AlbumPhotoNotYours: (403, "ALBUM_PHOTO_NOT_YOURS", "Only whoever added a photo, or the trip's owner, can remove it.",
                         None),
    # The photo guessing game. Rounds are private, like conversations: another player's round is reported as missing.
    GameRoundNotFound: (404, "GAME_ROUND_NOT_FOUND", "That round wasn't found. Start a new one.", None),
    GameRoundAlreadyGuessed: (409, "GAME_ROUND_ALREADY_GUESSED", "You've already guessed this round.", None),
    GamePoolEmpty: (503, "GAME_POOL_EMPTY", "The guessing game has no places to show yet.", None),
    GamePhotoUnavailable: (502, "GAME_PHOTO_UNAVAILABLE", "We couldn't load this round's photo. Start a new round.", None),
    GameRoundNotGuessed: (409, "GAME_ROUND_NOT_GUESSED", "Guess where this place is before keeping or tossing it.", None),
    GameSuitcaseEmpty: (422, "GAME_SUITCASE_EMPTY", "Keep a few places you like first: your trip is built from them.", None),
    GameDestinationNotFound: (422, "GAME_DESTINATION_NOT_FOUND", "We couldn't find the city your kept places are in. Try keeping a few more.", None),
}

# Transient Firestore failures are our fault, not the caller's.
_TRANSIENT = (
    gcp_exceptions.ServiceUnavailable,
    gcp_exceptions.DeadlineExceeded,
    gcp_exceptions.RetryError,
)


def _respond(
    status: int, code: str, message: str, field: Optional[str] = None, current_version: Optional[int] = None
) -> JSONResponse:
    body = ErrorResponse(error=ErrorBody(code=code, message=message, field=field, currentVersion=current_version))
    content = body.model_dump()
    if current_version is None:
        del content["error"]["currentVersion"]
    headers = {"WWW-Authenticate": "Bearer"} if status == 401 else None
    return JSONResponse(status_code=status, content=content, headers=headers)


def _domain_error_handler(_: Request, exc: Exception) -> JSONResponse:
    status, code, message, field = _ERRORS[type(exc)]  # type: ignore[index]
    return _respond(status, code, getattr(exc, "message", None) or message, field, getattr(exc, "current_version", None))


def _validation_error_handler(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, RequestValidationError)
    errors = exc.errors()
    if errors:
        # A name that isn't allowed (services/content_filter.py): said as it is, on the field to change.
        for err in errors:
            if err.get("type") == "content_not_allowed":
                loc_parts = [str(x) for x in err.get("loc", ()) if x not in ("body", "path", "query", "__root__")]
                return _respond(422, "CONTENT_NOT_ALLOWED", str(err.get("msg")), ".".join(loc_parts) or None)
        for err in errors:
            loc = err.get("loc", ())
            if "username" in loc:
                return _respond(
                    422,
                    "INVALID_USERNAME",
                    "Usernames are 3-20 characters: lowercase letters, numbers, and underscores, starting with a letter or number.",
                    "username",
                )
        first = errors[0]
        msg = str(first.get("msg", "The request is invalid."))
        if msg.startswith("Value error, "):
            msg = msg[len("Value error, "):]
        loc_parts = [str(x) for x in first.get("loc", ()) if x not in ("body", "__root__")]
        field = ".".join(loc_parts) if loc_parts else None
        return _respond(422, "VALIDATION_ERROR", msg, field)

    return _respond(422, "VALIDATION_ERROR", "The request is invalid.")


def _unhandled_error_handler(_: Request, exc: Exception) -> JSONResponse:
    if isinstance(exc, _TRANSIENT):
        logger.warning("Transient backend failure: %r", exc)
        status, code, message, field = _ERRORS[ServiceUnavailable]
        return _respond(status, code, message, field)
    logger.exception("Unhandled error", exc_info=exc)
    return _respond(500, "INTERNAL_ERROR", "Something went wrong. Please try again.")


def register_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(DomainError, _domain_error_handler)
    app.add_exception_handler(RequestValidationError, _validation_error_handler)
    app.add_exception_handler(Exception, _unhandled_error_handler)
