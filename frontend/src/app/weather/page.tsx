"use client";

import React, { useState } from "react";
import Link from "next/link";
import Logo from "@/components/Logo";
import {
  DayWeatherTile,
  ActivityWeatherTile,
  TransitWeatherTile,
  WeatherConditionIcon,
} from "@/components/WeatherTile";
import type {
  PlanDayWeather,
  PlanActivityWeather,
  PlanTransitWeather,
} from "@/lib/api";

type WeatherScenarioKey = "sunny" | "rainy" | "partlyCloudy" | "stormy" | "snowy";

interface ScenarioData {
  name: string;
  location: string;
  date: string;
  dayWeather: PlanDayWeather;
  morningActivity: {
    name: string;
    category: string;
    time: string;
    weather: PlanActivityWeather;
  };
  afternoonActivity: {
    name: string;
    category: string;
    time: string;
    weather: PlanActivityWeather;
  };
  eveningActivity: {
    name: string;
    category: string;
    time: string;
    weather: PlanActivityWeather;
  };
  transitWeather: PlanTransitWeather;
}

const SCENARIOS: Record<WeatherScenarioKey, ScenarioData> = {
  sunny: {
    name: "Sunny & Mild",
    location: "Chicago, IL",
    date: "Friday, Jun 12",
    dayWeather: {
      maxTemperature: 82.5,
      minTemperature: 64.0,
      precipitationLikelihood: 10,
      sunrise: "05:15 AM",
      sunset: "08:29 PM",
      condition: "Clear & Sunny",
      temperatureUnit: "FAHRENHEIT",
    },
    morningActivity: {
      name: "Architecture River Cruise",
      category: "Sightseeing",
      time: "09:30 AM – 11:00 AM",
      weather: {
        temperature: 70.0,
        precipitationLikelihood: 5,
        condition: "Sunny",
        time: "09:30 AM",
        temperatureUnit: "FAHRENHEIT",
      },
    },
    afternoonActivity: {
      name: "Millennium Park & Cloud Gate Walk",
      category: "Outdoors",
      time: "02:00 PM – 04:00 PM",
      weather: {
        temperature: 81.0,
        precipitationLikelihood: 10,
        condition: "Mostly Sunny",
        time: "02:00 PM",
        temperatureUnit: "FAHRENHEIT",
      },
    },
    eveningActivity: {
      name: "Riverwalk Dining & Drinks",
      category: "Food",
      time: "07:00 PM – 09:00 PM",
      weather: {
        temperature: 74.0,
        precipitationLikelihood: 0,
        condition: "Clear",
        time: "07:00 PM",
        temperatureUnit: "FAHRENHEIT",
      },
    },
    transitWeather: {
      summary: "Clear driving corridor",
      condition: "Sunny",
      maxTemperature: 84.0,
      minTemperature: 62.0,
      precipitationLikelihood: 10,
      waypoints: [
        {
          name: "Milwaukee Outskirts",
          location: { lat: 43.03, lng: -87.9 },
          temperature: 77.0,
          condition: "Sunny",
          precipitationLikelihood: 5,
        },
        {
          name: "Kenosha Rest Stop",
          location: { lat: 42.58, lng: -87.82 },
          temperature: 80.0,
          condition: "Sunny",
          precipitationLikelihood: 10,
        },
      ],
    },
  },
  partlyCloudy: {
    name: "Partly Cloudy",
    location: "San Francisco, CA",
    date: "Saturday, Jun 13",
    dayWeather: {
      maxTemperature: 68.0,
      minTemperature: 54.0,
      precipitationLikelihood: 15,
      sunrise: "05:48 AM",
      sunset: "08:35 PM",
      condition: "Partly Cloudy",
      temperatureUnit: "FAHRENHEIT",
    },
    morningActivity: {
      name: "Ferry Building Farmers Market",
      category: "Food & Market",
      time: "09:00 AM – 10:30 AM",
      weather: {
        temperature: 58.0,
        precipitationLikelihood: 10,
        condition: "Morning Mist",
        time: "09:00 AM",
        temperatureUnit: "FAHRENHEIT",
      },
    },
    afternoonActivity: {
      name: "Golden Gate Overlook Hike",
      category: "Nature",
      time: "01:30 PM – 04:00 PM",
      weather: {
        temperature: 66.0,
        precipitationLikelihood: 15,
        condition: "Partly Cloudy",
        time: "01:30 PM",
        temperatureUnit: "FAHRENHEIT",
      },
    },
    eveningActivity: {
      name: "Fisherman's Wharf Seafood",
      category: "Food",
      time: "06:30 PM – 08:30 PM",
      weather: {
        temperature: 61.0,
        precipitationLikelihood: 10,
        condition: "Cool Breeze",
        time: "06:30 PM",
        temperatureUnit: "FAHRENHEIT",
      },
    },
    transitWeather: {
      summary: "Comfortable coastal transit",
      condition: "Partly Cloudy",
      maxTemperature: 70.0,
      minTemperature: 55.0,
      precipitationLikelihood: 15,
      waypoints: [
        {
          name: "Sausalito Crossing",
          location: { lat: 37.85, lng: -122.48 },
          temperature: 64.0,
          condition: "Partly Cloudy",
          precipitationLikelihood: 10,
        },
      ],
    },
  },
  rainy: {
    name: "Rain & Showers",
    location: "Seattle, WA",
    date: "Sunday, Jun 14",
    dayWeather: {
      maxTemperature: 61.0,
      minTemperature: 50.0,
      precipitationLikelihood: 80,
      sunrise: "05:12 AM",
      sunset: "09:08 PM",
      condition: "Light Rain & Showers",
      temperatureUnit: "FAHRENHEIT",
    },
    morningActivity: {
      name: "Pike Place Indoor Food Tour",
      category: "Food",
      time: "10:00 AM – 12:00 PM",
      weather: {
        temperature: 54.0,
        precipitationLikelihood: 75,
        condition: "Drizzle",
        time: "10:00 AM",
        temperatureUnit: "FAHRENHEIT",
      },
    },
    afternoonActivity: {
      name: "Museum of Pop Culture (MoPOP)",
      category: "Museums",
      time: "02:00 PM – 05:00 PM",
      weather: {
        temperature: 59.0,
        precipitationLikelihood: 85,
        condition: "Showers",
        time: "02:00 PM",
        temperatureUnit: "FAHRENHEIT",
      },
    },
    eveningActivity: {
      name: "Capitol Hill Cozy Dinner",
      category: "Food",
      time: "07:00 PM – 09:00 PM",
      weather: {
        temperature: 56.0,
        precipitationLikelihood: 65,
        condition: "Scattered Rain",
        time: "07:00 PM",
        temperatureUnit: "FAHRENHEIT",
      },
    },
    transitWeather: {
      summary: "Wet road surfaces — drive cautiously",
      condition: "Rain & Showers",
      maxTemperature: 62.0,
      minTemperature: 51.0,
      precipitationLikelihood: 85,
      waypoints: [
        {
          name: "Tacoma Corridor",
          location: { lat: 47.25, lng: -122.44 },
          temperature: 58.0,
          condition: "Rain",
          precipitationLikelihood: 80,
        },
      ],
    },
  },
  stormy: {
    name: "Thunderstorms",
    location: "Austin, TX",
    date: "Monday, Jun 15",
    dayWeather: {
      maxTemperature: 89.0,
      minTemperature: 72.0,
      precipitationLikelihood: 65,
      sunrise: "06:30 AM",
      sunset: "08:35 PM",
      condition: "Scattered Thunderstorms",
      temperatureUnit: "FAHRENHEIT",
    },
    morningActivity: {
      name: "Lady Bird Lake Kayaking",
      category: "Outdoors",
      time: "08:30 AM – 10:30 AM",
      weather: {
        temperature: 76.0,
        precipitationLikelihood: 20,
        condition: "Humid & Partly Cloudy",
        time: "08:30 AM",
        temperatureUnit: "FAHRENHEIT",
      },
    },
    afternoonActivity: {
      name: "Texas State Capitol & Bullock Museum",
      category: "Museums",
      time: "01:30 PM – 04:30 PM",
      weather: {
        temperature: 87.0,
        precipitationLikelihood: 70,
        condition: "Thunderstorms",
        time: "01:30 PM",
        temperatureUnit: "FAHRENHEIT",
      },
    },
    eveningActivity: {
      name: "South Congress Live Music",
      category: "Entertainment",
      time: "08:00 PM – 10:30 PM",
      weather: {
        temperature: 78.0,
        precipitationLikelihood: 40,
        condition: "Passing Storm",
        time: "08:00 PM",
        temperatureUnit: "FAHRENHEIT",
      },
    },
    transitWeather: {
      summary: "Thunderstorm watch along route corridor",
      condition: "Thunderstorms",
      maxTemperature: 89.0,
      minTemperature: 73.0,
      precipitationLikelihood: 75,
      waypoints: [
        {
          name: "San Marcos Stop",
          location: { lat: 29.88, lng: -97.94 },
          temperature: 86.0,
          condition: "Stormy",
          precipitationLikelihood: 70,
        },
      ],
    },
  },
  snowy: {
    name: "Winter Snow",
    location: "Denver, CO",
    date: "Tuesday, Dec 15",
    dayWeather: {
      maxTemperature: 34.0,
      minTemperature: 18.0,
      precipitationLikelihood: 70,
      sunrise: "07:15 AM",
      sunset: "04:38 PM",
      condition: "Light Snow & Flurries",
      temperatureUnit: "FAHRENHEIT",
    },
    morningActivity: {
      name: "Larimer Square Morning Coffee",
      category: "Food",
      time: "09:00 AM – 10:30 AM",
      weather: {
        temperature: 24.0,
        precipitationLikelihood: 45,
        condition: "Overcast",
        time: "09:00 AM",
        temperatureUnit: "FAHRENHEIT",
      },
    },
    afternoonActivity: {
      name: "Denver Botanic Gardens Winter Walk",
      category: "Outdoors",
      time: "01:00 PM – 03:00 PM",
      weather: {
        temperature: 32.0,
        precipitationLikelihood: 75,
        condition: "Snow Flurries",
        time: "01:00 PM",
        temperatureUnit: "FAHRENHEIT",
      },
    },
    eveningActivity: {
      name: "Craft Brewery & Fondue Dinner",
      category: "Food",
      time: "06:30 PM – 09:00 PM",
      weather: {
        temperature: 22.0,
        precipitationLikelihood: 60,
        condition: "Cold & Snow",
        time: "06:30 PM",
        temperatureUnit: "FAHRENHEIT",
      },
    },
    transitWeather: {
      summary: "Icy mountain corridor — chains or AWD recommended",
      condition: "Snow Flurries",
      maxTemperature: 33.0,
      minTemperature: 15.0,
      precipitationLikelihood: 80,
      waypoints: [
        {
          name: "Boulder Foothills",
          location: { lat: 40.01, lng: -105.27 },
          temperature: 28.0,
          condition: "Snow",
          precipitationLikelihood: 75,
        },
      ],
    },
  },
};

