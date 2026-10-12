/**
 * Modular Calendar & Schedule Building Blocks (`@/components/calendar`)
 *
 * Exports reusable components, hooks, and schedule validation utilities shared
 * between the Trip Planning page (`/trip-planning`) and the Calendar view (`/calendar`):
 * - `TripDateRangePicker`: Top-bar start/end date selector with validation & persistence
 * - `ActivityScheduleEditor` / `TimeRangeEditor`: Activity calendar date & time picker with outside-trip-date warnings
 * - `DayWeatherTile`, `ActivityWeatherTile`, `TemperatureUnitToggle`, `useTemperatureUnit`: Weather & °F/°C components
 * - Schedule & date validation helpers (`validateActivityDateInTrip`, `validateVisitSchedule`, `rescheduleVisit`, etc.)
 */

export {
  default as TripDateRangePicker,
  getTodayDateString,
  getTripDayCount,
  validateTripDateRange,
  persistTripDatesToStorage,
  readPersistedTripDates,
  type TripDateRangePickerProps,
  type TripDateRangeValidation,
  type StoredTripDatesRecord,
} from "@/components/planning/TripDateRangePicker";

export {
  default as TimeRangeEditor,
  ActivityScheduleEditor,
  type TimeRangeEditorProps,
} from "@/components/itinerary/TimeRangeEditor";

export {
  DayWeatherTile,
  ActivityWeatherTile,
  TransitWeatherTile,
  WeatherConditionIcon,
  TemperatureUnitToggle,
  useTemperatureUnit,
  type DayWeatherTileProps,
  type ActivityWeatherTileProps,
  type TransitWeatherTileProps,
  type TemperatureUnitToggleProps,
} from "@/components/WeatherTile";

export {
  rescheduleVisit,
  retimeVisit,
  insertVisit,
  removeVisit,
  replaceVisit,
  validateVisitSchedule,
  validateModifiedLocations,
  validateActivityDateInTrip,
  resolveIsoDateForDay,
  formatIsoDateDisplay,
  parseOpeningHours,
  isOpenFor,
  getDefaultOperatingHours,
  type EditResult,
  type ScheduleValidationResult,
  type ActivityDateValidationResult,
} from "@/lib/itineraryEdits";
