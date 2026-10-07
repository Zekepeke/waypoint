"use client";
/* eslint-disable @next/next/no-img-element */

import React, { useState, useEffect, Suspense, type ReactNode } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import TripMap from "@/components/TripMap";
import {
  getTrip,
  getTripPlan,
  generateTripPlan,
  getTripRoute,
  type TripRouteResult,
  type TripResponse,
  type PlanDayWeather,
  type PlanActivityWeather,
} from "@/lib/api";
import { auth } from "@/lib/firebase";
import { adaptPlanToTripLocations } from "@/lib/tripAdapter";
import { DayWeatherTile, ActivityWeatherTile } from "@/components/WeatherTile";
import UserMenu from "@/components/auth/UserMenu";

export type GooglePlacesGeometry = {
  location: {
    lat: number;
    lng: number;
  };
};

export type SwapSuggestion = {
  id: string;
  placeId?: string | null;
  place_id?: string | null;
  name: string;
  formattedAddress?: string | null;
  formatted_address?: string | null;
  latitude?: number | null;
  longitude?: number | null;
  geometry?: GooglePlacesGeometry | null;
  imageUrl?: string | null;
  description?: string | null;
  travelTime?: string | null;
  matchLabel?: string | null;
  rating?: number | null;
  userRatingsTotal?: number | null;
  user_ratings_total?: number | null;
  types?: string[] | null;
  startTime?: string | null;
  endTime?: string | null;
  timeWindow?: string | null;
  timeSlot?: string | null;
};

export type TripLocation = {
  id: string;
  placeId?: string | null;
  place_id?: string | null;
  name: string;
  formattedAddress?: string | null;
  formatted_address?: string | null;
  latitude?: number | null;
  longitude?: number | null;
  geometry?: GooglePlacesGeometry | null;
  imageUrl?: string | null;
  description?: string | null;
  nights?: number | null;
  type?: string | null;
  types?: string[] | null;
  status?: string | null;
  rating?: number | null;
  userRatingsTotal?: number | null;
  user_ratings_total?: number | null;
  suggestions?: SwapSuggestion[] | null;
  dayNumber?: number | null;
  dayTitle?: string | null;
  dayDate?: string | null;
  startTime?: string | null;
  endTime?: string | null;
  timeWindow?: string | null;
  timeSlot?: string | null;
  weather?: PlanActivityWeather | null;
  dayWeather?: PlanDayWeather | null;
};

export type DayGroupedLocations = {
  dayNumber: number;
  dayTitle: string;
  dayDate?: string | null;
  dayWeather?: PlanDayWeather | null;
  locations: TripLocation[];
  totalStops: number;
};

function formatDisplayTime(t?: string | null): string {
  if (!t) return "";
  const parts = t.split(":");
  if (parts.length < 2) return t;
  const h = parseInt(parts[0], 10);
  const m = parts[1].slice(0, 2);
  if (isNaN(h)) return t;
  const ampm = h >= 12 ? "PM" : "AM";
  const h12 = h % 12 || 12;
  return `${h12}:${m} ${ampm}`;
}

function formatTimeWindow(
  startTime?: string | null,
  endTime?: string | null,
  timeWindow?: string | null
): string | null {
  if (timeWindow) return timeWindow;
  if (!startTime) return null;
  const s = formatDisplayTime(startTime);
  if (!endTime) return s;
  const e = formatDisplayTime(endTime);
  return `${s} – ${e}`;
}

const US_STATE_CODES = new Set([
  "AL", "AK", "AZ", "AR", "CA", "CO", "CT", "DE", "FL", "GA",
  "HI", "ID", "IL", "IN", "IA", "KS", "KY", "LA", "ME", "MD",
  "MA", "MI", "MN", "MS", "MO", "MT", "NE", "NV", "NH", "NJ",
  "NM", "NY", "NC", "ND", "OH", "OK", "OR", "PA", "RI", "SC",
  "SD", "TN", "TX", "UT", "VT", "VA", "WA", "WV", "WI", "WY",
  "DC", "PR", "VI", "GU", "AS", "MP",
]);

const CANADIAN_PROVINCES = new Set([
  "AB", "BC", "MB", "NB", "NL", "NS", "NT", "NU", "ON", "PE", "QC", "SK", "YT",
]);

const AUSTRALIAN_STATES = new Set([
  "NSW", "VIC", "QLD", "WA", "SA", "TAS", "ACT", "NT",
]);

const US_STATE_NAMES: Record<string, string> = {
  alabama: "AL", alaska: "AK", arizona: "AZ", arkansas: "AR", california: "CA",
  colorado: "CO", connecticut: "CT", delaware: "DE", florida: "FL", georgia: "GA",
  hawaii: "HI", idaho: "ID", illinois: "IL", indiana: "IN", iowa: "IA",
  kansas: "KS", kentucky: "KY", louisiana: "LA", maine: "ME", maryland: "MD",
  massachusetts: "MA", michigan: "MI", minnesota: "MN", mississippi: "MS", missouri: "MO",
  montana: "MT", nebraska: "NE", nevada: "NV", "new hampshire": "NH", "new jersey": "NJ",
  "new mexico": "NM", "new york": "NY", "north carolina": "NC", "north dakota": "ND", ohio: "OH",
  oklahoma: "OK", oregon: "OR", pennsylvania: "PA", "rhode island": "RI", "south carolina": "SC",
  "south dakota": "SD", tennessee: "TN", texas: "TX", utah: "UT", vermont: "VT",
  virginia: "VA", washington: "WA", "west virginia": "WV", wisconsin: "WI", wyoming: "WY",
  "district of columbia": "DC", "puerto rico": "PR",
};

function extractUSState(str: string): { state: string; remainingText: string } | null {
  if (!str) return null;
  const codeMatch = str.match(/\b([A-Z]{2})\b(?:\s+\d{5}(?:-\d{4})?)?/);
  if (codeMatch && US_STATE_CODES.has(codeMatch[1])) {
    const state = codeMatch[1];
    const remainingText = str.slice(0, codeMatch.index).trim();
    return { state, remainingText };
  }

  const lower = str.toLowerCase();
  for (const [name, code] of Object.entries(US_STATE_NAMES)) {
    const idx = lower.indexOf(name);
    if (idx !== -1) {
      const remainingText = str.slice(0, idx).trim();
      return { state: code, remainingText };
    }
  }

  return null;
}

function isProvinceOrPostalOnly(str: string): boolean {
  const trimmed = str.trim();
  const caMatch = trimmed.match(/^([A-Z]{2})\b(?:\s+[A-Z\d]{3}\s*[A-Z\d]{3})?$/i);
  if (caMatch && CANADIAN_PROVINCES.has(caMatch[1].toUpperCase())) {
    return true;
  }
  const auMatch = trimmed.match(/^([A-Z]{2,3})\s+\d{4}$/i);
  if (auMatch && AUSTRALIAN_STATES.has(auMatch[1].toUpperCase())) {
    return true;
  }
  if (/^[A-Z0-9\s-]{3,10}$/i.test(trimmed) && /\d/.test(trimmed) && trimmed.length <= 10) {
    return true;
  }
  return false;
}

function cleanInternationalCity(raw: string): string {
  let cleaned = raw.trim();
  cleaned = cleaned.replace(/^[A-Z]{1,2}-?\d{4,6}\s+/i, "");
  cleaned = cleaned.replace(/^\d{4,6}\s+/, "");
  cleaned = cleaned.replace(/\s+[A-Z]{1,2}\d[A-Z\d]?\s*\d[A-Z]{2}$/i, "");
  for (const auState of AUSTRALIAN_STATES) {
    const reg = new RegExp(`\\s+${auState}\\s+\\d{4}$`, "i");
    cleaned = cleaned.replace(reg, "");
  }
  for (const caProv of CANADIAN_PROVINCES) {
    const reg = new RegExp(`\\s+${caProv}\\b.*$`, "i");
    cleaned = cleaned.replace(reg, "");
  }
  cleaned = cleaned.replace(/\s+[\d-]{4,10}$/, "");
  cleaned = cleaned.replace(/\s+[A-Z]{2}$/, "");
  return cleaned.trim();
}

/**
 * Shortens formatted addresses to:
 * - Inside the US: "City, State" (e.g. "Chicago, IL", "Porter, IN")
 * - Outside the US: "City, Country" (e.g. "Paris, France", "London, United Kingdom", "Tokyo, Japan")
 */