export default function WeatherShowcasePage() {
  const [selectedScenario, setSelectedScenario] = useState<WeatherScenarioKey>("sunny");
  const [unit, setUnit] = useState<"F" | "C">("F");

  const scenario = SCENARIOS[selectedScenario];

  return (
    <div className="min-h-screen bg-background text-ink flex flex-col">
      {/* Top Navigation */}
      <header className="sticky top-0 z-30 border-b border-border bg-nav-background backdrop-blur-md">
        <div className="wp-container flex h-16 items-center justify-between">
          <div className="flex items-center gap-4">
            <Logo />
            <span className="hidden sm:inline-block text-xs font-semibold uppercase tracking-wider text-muted bg-surface-muted px-2.5 py-1 rounded-md border border-border/50">
              Weather Experience
            </span>
          </div>

          <div className="flex items-center gap-3">
            {/* Unit Toggle */}
            <div className="flex items-center rounded-lg border border-border bg-surface p-1 shadow-2xs">
              <button
                type="button"
                onClick={() => setUnit("F")}
                className={`rounded px-2.5 py-1 text-xs font-bold transition-colors cursor-pointer border-0 ${
                  unit === "F"
                    ? "bg-amber text-white shadow-2xs"
                    : "text-muted hover:text-ink bg-transparent"
                }`}
              >
                °F
              </button>
              <button
                type="button"
                onClick={() => setUnit("C")}
                className={`rounded px-2.5 py-1 text-xs font-bold transition-colors cursor-pointer border-0 ${
                  unit === "C"
                    ? "bg-amber text-white shadow-2xs"
                    : "text-muted hover:text-ink bg-transparent"
                }`}
              >
                °C
              </button>
            </div>

            <Link
              href="/trips"
              className="text-xs font-semibold text-muted hover:text-ink px-3 py-1.5 rounded-lg border border-border/80 bg-surface/80 hover:bg-surface transition-colors"
            >
              My Trips
            </Link>
          </div>
        </div>
      </header>

      {/* Main Content */}
      <main className="flex-1 wp-container py-8 sm:py-12 space-y-12">
        {/* Hero Section */}
        <div className="max-w-3xl">
          <span className="text-xs font-bold text-amber uppercase tracking-wider block mb-2">
            Reusable Component Showcase
          </span>
          <h1 className="font-display text-3xl sm:text-4xl font-extrabold text-ink tracking-tight">
            Weather Tiles for Days & Activities
          </h1>
          <p className="mt-3 text-base text-muted leading-relaxed">
            A modular weather interface built with the Open-Meteo forecast API. Day tiles display
            daily highs, lows, rain chances, and sunrise/sunset times, while activity tiles
            provide hour-by-hour forecast matching for scheduled itinerary stops.
          </p>

          {/* Scenario Selector */}
          <div className="mt-6 flex flex-wrap items-center gap-2">
            <span className="text-xs font-semibold text-muted mr-1">Preview Conditions:</span>
            {(Object.keys(SCENARIOS) as WeatherScenarioKey[]).map((key) => {
              const sc = SCENARIOS[key];
              const isSelected = selectedScenario === key;
              return (
                <button
                  key={key}
                  type="button"
                  onClick={() => setSelectedScenario(key)}
                  className={`flex items-center gap-1.5 rounded-full px-3.5 py-1.5 text-xs font-semibold transition-all cursor-pointer border ${
                    isSelected
                      ? "border-amber bg-amber text-white shadow-xs"
                      : "border-border/80 bg-surface text-ink hover:border-amber/50 hover:bg-surface-muted"
                  }`}
                >
                  <WeatherConditionIcon
                    condition={sc.dayWeather.condition}
                    size={14}
                    className={isSelected ? "text-white" : "text-amber"}
                  />
                  <span>{sc.name}</span>
                </button>
              );
            })}
          </div>
        </div>

        {/* ─── SECTION 1: Day Weather Tile ─────────────────────────────────────── */}
        <section className="space-y-5">
          <div className="flex items-center justify-between border-b border-border pb-3">
            <div>
              <h2 className="font-display text-xl font-bold text-ink">
                1. Day Weather Tile
              </h2>
              <p className="text-xs text-muted mt-0.5">
                Displays the 10-day forecast overview for a specific trip day, including high/low temps, precipitation, and sun times.
              </p>
            </div>
            <span className="rounded-full bg-amber/10 px-3 py-1 text-xs font-bold text-amber">
              Day-level Component
            </span>
          </div>

          <div className="grid grid-cols-1 lg:grid-cols-3 gap-6 items-start">
            {/* Card Variant */}
            <div className="space-y-2">
              <span className="text-xs font-semibold uppercase tracking-wider text-muted block">
                Standard Card Variant
              </span>
              <DayWeatherTile
                dayNumber={1}
                locationName={scenario.location}
                dayDate={scenario.date}
                weather={scenario.dayWeather}
                variant="card"
                unit={unit}
              />
            </div>

            {/* Banner Variant */}
            <div className="lg:col-span-2 space-y-2">
              <span className="text-xs font-semibold uppercase tracking-wider text-muted block">
                Banner / Itinerary Header Variant
              </span>
              <DayWeatherTile
                dayNumber={1}
                locationName={scenario.location}
                dayDate={scenario.date}
                weather={scenario.dayWeather}
                variant="banner"
                unit={unit}
              />

              {/* Compact Variant Display */}
              <div className="pt-3 flex flex-wrap items-center gap-3">
                <span className="text-xs font-semibold text-muted">Compact Header Pill:</span>
                <DayWeatherTile
                  dayNumber={1}
                  locationName={scenario.location}
                  dayDate={scenario.date}
                  weather={scenario.dayWeather}
                  variant="compact"
                  unit={unit}
                />
              </div>
            </div>
          </div>
        </section>

        {/* ─── SECTION 2: Activity Weather Tile ────────────────────────────────── */}
        <section className="space-y-5">
          <div className="flex items-center justify-between border-b border-border pb-3">
            <div>
              <h2 className="font-display text-xl font-bold text-ink">
                2. Activity Weather Tile
              </h2>
              <p className="text-xs text-muted mt-0.5">
                Matches the recommendation system&apos;s scheduled start time to the Open-Meteo hourly forecast.
              </p>
            </div>
            <span className="rounded-full bg-blue-50 px-3 py-1 text-xs font-bold text-blue-700">
              Activity-level Component
            </span>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-3 gap-5">
            {/* Morning */}
            <div className="space-y-2">
              <span className="text-xs font-semibold uppercase tracking-wider text-muted block">
                Morning Stop
              </span>
              <ActivityWeatherTile
                activityName={scenario.morningActivity.name}
                category={scenario.morningActivity.category}
                time={scenario.morningActivity.time}
                locationName={scenario.location}
                weather={scenario.morningActivity.weather}
                variant="card"
                unit={unit}
              />
            </div>

            {/* Afternoon */}
            <div className="space-y-2">
              <span className="text-xs font-semibold uppercase tracking-wider text-muted block">
                Afternoon Stop
              </span>
              <ActivityWeatherTile
                activityName={scenario.afternoonActivity.name}
                category={scenario.afternoonActivity.category}
                time={scenario.afternoonActivity.time}
                locationName={scenario.location}
                weather={scenario.afternoonActivity.weather}
                variant="card"
                unit={unit}
              />
            </div>

            {/* Evening */}
            <div className="space-y-2">
              <span className="text-xs font-semibold uppercase tracking-wider text-muted block">
                Evening Stop
              </span>
              <ActivityWeatherTile
                activityName={scenario.eveningActivity.name}
                category={scenario.eveningActivity.category}
                time={scenario.eveningActivity.time}
                locationName={scenario.location}
                weather={scenario.eveningActivity.weather}
                variant="card"
                unit={unit}
              />
            </div>
          </div>

          {/* Compact Activity Variations */}
          <div className="rounded-2xl border border-border/80 bg-surface/50 p-5 space-y-3">
            <span className="text-xs font-semibold uppercase tracking-wider text-muted block">
              Compact List Variants (Embeddable in Itinerary Lists)
            </span>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <ActivityWeatherTile
                activityName={scenario.morningActivity.name}
                time={scenario.morningActivity.time}
                weather={scenario.morningActivity.weather}
                variant="compact"
                unit={unit}
              />
              <ActivityWeatherTile
                activityName={scenario.afternoonActivity.name}
                time={scenario.afternoonActivity.time}
                weather={scenario.afternoonActivity.weather}
                variant="compact"
                unit={unit}
              />
            </div>
          </div>
        </section>

        {/* ─── SECTION 3: Road Trip Transit Corridor Weather ───────────────────── */}
        <section className="space-y-5">
          <div className="flex items-center justify-between border-b border-border pb-3">
            <div>
              <h2 className="font-display text-xl font-bold text-ink">
                3. Road Trip Transit Weather
              </h2>
              <p className="text-xs text-muted mt-0.5">
                Corridor driving conditions along long-distance stretches between destinations.
              </p>
            </div>
            <span className="rounded-full bg-emerald-50 px-3 py-1 text-xs font-bold text-emerald-700">
              Road Trip Transit
            </span>
          </div>

          <div className="max-w-2xl">
            <TransitWeatherTile
              fromLocation="Chicago, IL"
              toLocation="Milwaukee, WI"
              driveMinutes={115}
              transitWeather={scenario.transitWeather}
              unit={unit}
            />
          </div>
        </section>

        {/* ─── SECTION 4: Integrated Itinerary Day Preview ──────────────────────── */}
        <section className="space-y-5">
          <div className="flex items-center justify-between border-b border-border pb-3">
            <div>
              <h2 className="font-display text-xl font-bold text-ink">
                4. Realistic Itinerary Integration
              </h2>
              <p className="text-xs text-muted mt-0.5">
                How the weather tile components blend seamlessly inside a daily trip plan.
              </p>
            </div>
          </div>

          <div className="rounded-3xl border border-border bg-surface p-6 sm:p-8 shadow-xs max-w-3xl space-y-6">
            {/* Day Header with Integrated Day Weather Tile */}
            <div className="flex flex-wrap items-center justify-between gap-4 border-b border-border pb-5">
              <div className="flex items-center gap-3">
                <span className="h-9 w-9 rounded-xl bg-amber text-white font-bold text-sm flex items-center justify-center shadow-xs">
                  D1
                </span>
                <div>
                  <h3 className="font-display text-lg font-bold text-ink">
                    Explore {scenario.location}
                  </h3>
                  <p className="text-xs text-muted">{scenario.date} · 3 Scheduled Activities</p>
                </div>
              </div>

              <DayWeatherTile
                weather={scenario.dayWeather}
                variant="compact"
                unit={unit}
              />
            </div>

            {/* Activities List with Weather Badges */}
            <div className="space-y-3">
              {[scenario.morningActivity, scenario.afternoonActivity, scenario.eveningActivity].map(
                (act, index) => (
                  <div
                    key={index}
                    className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 rounded-2xl border border-border/70 bg-surface-muted/40 p-4 transition-all hover:bg-surface-muted/80"
                  >
                    <div className="flex items-start gap-3.5">
                      <span className="mt-0.5 flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-amber/15 text-amber text-xs font-bold">
                        {index + 1}
                      </span>
                      <div>
                        <div className="flex items-center gap-2">
                          <h4 className="font-semibold text-sm text-ink">{act.name}</h4>
                          <span className="rounded-md bg-surface px-2 py-0.5 text-[10px] font-semibold text-muted border border-border/60">
                            {act.category}
                          </span>
                        </div>
                        <p className="text-xs text-muted mt-0.5">{act.time}</p>
                      </div>
                    </div>

                    <div className="sm:self-center shrink-0">
                      <ActivityWeatherTile
                        weather={act.weather}
                        time={act.time}
                        variant="pill"
                        unit={unit}
                      />
                    </div>
                  </div>
                )
              )}
            </div>
          </div>
        </section>
      </main>

      {/* Footer */}
      <footer className="border-t border-border bg-surface py-6 text-center text-xs text-muted">
        <div className="wp-container flex flex-wrap items-center justify-between gap-4">
          <p>© {new Date().getFullYear()} Waypoint · Weather data by Open-Meteo.com</p>
          <div className="flex items-center gap-4">
            <Link href="/" className="hover:text-ink transition-colors">
              Home
            </Link>
            <Link href="/trips" className="hover:text-ink transition-colors">
              My Trips
            </Link>
          </div>
        </div>
      </footer>
    </div>
  );
}