function formatShortAddress(address?: string | null, placeName?: string | null): string {
  if (!address) return "";
  const trimmed = address.trim();
  if (!trimmed) return "";

  const parts = trimmed.split(",").map((p) => p.trim()).filter(Boolean);
  if (parts.length === 0) return "";

  // If first part is the place name itself, omit it to avoid mistaking it for city/country
  if (placeName && parts.length > 1 && parts[0].toLowerCase() === placeName.toLowerCase()) {
    parts.shift();
  }

  if (parts.length === 1) return parts[0];

  const lastPart = parts[parts.length - 1];
  const upperLast = lastPart.toUpperCase();
  const isExplicitUS =
    upperLast === "USA" ||
    upperLast === "US" ||
    upperLast === "UNITED STATES" ||
    upperLast === "UNITED STATES OF AMERICA";

  const secondToLast = parts.length >= 2 ? parts[parts.length - 2] : "";
  const stateFromSecondToLast = extractUSState(secondToLast);
  const stateFromLast = !isExplicitUS ? extractUSState(lastPart) : null;

  if (isExplicitUS && stateFromSecondToLast) {
    const state = stateFromSecondToLast.state;
    let city = parts.length >= 3 ? parts[parts.length - 3] : stateFromSecondToLast.remainingText;
    if (!city && stateFromSecondToLast.remainingText) {
      city = stateFromSecondToLast.remainingText;
    }
    return city ? `${city}, ${state}` : state;
  }

  if (stateFromLast) {
    const state = stateFromLast.state;
    let city = parts.length >= 2 ? parts[parts.length - 2] : stateFromLast.remainingText;
    if (!city && stateFromLast.remainingText) {
      city = stateFromLast.remainingText;
    }
    return city ? `${city}, ${state}` : state;
  }

  if (stateFromSecondToLast) {
    const state = stateFromSecondToLast.state;
    const city = parts.length >= 3 ? parts[parts.length - 3] : stateFromSecondToLast.remainingText;
    return city ? `${city}, ${state}` : state;
  }

  if (isExplicitUS) {
    const city = parts.length >= 2 ? parts[parts.length - 2] : parts[0];
    return `${city}, USA`;
  }

  // Outside the United States: City, Country
  const country = lastPart;
  let rawCity = parts.length >= 2 ? parts[parts.length - 2] : "";

  if (isProvinceOrPostalOnly(rawCity) && parts.length >= 3) {
    rawCity = parts[parts.length - 3];
  }

  let city = cleanInternationalCity(rawCity);
  if (!city) {
    city = rawCity;
  }

  return city ? `${city}, ${country}` : country;
}

function groupLocationsByDay(locations: TripLocation[]): DayGroupedLocations[] {
  if (!locations.length) return [];

  const dayBuckets = new Map<
    number,
    {
      dayTitle?: string | null;
      dayDate?: string | null;
      dayWeather?: PlanDayWeather | null;
      items: TripLocation[];
    }
  >();
  let currentDay = 1;

  locations.forEach((loc) => {
    let day = loc.dayNumber ?? null;
    if (day == null) {
      day = currentDay;
    } else {
      currentDay = day;
    }

    if (!dayBuckets.has(day)) {
      dayBuckets.set(day, {
        dayTitle: loc.dayTitle || `Day ${day}`,
        dayDate: loc.dayDate,
        dayWeather: loc.dayWeather,
        items: [],
      });
    }

    const bucket = dayBuckets.get(day)!;
    if (!bucket.dayTitle && loc.dayTitle) bucket.dayTitle = loc.dayTitle;
    if (!bucket.dayDate && loc.dayDate) bucket.dayDate = loc.dayDate;
    if (!bucket.dayWeather && loc.dayWeather) bucket.dayWeather = loc.dayWeather;
    bucket.items.push(loc);

    if (loc.nights && loc.nights > 0 && loc.dayNumber == null) {
      currentDay += loc.nights;
    }
  });

  const result: DayGroupedLocations[] = [];
  const sortedDayKeys = Array.from(dayBuckets.keys()).sort((a, b) => a - b);

  for (const dayNum of sortedDayKeys) {
    const bucket = dayBuckets.get(dayNum)!;
    result.push({
      dayNumber: dayNum,
      dayTitle: bucket.dayTitle || `Day ${dayNum}`,
      dayDate: bucket.dayDate,
      dayWeather: bucket.dayWeather,
      locations: bucket.items,
      totalStops: bucket.items.length,
    });
  }

  return result;
}

const groupLocationsByDayAndTime = groupLocationsByDay;

export type TripMapRenderProps = {
  locations: TripLocation[];
  selectedLocation: TripLocation | null;
  onSelectLocation: (location: TripLocation) => void;
};

export type TripPlanningPageProps = {
  locations?: TripLocation[] | null;
  isLoading?: boolean;
  error?: string | null;
  tripTitle?: string | null;
  saveStatus?: string | null;
  onBack?: () => void;
  onRetryLocations?: () => void;
  onAddStop?: () => void;
  onEditLocation?: (location: TripLocation) => void;
  onShare?: () => void;
  onViewCalendar?: () => void;
  onLocationsChange?: (locations: TripLocation[]) => void;
  loadSuggestions?: (location: TripLocation) => Promise<SwapSuggestion[] | null | undefined>;
  onSwapLocation?: (
    location: TripLocation,
    suggestion: SwapSuggestion
  ) => Promise<TripLocation | null | undefined> | TripLocation | null | undefined;
  additionalSuggestions?: SwapSuggestion[] | null;
  onAddSuggestedStop?: (stop: SwapSuggestion) => void;
  renderMap?: (props: TripMapRenderProps) => ReactNode;
  tripType?: "destination" | "road_trip" | string | null;
};

const DEFAULT_SAMPLE_LOCATIONS: TripLocation[] = [
  {
    id: "stop-1",
    placeId: "ChIJ7cv00DwsDogRAMDACa2m4K8",
    place_id: "ChIJ7cv00DwsDogRAMDACa2m4K8",
    name: "Millennium Park & Cloud Gate",
    formattedAddress: "201 E Randolph St, Chicago, IL 60602, USA",
    formatted_address: "201 E Randolph St, Chicago, IL 60602, USA",
    latitude: 41.8826,
    longitude: -87.6226,
    geometry: {
      location: {
        lat: 41.8826,
        lng: -87.6226,
      },
    },
    rating: 4.8,
    userRatingsTotal: 34200,
    types: ["park", "tourist_attraction", "point_of_interest"],
    imageUrl:
      "https://images.unsplash.com/photo-1494522855154-9297ac14b55f?auto=format&fit=crop&w=400&q=80",
    description:
      "Iconic public park featuring Anish Kapoor's Cloud Gate sculpture ('The Bean'), Lurie Garden, and Crown Fountain.",
    nights: null,
    type: "Landmark & Park",
    status: "09:00 - 11:30",
    dayNumber: 1,
    dayTitle: "Day 1 · Chicago Kickoff",
    dayDate: "Mon, Nov 2",
    startTime: "09:00",
    endTime: "11:30",
    timeWindow: "09:00 AM – 11:30 AM",
    timeSlot: "Morning Sightseeing",
    suggestions: [
      {
        id: "swap-1a",
        placeId: "ChIJISrkVfcaBYgR5ZpZ9d_452A",
        place_id: "ChIJISrkVfcaBYgR5ZpZ9d_452A",
        name: "Navy Pier",
        formattedAddress: "600 E Grand Ave, Chicago, IL 60611, USA",
        formatted_address: "600 E Grand Ave, Chicago, IL 60611, USA",
        latitude: 41.8917,
        longitude: -87.6043,
        geometry: {
          location: {
            lat: 41.8917,
            lng: -87.6043,
          },
        },
        rating: 4.6,
        userRatingsTotal: 12400,
        types: ["tourist_attraction", "point_of_interest"],
        imageUrl:
          "https://images.unsplash.com/photo-1598971861713-54ad16a7e72e?auto=format&fit=crop&w=400&q=80",
        description: "Lakeside destination featuring the Centennial Wheel, boat tours, and lakefront skyline views.",
        travelTime: "10m away",
        matchLabel: "Lakefront Alternative",
        timeWindow: "09:00 AM – 11:30 AM",
        timeSlot: "Morning Alternative",
      },
    ],
  },
  {
    id: "stop-2",
    placeId: "ChIJ_38r24TiTa4gR-99T9d_452C",
    place_id: "ChIJ_38r24TiTa4gR-99T9d_452C",
    name: "Art Institute of Chicago",
    formattedAddress: "111 S Michigan Ave, Chicago, IL 60603, USA",
    formatted_address: "111 S Michigan Ave, Chicago, IL 60603, USA",
    latitude: 41.8796,
    longitude: -87.6237,
    geometry: {
      location: {
        lat: 41.8796,
        lng: -87.6237,
      },
    },
    rating: 4.9,
    userRatingsTotal: 28500,
    types: ["museum", "art_gallery", "point_of_interest"],
    imageUrl:
      "https://images.unsplash.com/photo-1572978393527-32111d428784?auto=format&fit=crop&w=400&q=80",
    description:
      "World-renowned encyclopedic art museum home to Impressionist masterpieces, American Gothic, and modern wings.",
    nights: null,
    type: "Museum & Arts",
    status: "13:00 - 16:00",
    dayNumber: 1,
    dayTitle: "Day 1 · Chicago Kickoff",
    dayDate: "Mon, Nov 2",
    startTime: "13:00",
    endTime: "16:00",
    timeWindow: "01:00 PM – 04:00 PM",
    timeSlot: "Afternoon Arts & Culture",
    suggestions: [
      {
        id: "swap-2a",
        placeId: "ChIJ49_v0DwsDogRAMDACa2m4K9",
        place_id: "ChIJ49_v0DwsDogRAMDACa2m4K9",
        name: "Field Museum of Natural History",
        formattedAddress: "1400 S Lake Shore Dr, Chicago, IL 60605, USA",
        formatted_address: "1400 S Lake Shore Dr, Chicago, IL 60605, USA",
        latitude: 41.8663,
        longitude: -87.617,
        geometry: {
          location: {
            lat: 41.8663,
            lng: -87.617,
          },
        },
        rating: 4.7,
        userRatingsTotal: 19800,
        types: ["museum", "point_of_interest"],
        imageUrl:
          "https://images.unsplash.com/photo-1534438327276-14e5300c3a48?auto=format&fit=crop&w=400&q=80",
        description: "World-class natural history exhibits, prehistoric dinosaurs, and ancient civilization collections.",
        travelTime: "12m away",
        matchLabel: "Museum Alternative",
        timeWindow: "01:00 PM – 04:00 PM",
      },
    ],
  },
  {
    id: "stop-3",
    placeId: "ChIJ_49v0DwsDogRAMDACa2m4K0",
    place_id: "ChIJ_49v0DwsDogRAMDACa2m4K0",
    name: "Chicago Riverwalk & Deep Dish",
    formattedAddress: "Chicago Riverwalk, Chicago, IL 60601, USA",
    formatted_address: "Chicago Riverwalk, Chicago, IL 60601, USA",
    latitude: 41.8869,
    longitude: -87.6258,
    geometry: {
      location: {
        lat: 41.8869,
        lng: -87.6258,
      },
    },
    rating: 4.7,
    userRatingsTotal: 15400,
    types: ["restaurant", "tourist_attraction", "point_of_interest"],
    imageUrl:
      "https://images.unsplash.com/photo-1513694203232-719a280e022f?auto=format&fit=crop&w=400&q=80",
    description:
      "Scenic pedestrian waterfront promenade lined with restaurants, lively outdoor bars, and famous architectural boat cruises.",
    nights: 1,
    type: "Dining & Nightlife",
    status: "18:30 - 21:00",
    dayNumber: 1,
    dayTitle: "Day 1 · Chicago Kickoff",
    dayDate: "Mon, Nov 2",
    startTime: "18:30",
    endTime: "21:00",
    timeWindow: "06:30 PM – 09:00 PM",
    timeSlot: "Evening Culinary & Stroll",
    suggestions: [],
  },
  {
    id: "stop-4",
    placeId: "ChIJb_5V0U4BD4gR2m3P4ePZ4eC",
    place_id: "ChIJb_5V0U4BD4gR2m3P4ePZ4eC",
    name: "Indiana Dunes National Park",
    formattedAddress: "1215 N State Road 49, Porter, IN 46304, USA",
    formatted_address: "1215 N State Road 49, Porter, IN 46304, USA",
    latitude: 41.6533,
    longitude: -87.0524,
    geometry: {
      location: {
        lat: 41.6533,
        lng: -87.0524,
      },
    },
    rating: 4.7,
    userRatingsTotal: 11200,
    types: ["national_park", "natural_feature"],
    imageUrl:
      "https://images.unsplash.com/photo-1507525428034-b723cf961d3e?auto=format&fit=crop&w=400&q=80",
    description:
      "Rugged sand dunes towering 200 feet above southern Lake Michigan with diverse wetland trails and beach vistas.",
    nights: null,
    type: "National Park",
    status: "10:00 - 12:30",
    dayNumber: 2,
    dayTitle: "Day 2 · Lake Michigan to Crossroads",
    dayDate: "Tue, Nov 3",
    startTime: "10:00",
    endTime: "12:30",
    timeWindow: "10:00 AM – 12:30 PM",
    timeSlot: "Morning Highway Detour",
    suggestions: [],
  },
  {
    id: "stop-5",
    placeId: "ChIJa9tNsAO1EmsRdpLZfqIY0kh",
    place_id: "ChIJa9tNsAO1EmsRdpLZfqIY0kh",
    name: "Indianapolis Monument Circle & Canal",
    formattedAddress: "1 Monument Cir, Indianapolis, IN 46204, USA",
    formatted_address: "1 Monument Cir, Indianapolis, IN 46204, USA",
    latitude: 39.7684,
    longitude: -86.1581,
    geometry: {
      location: {
        lat: 39.7684,
        lng: -86.1581,
      },
    },
    rating: 4.6,
    userRatingsTotal: 18900,
    types: ["locality", "political", "point_of_interest"],
    imageUrl:
      "https://images.unsplash.com/photo-1588668214407-6ea9a6d8c272?auto=format&fit=crop&w=400&q=80",
    description:
      "The Crossroads of America. Visit White River State Park, the Soldiers and Sailors Monument, and vibrant downtown canal walk.",
    nights: 1,
    type: "City Stopover",
    status: "15:30 - 19:00",
    dayNumber: 2,
    dayTitle: "Day 2 · Lake Michigan to Crossroads",
    dayDate: "Tue, Nov 3",
    startTime: "15:30",
    endTime: "19:00",
    timeWindow: "03:30 PM – 07:00 PM",
    timeSlot: "Afternoon City Check-In",
    suggestions: [
      {
        id: "swap-5a",
        placeId: "ChIJ_d9tNsAO1EmsRdpLZfqIY0k",
        place_id: "ChIJ_d9tNsAO1EmsRdpLZfqIY0k",
        name: "Bloomington & Indiana University",
        formattedAddress: "Bloomington, IN, USA",
        formatted_address: "Bloomington, IN, USA",
        latitude: 39.1653,
        longitude: -86.5264,
        geometry: {
          location: {
            lat: 39.1653,
            lng: -86.5264,
          },
        },
        rating: 4.7,
        userRatingsTotal: 6700,
        types: ["locality", "political"],
        imageUrl:
          "https://images.unsplash.com/photo-1541339907198-e08756dedf3f?auto=format&fit=crop&w=400&q=80",
        description: "Vibrant college town with historic limestone trails and global cuisine on 4th Street.",
        travelTime: "50m south",
        matchLabel: "College Town Alternative",
        timeWindow: "03:30 PM – 07:00 PM",
      },
    ],
  },
  {
    id: "stop-6",
    placeId: "ChIJwX12z58KDogR8u4w9ePZ4eZ",
    place_id: "ChIJwX12z58KDogR8u4w9ePZ4eZ",
    name: "Brown County State Park & Bluffs",
    formattedAddress: "Nashville, IN 47448, USA",
    formatted_address: "Nashville, IN 47448, USA",
    latitude: 39.1628,
    longitude: -86.2239,
    geometry: {
      location: {
        lat: 39.1628,
        lng: -86.2239,
      },
    },
    rating: 4.7,
    userRatingsTotal: 8200,
    types: ["park", "natural_feature"],
    imageUrl:
      "https://images.unsplash.com/photo-1448375240586-882707db888b?auto=format&fit=crop&w=400&q=80",
    description:
      "The 'Little Smokies' of Indiana. Rolling forested hills, scenic canyon overlooks, and historic wooden covered bridges.",
    nights: null,
    type: "Scenic Park",
    status: "09:30 - 12:00",
    dayNumber: 3,
    dayTitle: "Day 3 · Hoosier Hills to Derby City",
    dayDate: "Wed, Nov 4",
    startTime: "09:30",
    endTime: "12:00",
    timeWindow: "09:30 AM – 12:00 PM",
    timeSlot: "Morning Scenic Detour",
    suggestions: [],
  },
  {
    id: "stop-7",
    placeId: "ChIJQ8r24TiTa4gR-99T9d_452A",
    place_id: "ChIJQ8r24TiTa4gR-99T9d_452A",
    name: "Louisville Slugger Museum & Waterfront",
    formattedAddress: "800 W Main St, Louisville, KY 40202, USA",
    formatted_address: "800 W Main St, Louisville, KY 40202, USA",
    latitude: 38.2571,
    longitude: -85.7634,
    geometry: {
      location: {
        lat: 38.2571,
        lng: -85.7634,
      },
    },
    rating: 4.7,
    userRatingsTotal: 14200,
    types: ["museum", "tourist_attraction", "point_of_interest"],
    imageUrl:
      "https://images.unsplash.com/photo-1579783900882-c0d3dad7b119?auto=format&fit=crop&w=400&q=80",
    description:
      "Home of the Kentucky Derby, the world's biggest baseball bat, historic Whiskey Row, and Ohio River waterfront parks.",
    nights: 2,
    type: "Heritage & Culture",
    status: "14:30 - 17:30",
    dayNumber: 3,
    dayTitle: "Day 3 · Hoosier Hills to Derby City",
    dayDate: "Wed, Nov 4",
    startTime: "14:30",
    endTime: "17:30",
    timeWindow: "02:30 PM – 05:30 PM",
    timeSlot: "Afternoon Heritage Tour",
    suggestions: [
      {
        id: "swap-7a",
        placeId: "ChIJ38r24TiTa4gR-99T9d_452B",
        place_id: "ChIJ38r24TiTa4gR-99T9d_452B",
        name: "Lexington Bourbon & Horse Country",
        formattedAddress: "Lexington, KY, USA",
        formatted_address: "Lexington, KY, USA",
        latitude: 38.0406,
        longitude: -84.5037,
        geometry: {
          location: {
            lat: 38.0406,
            lng: -84.5037,
          },
        },
        rating: 4.6,
        userRatingsTotal: 11300,
        types: ["locality", "political"],
        imageUrl:
          "https://images.unsplash.com/photo-1534438327276-14e5300c3a48?auto=format&fit=crop&w=400&q=80",
        description: "Horse capital of the world with scenic rolling hills and distillery tours.",
        travelTime: "1h 15m away",
        matchLabel: "Scenic Countryside",
        timeWindow: "02:30 PM – 05:30 PM",
      },
    ],
  },
];

const DEFAULT_ADDITIONAL_STOPS: SwapSuggestion[] = [
  {
    id: "add-1",
    placeId: "ChIJn1L6-5cKD4gR5q1M_aPZ4eY",
    place_id: "ChIJn1L6-5cKD4gR5q1M_aPZ4eY",
    name: "Starved Rock State Park, IL",
    formattedAddress: "Oglesby, IL 61348, USA",
    formatted_address: "Oglesby, IL 61348, USA",
    latitude: 41.3211,
    longitude: -88.9934,
    geometry: {
      location: { lat: 41.3211, lng: -88.9934 },
    },
    rating: 4.8,
    userRatingsTotal: 14500,
    types: ["park", "natural_feature", "point_of_interest"],
    imageUrl:
      "https://images.unsplash.com/photo-1506744038136-46273834b3fb?auto=format&fit=crop&w=400&q=80",
    description:
      "Dramatic St. Peter sandstone canyons, seasonal waterfalls, and bluff trails overlooking the Illinois River.",
    travelTime: "+30m detour",
    matchLabel: "Scenic Detour",
  },
  {
    id: "add-2",
    placeId: "ChIJwX12z58KDogR8u4w9ePZ4eZ",
    place_id: "ChIJwX12z58KDogR8u4w9ePZ4eZ",
    name: "Brown County State Park, IN",
    formattedAddress: "Nashville, IN 47448, USA",
    formatted_address: "Nashville, IN 47448, USA",
    latitude: 39.1628,
    longitude: -86.2239,
    geometry: {
      location: { lat: 39.1628, lng: -86.2239 },
    },
    rating: 4.7,
    userRatingsTotal: 8200,
    types: ["park", "natural_feature"],
    imageUrl:
      "https://images.unsplash.com/photo-1448375240586-882707db888b?auto=format&fit=crop&w=400&q=80",
    description:
      "Rugged scenic hills, expansive forest vistas, and historic covered bridges near artsy Nashville, Indiana.",
    travelTime: "+20m from route",
    matchLabel: "State Park",
  },
  {
    id: "add-3",
    placeId: "ChIJ3bL1u2kKDogRq2vW5ePZ4eA",
    place_id: "ChIJ3bL1u2kKDogRq2vW5ePZ4eA",
    name: "Columbus Architecture Tour, IN",
    formattedAddress: "Columbus, IN 47201, USA",
    formatted_address: "Columbus, IN 47201, USA",
    latitude: 39.2014,
    longitude: -85.9214,
    geometry: {
      location: { lat: 39.2014, lng: -85.9214 },
    },
    rating: 4.6,
    userRatingsTotal: 4300,
    types: ["tourist_attraction", "point_of_interest"],
    imageUrl:
      "https://images.unsplash.com/photo-1513694203232-719a280e022f?auto=format&fit=crop&w=400&q=80",
    description:
      "An architectural mecca featuring modern landmarks by I.M. Pei, Saarinen, and world-class public sculptures.",
    travelTime: "+15m along I-65",
    matchLabel: "Arts & Architecture",
  },
  {
    id: "add-4",
    placeId: "ChIJx0T3e91dDogR1m4q7ePZ4eB",
    place_id: "ChIJx0T3e91dDogR1m4q7ePZ4eB",
    name: "Mammoth Cave National Park, KY",
    formattedAddress: "Mammoth Cave, KY 42259, USA",
    formatted_address: "Mammoth Cave, KY 42259, USA",
    latitude: 37.187,
    longitude: -86.1005,
    geometry: {
      location: { lat: 37.187, lng: -86.1005 },
    },
    rating: 4.8,
    userRatingsTotal: 19800,
    types: ["national_park", "natural_feature"],
    imageUrl:
      "https://images.unsplash.com/photo-1518709268805-4e9042af9f23?auto=format&fit=crop&w=400&q=80",
    description:
      "The world's longest known cave system with vast subterranean limestone chambers, underground rivers, and hiking.",
    travelTime: "1h south of Louisville",
    matchLabel: "National Park",
  },
  {
    id: "add-5",
    placeId: "ChIJb_5V0U4BD4gR2m3P4ePZ4eC",
    place_id: "ChIJb_5V0U4BD4gR2m3P4ePZ4eC",
    name: "Indiana Dunes National Park, IN",
    formattedAddress: "Porter, IN 46304, USA",
    formatted_address: "Porter, IN 46304, USA",
    latitude: 41.6533,
    longitude: -87.0524,
    geometry: {
      location: { lat: 41.6533, lng: -87.0524 },
    },
    rating: 4.7,
    userRatingsTotal: 11200,
    types: ["national_park", "natural_feature"],
    imageUrl:
      "https://images.unsplash.com/photo-1507525428034-b723cf961d3e?auto=format&fit=crop&w=400&q=80",
    description:
      "Rugged dunes rising nearly 200 feet above Lake Michigan with diverse wetlands, quiet beaches, and hiking trails.",
    travelTime: "+25m along I-94",
    matchLabel: "Lakefront Park",
  },
  {
    id: "add-6",
    placeId: "ChIJ_3L2d10LDogR4t5X7ePZ4eD",
    place_id: "ChIJ_3L2d10LDogR4t5X7ePZ4eD",
    name: "Garden of the Gods, IL",
    formattedAddress: "Herod, IL 62947, USA",
    formatted_address: "Herod, IL 62947, USA",
    latitude: 37.6042,
    longitude: -88.3847,
    geometry: {
      location: { lat: 37.6042, lng: -88.3847 },
    },
    rating: 4.9,
    userRatingsTotal: 7800,
    types: ["park", "natural_feature", "tourist_attraction"],
    imageUrl:
      "https://images.unsplash.com/photo-1464822759023-fed622ff2c3b?auto=format&fit=crop&w=400&q=80",
    description:
      "Spectacular dramatic sandstone rock formations and panoramic cliff-top views of Shawnee National Forest.",
    travelTime: "1h 45m detour",
    matchLabel: "Scenic Bluffs",
  },
];

function TripPlanningContent({
  locations: incomingLocations,
  isLoading = false,
  error = null,
  tripTitle = "Midwest Scenic Road Trip",
  saveStatus = "Saved to cloud",
  onBack,
  onRetryLocations,
  onAddStop,
  onEditLocation,
  onShare,
  onViewCalendar,
  onLocationsChange,
  loadSuggestions,
  onSwapLocation,
  additionalSuggestions: incomingAdditionalSuggestions,
  onAddSuggestedStop,
  renderMap,
  tripType: incomingTripType = "road_trip",
}: TripPlanningPageProps = {}) {
  const router = useRouter();
  const searchParams = useSearchParams();
  const tripId = searchParams.get("id");

  // If no incoming locations are passed via props (default Next.js page visit), use sample stops
  const [locations, setLocations] = useState<TripLocation[]>(
    incomingLocations ?? DEFAULT_SAMPLE_LOCATIONS
  );
  const [additionalStops, setAdditionalStops] = useState<SwapSuggestion[]>(
    incomingAdditionalSuggestions ?? DEFAULT_ADDITIONAL_STOPS
  );
  const [currentTripTitle, setCurrentTripTitle] = useState<string>(
    tripTitle ?? "Midwest Scenic Road Trip"
  );
  const [tripType, setTripType] = useState<string>(incomingTripType ?? "road_trip");
  const [currentSaveStatus, setCurrentSaveStatus] = useState<string>(
    saveStatus ?? "Saved to cloud"
  );
  const [pageLoading, setPageLoading] = useState<boolean>(false);
  const [pageError, setPageError] = useState<string | null>(null);

  const [isAddStopsOpen, setIsAddStopsOpen] = useState(true);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [showDetails, setShowDetails] = useState(false);
  const [suggestions, setSuggestions] = useState<SwapSuggestion[]>([]);
  const [suggestionsLoading, setSuggestionsLoading] = useState(false);
  const [suggestionsError, setSuggestionsError] = useState<string | null>(null);
  const [swappingId, setSwappingId] = useState<string | null>(null);
  const [notice, setNotice] = useState("");
  const [routeData, setRouteData] = useState<TripRouteResult | null>(null);
  const [loadedTrip, setLoadedTrip] = useState<TripResponse | null>(() => {
    if (typeof window === "undefined") return null;
    try {
      const stored = JSON.parse(localStorage.getItem("waypoint_trips") || "[]");
      if (stored.length > 0) {
        const latest = stored[0];
        return {
          id: latest.id || "draft",
          name: latest.name || "My Trip",
          tripType: latest.type || "road_trip",
          startDate: latest.departureDate || "",
          endDate: latest.returnDate || "",
          isRoundTrip: latest.isRoundTrip || false,
          visibility: "private",
          destinationSummary: latest.destination || "",
          additionalStops: latest.additionalStops || [],
          stopsAlongWay: latest.stopsAlongWay || [],
          startingCity: latest.startingCity,
          primaryDestination: latest.primaryDestination,
          preferences: {
            preferredAirline: latest.preferredAirline,
            dailyDrivingDistance: latest.dailyDrivingDistance ? parseFloat(latest.dailyDrivingDistance) : undefined,
          },
          tripMembers: {},
          createdAt: latest.createdAt || new Date().toISOString(),
          updatedAt: new Date().toISOString(),
          shareLink: null,
          packingList: [],
        };
      }
    } catch {
      // ignore storage errors
    }
    return null;
  });

  const activeLoading = isLoading || pageLoading;
  const activeError = error || pageError;

  // Load real trip and recommendation plan dynamically if ?id=tripId is in URL
  useEffect(() => {
    if (!tripId) return;

    let isMounted = true;
    async function loadTripAndPlan() {
      setPageLoading(true);
      setPageError(null);

      try {
        let token: string | undefined = undefined;
        try {
          if (auth.currentUser) {
            token = await auth.currentUser.getIdToken();
          }
        } catch {
          // guest or unauthenticated
        }

        const trip = await getTrip(tripId!, token);
        if (!isMounted) return;

        setLoadedTrip(trip);
        if (trip?.name) {
          setCurrentTripTitle(trip.name);
        }
        if (trip?.tripType) {
          setTripType(trip.tripType);
        }

        let plan = await getTripPlan(tripId!, token);
        if (!isMounted) return;

        // If not generated or empty, trigger on-demand generation
        if (
          plan.status === "not_generated" ||
          !plan.days ||
          plan.days.length === 0
        ) {
          try {
            await generateTripPlan(tripId!, undefined, token);
            plan = await getTripPlan(tripId!, token);
          } catch (genErr) {
            console.warn("Could not generate on-demand recommendations:", genErr);
          }
        }

        if (!isMounted) return;

        const adapted = adaptPlanToTripLocations(plan, trip);
        if (adapted.locations.length > 0) {
          setLocations(adapted.locations);
          onLocationsChange?.(adapted.locations);
        }
        if (adapted.additionalStops.length > 0) {
          setAdditionalStops(adapted.additionalStops);
        }

        // Fetch route calculated by backend via Google Routes API
        try {
          const route = await getTripRoute(tripId!, token);
          if (isMounted && route) {
            setRouteData(route);
          }
        } catch (routeErr) {
          console.warn("Could not fetch route from backend for trip:", routeErr);
        }

        setCurrentSaveStatus("Saved to cloud");
      } catch (err: unknown) {
        if (!isMounted) return;
        console.error("Error loading trip data:", err);
        setPageError(
          err instanceof Error
            ? err.message
            : "Failed to load itinerary. Showing baseline preview."
        );
      } finally {
        if (isMounted) {
          setPageLoading(false);
        }
      }
    }

    loadTripAndPlan();

    return () => {
      isMounted = false;
    };
  }, [tripId, onLocationsChange]);

  const selectedLocation =
    locations.find((location) => location.id === selectedId) ?? null;
  const selectedIndex = selectedLocation
    ? locations.findIndex((location) => location.id === selectedLocation.id)
    : -1;

  const [prevIncoming, setPrevIncoming] = useState(incomingLocations);
  if (incomingLocations !== prevIncoming) {
    setPrevIncoming(incomingLocations);
    if (incomingLocations) {
      setLocations(incomingLocations);
      setSelectedId((current) =>
        current && incomingLocations.some((location) => location.id === current)
          ? current
          : null
      );
      if (!incomingLocations.length) setShowDetails(false);
    }
  }

  // Safe fallback handlers for Next.js standalone page execution
  const handleBack = onBack ?? (() => router.push("/"));

  const handleShare =
    onShare ??
    (() => {
      if (typeof window !== "undefined" && navigator.clipboard) {
        navigator.clipboard.writeText(window.location.href);
        setNotice("Trip link copied to clipboard!");
        window.setTimeout(() => setNotice(""), 2800);
      }
    });

  const handleViewCalendar =
    onViewCalendar ??
    (() => {
      router.push("/trips");
    });

  const dayGroups = React.useMemo(() => groupLocationsByDayAndTime(locations), [locations]);

  const handleAddStop =
    onAddStop ??
    (() => {
      const newStopNumber = locations.length + 1;
      const lastStop = locations[locations.length - 1];
      const nextDay = lastStop?.dayNumber ? lastStop.dayNumber + 1 : 1;
      const newStop: TripLocation = {
        id: `stop-${Date.now()}`,
        name: `Stop ${newStopNumber}`,
        description: "New stop added. Search Google Places to select an attraction or city.",
        nights: 1,
        type: "Stopover",
        status: "Planning",
        dayNumber: nextDay,
        dayTitle: `Day ${nextDay} · New Stop`,
        timeWindow: "09:00 AM – 12:00 PM",
        timeSlot: "Morning Stop",
        suggestions: [],
      };
      const next = [...locations, newStop];
      setLocations(next);
      onLocationsChange?.(next);
      selectLocation(newStop);
      setNotice(`Added Stop ${newStopNumber} to your route.`);
      window.setTimeout(() => setNotice(""), 2800);
    });

  const handleEditLocation =
    onEditLocation ??
    ((location: TripLocation) => {
      setNotice(`Editing details for ${location.name} (API modal coming soon)`);
      window.setTimeout(() => setNotice(""), 2800);
    });

  async function selectLocation(location: TripLocation) {
    setSelectedId(location.id);
    setShowDetails(true);
    setSuggestions(location.suggestions ?? []);
    setSuggestionsError(null);

    if (!loadSuggestions) return;
    setSuggestionsLoading(true);
    try {
      const result = await loadSuggestions(location);
      setSuggestions(result ?? []);
    } catch {
      setSuggestions([]);
      setSuggestionsError("Suggested alternatives could not be loaded.");
    } finally {
      setSuggestionsLoading(false);
    }
  }

  async function replaceLocation(suggestion: SwapSuggestion) {
    if (!selectedLocation || swappingId) return;
    setSwappingId(suggestion.id);
    try {
      const apiLocation = await onSwapLocation?.(selectedLocation, suggestion);
      const replacement: TripLocation = apiLocation ?? {
        id: suggestion.id,
        placeId: suggestion.placeId || suggestion.place_id,
        place_id: suggestion.place_id || suggestion.placeId,
        name: suggestion.name,
        formattedAddress: suggestion.formattedAddress || suggestion.formatted_address,
        formatted_address: suggestion.formatted_address || suggestion.formattedAddress,
        latitude: suggestion.latitude,
        longitude: suggestion.longitude,
        geometry:
          suggestion.geometry ??
          (suggestion.latitude != null && suggestion.longitude != null
            ? { location: { lat: suggestion.latitude, lng: suggestion.longitude } }
            : null),
        imageUrl: suggestion.imageUrl,
        description: suggestion.description,
        nights: selectedLocation.nights,
        type: selectedLocation.type,
        types: suggestion.types ?? selectedLocation.types,
        status: selectedLocation.status,
        rating: suggestion.rating,
        userRatingsTotal: suggestion.userRatingsTotal,
        dayNumber: selectedLocation.dayNumber,
        dayTitle: selectedLocation.dayTitle,
        dayDate: selectedLocation.dayDate,
        startTime: suggestion.startTime ?? selectedLocation.startTime,
        endTime: suggestion.endTime ?? selectedLocation.endTime,
        timeWindow: suggestion.timeWindow ?? selectedLocation.timeWindow,
        timeSlot: suggestion.timeSlot ?? selectedLocation.timeSlot,
        suggestions: [],
      };
      const nextLocations = locations.map((location) =>
        location.id === selectedLocation.id ? replacement : location
      );
      setLocations(nextLocations);
      onLocationsChange?.(nextLocations);
      setSelectedId(null);
      setShowDetails(false);
      setNotice(`${replacement.name} replaced your selected stop.`);
      window.setTimeout(() => setNotice(""), 2800);
    } catch {
      setSuggestionsError("This stop could not be replaced. Please try again.");
    } finally {
      setSwappingId(null);
    }
  }

  function handleAddSuggestedStop(suggestion: SwapSuggestion) {
    // Prevent duplicate stops
    const alreadyAdded = locations.some(
      (loc) =>
        (loc.placeId && loc.placeId === suggestion.placeId) ||
        loc.name.toLowerCase() === suggestion.name.toLowerCase()
    );
    if (alreadyAdded) {
      setNotice(`${suggestion.name} is already in your itinerary.`);
      window.setTimeout(() => setNotice(""), 2800);
      return;
    }

    const lastStop = locations[locations.length - 1];
    const newDay = lastStop?.dayNumber ? lastStop.dayNumber : 1;
    const newStop: TripLocation = {
      id: `stop-add-${Date.now()}`,
      placeId: suggestion.placeId || suggestion.place_id,
      place_id: suggestion.place_id || suggestion.placeId,
      name: suggestion.name,
      formattedAddress: suggestion.formattedAddress || suggestion.formatted_address,
      formatted_address: suggestion.formatted_address || suggestion.formattedAddress,
      latitude: suggestion.latitude,
      longitude: suggestion.longitude,
      geometry:
        suggestion.geometry ??
        (suggestion.latitude != null && suggestion.longitude != null
          ? { location: { lat: suggestion.latitude, lng: suggestion.longitude } }
          : null),
      imageUrl: suggestion.imageUrl,
      description: suggestion.description,
      nights: 1,
      type: suggestion.matchLabel || "Attraction",
      types: suggestion.types,
      status: "Planning",
      rating: suggestion.rating,
      userRatingsTotal: suggestion.userRatingsTotal,
      dayNumber: newDay,
      dayTitle: lastStop?.dayTitle || `Day ${newDay}`,
      dayDate: lastStop?.dayDate,
      timeWindow: suggestion.timeWindow || "+1h 30m visit",
      timeSlot: suggestion.timeSlot || suggestion.matchLabel || "Suggested Detour",
      suggestions: [],
    };

    const nextLocations = [...locations, newStop];
    setLocations(nextLocations);
    onLocationsChange?.(nextLocations);
    onAddSuggestedStop?.(suggestion);
    setNotice(`Added ${suggestion.name} as Stop ${nextLocations.length}.`);
    window.setTimeout(() => setNotice(""), 2800);
  }

  return (
    <div className="h-screen min-h-screen bg-ground font-body text-ink flex flex-col overflow-hidden">
      {/* Top Navigation Header */}
      <header className="h-16 shrink-0 border-b border-border bg-panel flex items-center px-4 md:px-6 gap-4 z-20">
        <button
          onClick={handleBack}
          className="flex items-center gap-2 text-sm text-muted hover:text-ink transition-colors cursor-pointer bg-transparent border-0 p-0"
          aria-label="Back to home"
        >
          <svg
            width="16"
            height="16"
            viewBox="0 0 16 16"
            fill="none"
            stroke="currentColor"
            strokeWidth="1.5"
          >
            <path d="M13 8H3M7 4 3 8l4 4" />
          </svg>
          <span className="hidden sm:inline">Back</span>
        </button>

        <div className="h-5 w-px bg-border" />

        <div className="flex items-center gap-2.5 min-w-0">
          <div className="w-8 h-8 rounded bg-amber flex items-center justify-center shrink-0 text-white">
            <svg width="15" height="15" viewBox="0 0 16 16" fill="none">
              <circle cx="8" cy="6" r="3" fill="currentColor" />
              <path d="M8 9C5 12 3 14 3 14l5-3 5 3s-2-2-5-5Z" fill="currentColor" />
            </svg>
          </div>
          <div className="min-w-0">
            <p className="font-display font-semibold leading-none truncate">
              {currentTripTitle || "Waypoint"}
            </p>
            <p className="text-xs text-muted mt-1 truncate">Trip planning workspace</p>
          </div>
        </div>

        <div className="ml-auto hidden md:flex items-center gap-2 text-xs text-muted">
          {!activeLoading && (
            <span className="rounded-full bg-surface px-3 py-1.5 font-medium">
              {locations.length} {locations.length === 1 ? "stop" : "stops"}
            </span>
          )}
          {currentSaveStatus && (
            <span className="rounded-full bg-amber/10 text-amber font-medium px-3 py-1.5">
              {currentSaveStatus}
            </span>
          )}
        </div>

        <button
          onClick={handleShare}
          className="ml-auto md:ml-2 rounded border border-border bg-panel px-3 py-1.5 text-sm text-muted hover:border-amber hover:text-ink transition-colors cursor-pointer"
        >
          Share
        </button>
        <UserMenu usernameClassName="hidden sm:inline text-xs text-muted" buttonClassName="rounded border border-border bg-panel px-3 py-1.5 text-sm text-muted hover:border-amber hover:text-ink transition-colors cursor-pointer" />
      </header>

      {/* Main Workspace */}
      <main className="flex-1 min-h-0 flex flex-col lg:flex-row">
        {/* Left Stops & Suggestions Sidebar */}
        <aside className="order-2 lg:order-1 w-full lg:w-96 h-1/2 lg:h-full shrink-0 bg-panel border-t lg:border-t-0 lg:border-r border-border flex flex-col z-10">
          <div className="px-5 pt-5 border-b border-border shrink-0">
            <div className="flex items-start justify-between gap-4 mb-4">
              <div className="min-w-0">
                <p className="text-xs uppercase tracking-widest text-amber font-semibold mb-1">
                  Planning Workspace
                </p>
                <h1 className="font-display text-2xl font-bold leading-tight truncate">
                  {showDetails && selectedLocation
                    ? selectedLocation.name
                    : "Shape your route"}
                </h1>
                <p className="text-sm text-muted mt-1">
                  {showDetails
                    ? "Stop details and alternative swap recommendations."
                    : "Select a stop to view details or swap alternatives."}
                </p>
              </div>
            </div>

            {showDetails && (
              <button
                onClick={() => setShowDetails(false)}
                className="mb-4 flex items-center gap-2 text-xs font-semibold text-muted hover:text-ink bg-transparent border-0 p-0 cursor-pointer transition-colors"
              >
                <svg
                  width="14"
                  height="14"
                  viewBox="0 0 16 16"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="1.5"
                >
                  <path d="M13 8H3M7 4 3 8l4 4" />
                </svg>
                Back to all {locations.length} stops
              </button>
            )}
          </div>

          {notice && (
            <div
              className="mx-5 mt-4 rounded border border-amber/30 bg-amber/10 px-3 py-2 text-sm text-amber font-medium"
              role="status"
            >
              {notice}
            </div>
          )}

          <div className="flex-1 min-h-0 overflow-y-auto px-5 py-4">
            {activeLoading ? (
              <div className="space-y-3" aria-label="Loading trip locations">
                {[0, 1, 2].map((item) => (
                  <div key={item} className="h-28 rounded-md bg-surface animate-pulse" />
                ))}
              </div>
            ) : activeError ? (
              <div className="rounded-md border border-border bg-surface p-5 text-center">
                <p className="text-sm font-semibold">Trip locations could not be loaded</p>
                <p className="text-xs text-muted mt-2">{activeError}</p>
                {onRetryLocations && (
                  <button
                    onClick={onRetryLocations}
                    className="mt-4 rounded bg-amber px-3 py-2 text-xs font-semibold text-white border-0 cursor-pointer"
                  >
                    Try again
                  </button>
                )}
              </div>
            ) : !showDetails ? (
              <div className="space-y-4">
                <div className="flex items-center justify-between mb-1">
                  <p className="text-xs text-muted">
                    {locations.length
                      ? "Select a stop tile to view details and alternatives."
                      : "No stops have been added yet."}
                  </p>
                  <button
                    onClick={handleAddStop}
                    className="text-xs font-semibold text-amber bg-transparent border-0 p-0 cursor-pointer hover:underline"
                  >
                    + Add stop
                  </button>
                </div>

                {dayGroups.map((dayGroup) => (
                  <section
                    key={`day-${dayGroup.dayNumber}`}
                    className="rounded-xl border border-border/70 bg-surface/30 p-2 space-y-3"
                  >
                    {/* Header for each day of the trip */}
                    <div className="sticky top-0 z-10 bg-panel/95 backdrop-blur-md rounded-lg py-2 px-3 border border-border/80 flex items-center justify-between shadow-xs">
                      <div className="flex items-center gap-2.5 min-w-0">
                        <span className="w-6 h-6 rounded-md bg-amber text-white flex items-center justify-center text-xs font-bold shrink-0 shadow-xs">
                          D{dayGroup.dayNumber}
                        </span>
                        <div className="min-w-0">
                          <h2 className="font-display text-sm font-bold text-ink leading-tight truncate">
                            {dayGroup.dayTitle}
                          </h2>
                          {dayGroup.dayDate && (
                            <p className="text-[11px] text-muted truncate mt-0.5 font-medium">
                              {dayGroup.dayDate}
                            </p>
                          )}
                        </div>
                      </div>
                      <div className="flex items-center gap-2 shrink-0">
                        {dayGroup.dayWeather && (
                          <DayWeatherTile
                            weather={dayGroup.dayWeather}
                            variant="compact"
                          />
                        )}
                        <span className="rounded-full bg-surface px-2.5 py-0.5 text-[11px] font-semibold text-muted shrink-0 border border-border/40">
                          {dayGroup.totalStops} {dayGroup.totalStops === 1 ? "stop" : "stops"}
                        </span>
                      </div>
                    </div>

                    {/* Activity tiles for this day (no time headers, title across top, picture bottom-left) */}
                    <div className="space-y-3">
                      {dayGroup.locations.map((location) => {
                        const stopIndex = locations.findIndex((loc) => loc.id === location.id);
                        const displayTimeWindow =
                          location.timeWindow ||
                          formatTimeWindow(location.startTime, location.endTime) ||
                          (location.status && location.status.includes(":") ? location.status : null);
                        const displayAddress = formatShortAddress(
                          location.formattedAddress || location.formatted_address,
                          location.name
                        );

                        return (
                          <article
                            key={location.id}
                            onClick={() => selectLocation(location)}
                            className="group rounded-xl border border-border bg-panel hover:border-amber/60 overflow-hidden cursor-pointer transition-all shadow-sm p-3.5 flex flex-col gap-2.5"
                          >
                            {/* Very top: Header with stop number badge, compact title font, and edit button */}
                            <div className="flex items-start justify-between gap-2.5 pb-2 border-b border-border/50">
                              <div className="flex items-center gap-2 min-w-0 flex-1">
                                <span className="w-6 h-6 rounded-full bg-surface text-ink flex items-center justify-center text-xs font-bold shrink-0 border border-border/80 shadow-xs">
                                  {stopIndex + 1}
                                </span>
                                <h3 className="font-display font-semibold text-sm text-ink leading-snug truncate group-hover:text-amber transition-colors">
                                  {location.name}
                                </h3>
                                {location.weather && (
                                  <ActivityWeatherTile
                                    weather={location.weather}
                                    variant="pill"
                                  />
                                )}
                              </div>

                              <button
                                onClick={(event) => {
                                  event.stopPropagation();
                                  handleEditLocation(location);
                                }}
                                className="text-muted hover:text-ink bg-transparent border-0 p-1 cursor-pointer shrink-0 rounded hover:bg-surface transition-colors"
                                aria-label={`Edit ${location.name}`}
                              >
                                <svg
                                  width="15"
                                  height="15"
                                  viewBox="0 0 20 20"
                                  fill="none"
                                  stroke="currentColor"
                                  strokeWidth="1.5"
                                >
                                  <path d="m13.5 3.5 3 3L7 16H4v-3L13.5 3.5Z" />
                                </svg>
                              </button>
                            </div>

                            {/* Below header: Picture on the bottom left, details on the right */}
                            <div className="flex items-stretch gap-3 min-h-[92px]">
                              {/* Bottom-left picture extending up to the header */}
                              <div className="relative w-28 h-24 shrink-0 rounded-lg bg-surface overflow-hidden flex items-center justify-center border border-border/50">
                                {location.imageUrl ? (
                                  <img
                                    src={location.imageUrl}
                                    alt={location.name}
                                    className="w-full h-full object-cover transition-transform duration-300 group-hover:scale-105"
                                  />
                                ) : (
                                  <svg
                                    width="24"
                                    height="24"
                                    viewBox="0 0 24 24"
                                    fill="none"
                                    stroke="currentColor"
                                    className="text-muted"
                                  >
                                    <path d="M4 20V8l8-4 8 4v12M9 20v-6h6v6" />
                                  </svg>
                                )}
                              </div>

                              {/* Right of picture: metadata and badges */}
                              <div className="min-w-0 flex-1 flex flex-col justify-between py-0.5">
                                <div>
                                  <div className="flex items-center gap-2 flex-wrap text-xs text-muted">
                                    {location.nights != null && location.nights > 0 && (
                                      <span>
                                        {location.nights} {location.nights === 1 ? "night" : "nights"} stay
                                      </span>
                                    )}
                                    {location.rating != null && (
                                      <span className="flex items-center gap-0.5 text-xs text-amber font-semibold">
                                        ★ {location.rating.toFixed(1)}
                                        {location.userRatingsTotal ? (
                                          <span className="text-muted font-normal text-[11px]">
                                            ({location.userRatingsTotal > 1000
                                              ? `${(location.userRatingsTotal / 1000).toFixed(1)}k`
                                              : location.userRatingsTotal})
                                          </span>
                                        ) : null}
                                      </span>
                                    )}
                                  </div>

                                  {displayAddress && (
                                    <p className="text-[11px] text-muted truncate mt-1">
                                      {displayAddress}
                                    </p>
                                  )}
                                </div>

                                {/* Prominently show Time Window and Type Badges */}
                                <div className="mt-auto pt-2 flex items-center gap-2 flex-wrap">
                                  {displayTimeWindow && (
                                    <span className="inline-flex items-center gap-1 rounded-md bg-amber/10 px-2 py-0.5 text-[11px] font-semibold text-amber border border-amber/20">
                                      <svg
                                        width="11"
                                        height="11"
                                        viewBox="0 0 16 16"
                                        fill="none"
                                        stroke="currentColor"
                                        strokeWidth="2"
                                      >
                                        <circle cx="8" cy="8" r="7" />
                                        <path d="M8 4v4l2.5 2.5" />
                                      </svg>
                                      <span>{displayTimeWindow}</span>
                                    </span>
                                  )}
                                  {location.type && (
                                    <span className="rounded bg-surface px-2 py-0.5 text-[11px] text-muted font-medium border border-border/40">
                                      {location.type}
                                    </span>
                                  )}
                                </div>
                              </div>
                            </div>
                          </article>
                        );
                      })}
                    </div>
                  </section>
                ))}
              </div>
            ) : selectedLocation ? (
              <div className="space-y-4">
                {/* Selected Stop Card */}
                <section className="rounded-xl border border-border overflow-hidden bg-panel shadow-sm">
                  {selectedLocation.imageUrl && (
                    <div className="relative h-32 bg-surface overflow-hidden">
                      <img
                        src={selectedLocation.imageUrl}
                        alt={selectedLocation.name}
                        className="w-full h-full object-cover"
                      />
                      <span className="absolute top-2 left-2 rounded bg-panel/95 px-2 py-1 text-xs font-semibold text-amber shadow-sm">
                        Stop {selectedIndex + 1}
                      </span>
                    </div>
                  )}

                  <div className="p-4">
                    <div className="flex items-start justify-between gap-3">
                      <div className="min-w-0">
                        <h2 className="font-display text-lg font-bold leading-tight">
                          {selectedLocation.name}
                        </h2>
                        {selectedLocation.description && (
                          <p className="text-xs text-muted mt-1.5 leading-relaxed">
                            {selectedLocation.description}
                          </p>
                        )}
                      </div>

                      <button
                        onClick={() => handleEditLocation(selectedLocation)}
                        className="text-muted hover:text-ink bg-transparent border-0 p-0 cursor-pointer shrink-0"
                        aria-label={`Edit ${selectedLocation.name}`}
                      >
                        <svg
                          width="15"
                          height="15"
                          viewBox="0 0 20 20"
                          fill="none"
                          stroke="currentColor"
                          strokeWidth="1.5"
                        >
                          <path d="m13.5 3.5 3 3L7 16H4v-3L13.5 3.5Z" />
                        </svg>
                      </button>
                    </div>

                    {(selectedLocation.nights != null ||
                      selectedLocation.type ||
                      selectedLocation.status ||
                      selectedLocation.timeWindow ||
                      selectedLocation.startTime ||
                      selectedLocation.dayNumber != null) && (
                      <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 mt-4 pt-3 border-t border-border">
                        {selectedLocation.dayNumber != null && (
                          <div>
                            <p className="text-xs text-muted">Day</p>
                            <p className="text-xs font-semibold mt-0.5">
                              Day {selectedLocation.dayNumber}
                            </p>
                          </div>
                        )}
                        {(selectedLocation.timeWindow || selectedLocation.startTime) && (
                          <div>
                            <p className="text-xs text-muted">Time Window</p>
                            <p className="text-xs font-semibold text-amber mt-0.5 flex items-center gap-1">
                              <svg
                                width="11"
                                height="11"
                                viewBox="0 0 16 16"
                                fill="none"
                                stroke="currentColor"
                                strokeWidth="2"
                              >
                                <circle cx="8" cy="8" r="7" />
                                <path d="M8 4v4l2.5 2.5" />
                              </svg>
                              <span>
                                {selectedLocation.timeWindow ||
                                  formatTimeWindow(selectedLocation.startTime, selectedLocation.endTime)}
                              </span>
                            </p>
                          </div>
                        )}
                        {selectedLocation.nights != null && selectedLocation.nights > 0 && (
                          <div>
                            <p className="text-xs text-muted">Stay</p>
                            <p className="text-xs font-semibold mt-0.5">
                              {selectedLocation.nights}{" "}
                              {selectedLocation.nights === 1 ? "night" : "nights"}
                            </p>
                          </div>
                        )}
                        {selectedLocation.type && (
                          <div>
                            <p className="text-xs text-muted">Type</p>
                            <p className="text-xs font-semibold mt-0.5 truncate">
                              {selectedLocation.type}
                            </p>
                          </div>
                        )}
                      </div>
                    )}
                  </div>
                </section>

                {/* Suggestions List */}
                <div className="flex items-end justify-between gap-3 pt-1">
                  <div>
                    <h2 className="font-display text-base font-bold">Suggested Swaps</h2>
                    <p className="text-xs text-muted">
                      Alternative stops returned by Places & Recommendation API.
                    </p>
                  </div>
                  {!suggestionsLoading && (
                    <span className="text-xs text-muted shrink-0 font-medium">
                      {suggestions.length} available
                    </span>
                  )}
                </div>

                {suggestionsLoading ? (
                  <div className="space-y-2" aria-label="Loading suggested swaps">
                    {[0, 1, 2].map((item) => (
                      <div key={item} className="h-24 rounded-md bg-surface animate-pulse" />
                    ))}
                  </div>
                ) : suggestionsError ? (
                  <div className="rounded-lg border border-border bg-surface p-3 text-xs text-muted">
                    {suggestionsError}
                  </div>
                ) : suggestions.length ? (
                  suggestions.map((suggestion) => (
                    <article
                      key={suggestion.id}
                      className="group flex rounded-xl border border-border overflow-hidden bg-panel hover:border-amber/70 transition-colors shadow-sm"
                    >
                      {suggestion.imageUrl && (
                        <div className="relative w-24 shrink-0 bg-surface overflow-hidden">
                          <img
                            src={suggestion.imageUrl}
                            alt={suggestion.name}
                            className="w-full h-full object-cover transition-transform duration-300 group-hover:scale-105"
                          />
                        </div>
                      )}

                      <div className="min-w-0 flex-1 p-3">
                        <div className="flex items-start justify-between gap-2">
                          <div className="min-w-0">
                            <h3 className="font-display text-sm font-semibold leading-tight truncate">
                              {suggestion.name}
                            </h3>
                            <div className="flex items-center gap-2 mt-1">
                              {suggestion.matchLabel && (
                                <span className="text-xs font-semibold text-amber">
                                  {suggestion.matchLabel}
                                </span>
                              )}
                              {suggestion.travelTime && (
                                <span className="text-xs text-muted">
                                  {suggestion.travelTime}
                                </span>
                              )}
                              {suggestion.rating != null && (
                                <span className="text-xs text-amber font-semibold flex items-center gap-0.5">
                                  ★ {suggestion.rating.toFixed(1)}
                                </span>
                              )}
                            </div>
                            {suggestion.formattedAddress && (
                              <p className="text-[11px] text-muted truncate mt-0.5">
                                {suggestion.formattedAddress}
                              </p>
                            )}
                          </div>

                          <button
                            disabled={swappingId != null}
                            onClick={() => replaceLocation(suggestion)}
                            className="rounded-lg bg-amber/10 px-2.5 py-1 text-xs font-semibold text-amber border-0 cursor-pointer hover:bg-amber hover:text-white transition-colors shrink-0 disabled:opacity-50"
                          >
                            {swappingId === suggestion.id ? "Swapping…" : "Swap"}
                          </button>
                        </div>

                        {suggestion.description && (
                          <p className="text-xs text-muted mt-2 leading-relaxed line-clamp-2">
                            {suggestion.description}
                          </p>
                        )}
                      </div>
                    </article>
                  ))
                ) : (
                  <div className="rounded-xl border border-border bg-surface p-4 text-center">
                    <p className="text-xs text-muted">
                      No swap suggestions are available for this stop.
                    </p>
                  </div>
                )}
              </div>
            ) : null}
          </div>

          <div className="hidden lg:flex shrink-0 border-t border-border p-4 items-center justify-between gap-3 bg-panel">
            <div>
              <p className="text-xs font-semibold">Route Updated</p>
              <p className="text-xs text-muted mt-0.5">{saveStatus}</p>
            </div>
            <button
              onClick={handleViewCalendar}
              className="rounded-lg bg-ink text-white px-4 py-2 text-xs font-semibold border-0 cursor-pointer hover:bg-amber transition-colors"
            >
              View Calendar
            </button>
          </div>
        </aside>

        {/* Right Map Canvas Area */}
        <section
          className="order-1 lg:order-2 flex-1 min-h-0 relative bg-surface overflow-hidden"
          aria-label="Trip route map"
        >
          {renderMap ? (
            renderMap({ locations, selectedLocation, onSelectLocation: selectLocation })
          ) : (
            <TripMap
              locations={locations}
              selectedLocation={selectedLocation}
              onSelectLocation={selectLocation}
              tripId={tripId ?? undefined}
              routePoints={routeData?.points}
              routeDistance={routeData?.distanceText}
              routeDuration={routeData?.durationText}
              tripType={tripType}
              startCityName={loadedTrip?.startingCity}
              destinationCityName={loadedTrip?.primaryDestination}
              preferredAirline={loadedTrip?.preferences?.preferredAirline}
            />
          )}

          {/* Right-Side Collapsible Additional Suggested Stops Tile */}
          <div className="absolute top-4 right-4 z-20 flex flex-col items-end">
            {isAddStopsOpen ? (
              <div className="w-80 sm:w-96 rounded-2xl border border-border bg-panel/95 backdrop-blur-md shadow-xl overflow-hidden flex flex-col max-h-[calc(100vh-170px)] transition-all animate-in fade-in zoom-in-95 duration-150">
                {/* Tile Header */}
                <div className="p-3.5 border-b border-border flex items-center justify-between bg-surface/50">
                  <div className="min-w-0 pr-2">
                    <div className="flex items-center gap-1.5">
                      <span className="w-2 h-2 rounded-full bg-amber animate-pulse" />
                      <h3 className="font-display text-sm font-bold text-ink truncate">
                        Suggested Stops
                      </h3>
                      <span className="rounded-full bg-amber/15 text-amber px-1.5 py-0.2 text-[10px] font-bold">
                        {additionalStops.length}
                      </span>
                    </div>
                    <p className="text-[11px] text-muted truncate mt-0.5">
                      Extra locations to add to your route
                    </p>
                  </div>

                  <button
                    onClick={() => setIsAddStopsOpen(false)}
                    className="text-muted hover:text-ink p-1.5 rounded-lg hover:bg-surface transition-colors cursor-pointer shrink-0"
                    aria-label="Collapse suggested stops menu"
                    title="Collapse menu"
                  >
                    <svg
                      width="15"
                      height="15"
                      viewBox="0 0 16 16"
                      fill="none"
                      stroke="currentColor"
                      strokeWidth="1.5"
                    >
                      <path d="M4 6l4 4 4-4" />
                    </svg>
                  </button>
                </div>

                {/* Suggested Stops List (max 4 showing, scrollable for extra) */}
                <div className="p-3 overflow-y-auto space-y-2.5 max-h-[486px] min-h-0">
                  {additionalStops.map((suggestion) => {
                    const isAdded = locations.some(
                      (loc) =>
                        (loc.placeId && loc.placeId === suggestion.placeId) ||
                        loc.name.toLowerCase() === suggestion.name.toLowerCase()
                    );

                    return (
                      <article
                        key={suggestion.id}
                        className="group flex h-[108px] shrink-0 rounded-xl border border-border overflow-hidden bg-panel hover:border-amber/70 transition-colors shadow-sm"
                      >
                        {suggestion.imageUrl && (
                          <div className="relative w-24 h-full shrink-0 bg-surface overflow-hidden">
                            <img
                              src={suggestion.imageUrl}
                              alt={suggestion.name}
                              className="w-full h-full object-cover transition-transform duration-300 group-hover:scale-105"
                            />
                          </div>
                        )}

                        <div className="min-w-0 flex-1 p-2.5 flex flex-col justify-between overflow-hidden">
                          <div>
                            <div className="flex items-center justify-between gap-1.5">
                              <h4 className="font-display text-xs font-semibold leading-tight truncate">
                                {suggestion.name}
                              </h4>

                              <button
                                disabled={isAdded}
                                onClick={() => handleAddSuggestedStop(suggestion)}
                                className={`rounded-lg px-2.5 py-0.5 text-[11px] font-semibold transition-colors shrink-0 ${
                                  isAdded
                                    ? "bg-emerald-500/10 text-emerald-600 border border-emerald-500/30 cursor-default"
                                    : "bg-amber/10 text-amber hover:bg-amber hover:text-white border-0 cursor-pointer"
                                }`}
                              >
                                {isAdded ? "✓ Added" : "+ Add"}
                              </button>
                            </div>

                            <div className="flex items-center gap-1.5 mt-0.5 text-[10px] overflow-hidden whitespace-nowrap">
                              {suggestion.matchLabel && (
                                <span className="font-semibold text-amber shrink-0">
                                  {suggestion.matchLabel}
                                </span>
                              )}
                              {suggestion.travelTime && (
                                <span className="text-muted truncate">
                                  {suggestion.travelTime}
                                </span>
                              )}
                              {suggestion.rating != null && (
                                <span className="text-amber font-semibold flex items-center gap-0.5 shrink-0 ml-auto">
                                  ★ {suggestion.rating.toFixed(1)}
                                </span>
                              )}
                            </div>

                            {suggestion.formattedAddress && (
                              <p className="text-[10px] text-muted truncate mt-0.5">
                                {suggestion.formattedAddress}
                              </p>
                            )}
                          </div>

                          {suggestion.description && (
                            <p className="text-[10px] text-muted mt-1 leading-tight line-clamp-2">
                              {suggestion.description}
                            </p>
                          )}
                        </div>
                      </article>
                    );
                  })}
                </div>
              </div>
            ) : (
              /* Collapsed Pill Button */
              <button
                onClick={() => setIsAddStopsOpen(true)}
                className="flex items-center gap-2 rounded-xl border border-border bg-panel/95 backdrop-blur px-3.5 py-2 text-xs font-semibold text-ink shadow-md hover:border-amber/70 hover:bg-panel transition-all cursor-pointer group"
                aria-label="Expand suggested stops menu"
              >
                <span className="w-2 h-2 rounded-full bg-amber group-hover:scale-125 transition-transform" />
                <span>Suggested Stops</span>
                <span className="rounded-full bg-amber/15 text-amber px-1.5 py-0.2 text-[10px] font-bold">
                  {additionalStops.length}
                </span>
                <svg
                  width="14"
                  height="14"
                  viewBox="0 0 16 16"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="1.5"
                >
                  <path d="M6 4l4 4-4 4" />
                </svg>
              </button>
            )}
          </div>

          {/* Bottom Floating Route Breadcrumb */}
          {!!locations.length && (
            <div className="absolute bottom-4 left-4 right-4 flex justify-center pointer-events-none">
              <div className="max-w-full overflow-x-auto rounded-xl border border-border bg-panel/95 shadow-md backdrop-blur px-3 py-1.5 pointer-events-auto">
                <div className="flex items-center min-w-max gap-1">
                  {locations.map((location, index) => (
                    <React.Fragment key={location.id}>
                      {index > 0 && <div className="w-4 md:w-6 h-px bg-amber/50" />}
                      <button
                        onClick={() => {
                          if (selectedId === location.id) {
                            setSelectedId(null);
                            setShowDetails(false);
                          } else {
                            selectLocation(location);
                          }
                        }}
                        className="flex items-center gap-1.5 bg-transparent border-0 px-2 py-1 cursor-pointer group rounded-lg hover:bg-surface transition-colors"
                      >
                        <span
                          className={`w-5 h-5 rounded-full flex items-center justify-center text-[11px] font-semibold transition-colors ${
                            selectedId === location.id
                              ? "bg-amber text-white shadow-sm ring-2 ring-amber/30 scale-110"
                              : selectedId
                              ? "bg-surface text-muted/50 opacity-60"
                              : "bg-surface text-muted group-hover:bg-amber/20"
                          }`}
                        >
                          {index + 1}
                        </span>
                        <span
                          className={`text-xs max-w-20 truncate ${
                            selectedId === location.id
                              ? "text-ink font-bold"
                              : selectedId
                              ? "text-muted/50"
                              : "text-muted"
                          }`}
                        >
                          {location.name.split(",")[0]}
                        </span>
                      </button>
                    </React.Fragment>
                  ))}
                </div>
              </div>
            </div>
          )}
        </section>
      </main>
    </div>
  );
}

export default function TripPlanningPage() {
  return (
    <Suspense
      fallback={
        <div className="h-screen w-screen flex flex-col items-center justify-center bg-ground text-ink">
          <div className="w-8 h-8 border-4 border-amber border-t-transparent rounded-full animate-spin mb-4" />
          <p className="text-sm font-semibold text-muted">Loading your itinerary workspace...</p>
        </div>
      }
    >
      <TripPlanningContent />
    </Suspense>
  );
}
