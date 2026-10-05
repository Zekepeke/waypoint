"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState, type FormEvent, type KeyboardEvent } from "react";
import { onAuthStateChanged, type User } from "firebase/auth";

import { ApiError, createTrip, type TripCreatePayload } from "@/lib/api";
import { auth } from "@/lib/firebase";

interface FieldErrors {
  name?: string;
  primaryDestination?: string;
  startingCity?: string;
  endingCity?: string;
  departureDate?: string;
  returnDate?: string;
  budget?: string;
  maxOffPathMiles?: string;
  general?: string;
}

type TripType = "destination" | "road_trip";
type Pacing = "relaxed" | "moderate" | "packed";

const ACCOMMODATION_OPTIONS = [
  "Hotel",
  "Boutique Inn",
  "Hostel",
  "Vacation Rental",
  "Camping",
  "Glamping",
  "Resort",
  "Bed & Breakfast",
];

const ACTIVITY_OPTIONS = [
  "Hiking",
  "Beaches",
  "Museums",
  "Food Tours",
  "Nightlife",
  "Shopping",
  "Wildlife",
  "Water Sports",
  "Cycling",
  "Photography",
  "Cooking Classes",
  "Spa & Wellness",
];

const STYLE_OPTIONS = [
  { label: "Choose vibe", value: "" },
  { label: "Sightseeing", value: "Sightseeing" },
  { label: "Culture & Museums", value: "Culture & Museums" },
  { label: "Food & Dining", value: "Food & Dining" },
  { label: "Nature & Outdoors", value: "Nature & Outdoors" },
  { label: "Beaches & Coast", value: "Beaches & Coast" },
  { label: "Relaxation & Wellness", value: "Relaxation & Wellness" },
  { label: "Nightlife & Social", value: "Nightlife & Social" },
  { label: "Adventure & Sports", value: "Adventure & Sports" },
  { label: "Shopping & Markets", value: "Shopping & Markets" },
  { label: "Roadside Attractions", value: "Roadside Attractions" },
];

export default function CreateTripPage() {
  const router = useRouter();

  // Authentication state
  const [currentUser, setCurrentUser] = useState<User | null>(null);
  const [authLoading, setAuthLoading] = useState<boolean>(true);

  useEffect(() => {
    const unsubscribe = onAuthStateChanged(auth, (user) => {
      setCurrentUser(user);
      setAuthLoading(false);
    });
    return () => unsubscribe();
  }, []);

  // Wizard step: 1, 2, 3, or 4
  const [currentStep, setCurrentStep] = useState<number>(1);


  // Step 1: Trip Basics
  const [tripType, setTripType] = useState<TripType>("destination");
  const [tripName, setTripName] = useState<string>("");

  // Destination Trip fields
  const [primaryDestination, setPrimaryDestination] = useState<string>("");
  const [stopInputText, setStopInputText] = useState<string>("");
  const [additionalStops, setAdditionalStops] = useState<string[]>([]);

  // Road Trip fields
  const [startingCity, setStartingCity] = useState<string>("");
  const [endingCity, setEndingCity] = useState<string>("");
  const [roadTripStopText, setRoadTripStopText] = useState<string>("");
  const [stopsAlongWay, setStopsAlongWay] = useState<string[]>([]);
  const [maxOffPathMiles, setMaxOffPathMiles] = useState<string>("15");

  const [departureDate, setDepartureDate] = useState<string>("");
  const [returnDate, setReturnDate] = useState<string>("");
  const [isRoundTrip, setIsRoundTrip] = useState<boolean>(false);
  const [tripStyle, setTripStyle] = useState<string>("");
  const [budget, setBudget] = useState<string>("");
  const [pacing, setPacing] = useState<Pacing>("moderate");

  // Step 2: Accommodation
  const [selectedAccommodations, setSelectedAccommodations] = useState<string[]>([]);
  const [accommodationRequests, setAccommodationRequests] = useState<string>("");

  // Step 3: Activities
  const [selectedActivities, setSelectedActivities] = useState<string[]>([]);
  const [activityRequests, setActivityRequests] = useState<string>("");

  // Submission state
  const [isSubmitting, setIsSubmitting] = useState<boolean>(false);
  const [submitSuccess, setSubmitSuccess] = useState<boolean>(false);
  const [fieldErrors, setFieldErrors] = useState<FieldErrors>({});

  // Helpers for destination trip additional stops
  function handleAddStop() {
    const trimmed = stopInputText.trim();
    if (trimmed && !additionalStops.includes(trimmed)) {
      setAdditionalStops((prev) => [...prev, trimmed]);
      setStopInputText("");
    }
  }

  function handleStopKeyDown(e: KeyboardEvent<HTMLInputElement>) {
    if (e.key === "Enter") {
      e.preventDefault();
      handleAddStop();
    }
  }

  function handleRemoveStop(stopToRemove: string) {
    setAdditionalStops((prev) => prev.filter((stop) => stop !== stopToRemove));
  }

  // Helpers for road trip stops along the way
  function handleAddRoadTripStop() {
    const trimmed = roadTripStopText.trim();
    if (trimmed && !stopsAlongWay.includes(trimmed)) {
      setStopsAlongWay((prev) => [...prev, trimmed]);
      setRoadTripStopText("");
    }
  }

  function handleRoadTripStopKeyDown(e: KeyboardEvent<HTMLInputElement>) {
    if (e.key === "Enter") {
      e.preventDefault();
      handleAddRoadTripStop();
    }
  }

  function handleRemoveRoadTripStop(stopToRemove: string) {
    setStopsAlongWay((prev) => prev.filter((stop) => stop !== stopToRemove));
  }

  // Toggle multi-select tags
  function toggleAccommodation(item: string) {
    setSelectedAccommodations((prev) =>
      prev.includes(item) ? prev.filter((i) => i !== item) : [...prev, item]
    );
  }

  function toggleActivity(item: string) {
    setSelectedActivities((prev) =>
      prev.includes(item) ? prev.filter((i) => i !== item) : [...prev, item]
    );
  }

  function validateStep1(): FieldErrors {
    const errors: FieldErrors = {};

    if (!tripName.trim()) {
      errors.name = "Trip name is required.";
    }

    if (tripType === "destination") {
      if (!primaryDestination.trim()) {
        errors.primaryDestination = "Primary destination is required.";
      }
    } else {
      if (!startingCity.trim()) {
        errors.startingCity = "Starting city is required for a road trip.";
      }
      if (!isRoundTrip && !endingCity.trim()) {
        errors.endingCity = "Ending city is required (or turn on Round Trip).";
      }
      if (maxOffPathMiles) {
        const val = parseFloat(maxOffPathMiles);
        if (isNaN(val) || val < 1 || val > 50) {
          errors.maxOffPathMiles = "Max off-path distance must be between 1 and 50 miles.";
        }
      }
    }

    if (!departureDate) {
      errors.departureDate = "Departure date is required.";
    }
    if (!returnDate) {
      errors.returnDate = "Return date is required.";
    } else if (departureDate && returnDate < departureDate) {
      errors.returnDate = "Return date cannot be earlier than departure date.";
    }

    if (!budget.trim()) {
      errors.budget = "Budget is required.";
    } else {
      const cleaned = budget.replace(/[^0-9.]/g, "");
      const num = parseFloat(cleaned);
      if (isNaN(num) || num <= 0) {
        errors.budget = "Please enter a valid budget greater than $0.";
      }
    }

    if (Object.keys(errors).length > 0) {
      errors.general = Object.values(errors)[0];
    }

    return errors;
  }

  // Step Navigation
  function handleNext() {
    if (currentStep === 1) {
      const errors = validateStep1();
      if (Object.keys(errors).length > 0) {
        setFieldErrors(errors);
        window.scrollTo({ top: 0, behavior: "smooth" });
        return;
      }
      setFieldErrors({});
    }
    if (currentStep < 4) {
      setFieldErrors({});
      setCurrentStep((prev) => prev + 1);
      window.scrollTo({ top: 0, behavior: "smooth" });
    }
  }

  function handleBack() {
    setFieldErrors({});
    if (currentStep > 1) {
      setCurrentStep((prev) => prev - 1);
      window.scrollTo({ top: 0, behavior: "smooth" });
    } else {
      router.push("/trips");
    }
  }

  // Final Action: Open Trip Plan
  async function handleOpenTripPlan(e: FormEvent) {
    e.preventDefault();
    setFieldErrors({});

    const validation = validateStep1();
    if (Object.keys(validation).length > 0) {
      setFieldErrors(validation);
      setCurrentStep(1);
      window.scrollTo({ top: 0, behavior: "smooth" });
      return;
    }

    const user = auth.currentUser;
    if (!user) {
      setFieldErrors({
        general: "You must be logged in to create a trip. Please sign in or register to continue.",
      });
      window.scrollTo({ top: 0, behavior: "smooth" });
      return;
    }

    setIsSubmitting(true);

    try {
      let token: string;
      try {
        token = await user.getIdToken();
      } catch {
        setFieldErrors({
          general: "Authentication expired. Please log in again.",
        });
        setIsSubmitting(false);
        return;
      }

      const payload: TripCreatePayload = {
        name: tripName.trim(),
        tripType,
        startDate: departureDate,
        endDate: returnDate,
        isRoundTrip,
        primaryDestination: tripType === "destination" ? (primaryDestination.trim() || undefined) : undefined,
        additionalStops: tripType === "destination" ? additionalStops : undefined,
        startingCity: tripType === "road_trip" ? (startingCity.trim() || undefined) : undefined,
        endingCity:
          tripType === "road_trip"
            ? (isRoundTrip && !endingCity.trim() ? startingCity.trim() : endingCity.trim() || undefined)
            : undefined,
        stopsAlongWay: tripType === "road_trip" ? stopsAlongWay : undefined,
        preferences: {
          budget: budget ? parseFloat(budget.replace(/[^0-9.]/g, "")) : undefined,
          pace: pacing,
          tripStyles: tripStyle ? [tripStyle] : [],
          maxOffPathMiles:
            tripType === "road_trip" && maxOffPathMiles
              ? Math.min(50, Math.max(1, parseFloat(maxOffPathMiles)))
              : undefined,
        },
      };

      const created = await createTrip(payload, token);
      const tripId = created.id;

      // Save draft trip to localStorage for client-side persistence
      const destinationSummary =
        tripType === "destination"
          ? primaryDestination
          : startingCity && endingCity
            ? `${startingCity} → ${endingCity}`
            : startingCity || endingCity;

      const draftTrip = {
        id: tripId,
        name: tripName.trim(),
        type: tripType,
        destination: destinationSummary,
        isRoundTrip,
        primaryDestination: tripType === "destination" ? primaryDestination : undefined,
        additionalStops: tripType === "destination" ? additionalStops : undefined,
        startingCity: tripType === "road_trip" ? startingCity : undefined,
        endingCity:
          tripType === "road_trip"
            ? (isRoundTrip && !endingCity.trim() ? startingCity.trim() : endingCity.trim())
            : undefined,
        stopsAlongWay: tripType === "road_trip" ? stopsAlongWay : undefined,
        maxOffPathMiles:
          tripType === "road_trip" && maxOffPathMiles
            ? Math.min(50, Math.max(1, parseFloat(maxOffPathMiles)))
            : undefined,
        departureDate,
        returnDate,
        style: tripStyle,
        budget,
        pacing,
        accommodation: selectedAccommodations,
        accommodationRequests,
        activities: selectedActivities,
        activityRequests,
        createdAt: new Date().toISOString(),
      };

      if (typeof window !== "undefined") {
        const existing = JSON.parse(localStorage.getItem("waypoint_trips") || "[]");
        localStorage.setItem("waypoint_trips", JSON.stringify([draftTrip, ...existing]));
      }

      setSubmitSuccess(true);
      setTimeout(() => {
        router.push("/trips");
      }, 1200);
    } catch (err: unknown) {
      setIsSubmitting(false);
      let errorMsg = "Failed to create trip. Please check your fields and try again.";
      let errorField: string | undefined = undefined;

      if (err instanceof ApiError) {
        if (err.status === 401 || err.code === "MISSING_TOKEN" || err.code === "INVALID_TOKEN") {
          errorMsg = "You must be logged in to create a trip. Please sign in and try again.";
        } else if (err.status === 403 || err.code === "PROFILE_INCOMPLETE") {
          errorMsg = "Your profile is incomplete. Please finish signing up.";
        } else {
          errorMsg = err.message;
        }
        if (err.field) {
          errorField = err.field;
        }
      } else if (err instanceof Error) {
        errorMsg = err.message;
      }


      const nextErrors: FieldErrors = { general: errorMsg };
      if (errorField) {
        (nextErrors as Record<string, string>)[errorField] = errorMsg;
        if (
          ["name", "primaryDestination", "startingCity", "endingCity", "departureDate", "returnDate", "budget", "maxOffPathMiles"].includes(
            errorField
          )
        ) {
          setCurrentStep(1);
        }
      }
      setFieldErrors(nextErrors);
      window.scrollTo({ top: 0, behavior: "smooth" });
    }
  }

  // Formatting helpers for Review step
  function formatDatesDisplay(): string {
    if (!departureDate && !returnDate) return "—";
    if (departureDate && !returnDate) return `${departureDate} → —`;
    if (!departureDate && returnDate) return `— → ${returnDate}`;
    return `${departureDate} → ${returnDate}`;
  }

  function formatBudgetDisplay(): string {
    if (!budget.trim()) return "—";
    const cleaned = budget.replace(/[^0-9.]/g, "");
    const num = parseFloat(cleaned);
    if (isNaN(num)) return `$${budget}`;
    return `$${num.toLocaleString()}`;
  }

  const stepsList = [
    { number: 1, label: "Trip Basics" },
    { number: 2, label: "Accommodation" },
    { number: 3, label: "Activities" },
    { number: 4, label: "Review" },
  ];

  return (
    <div className="min-h-screen bg-[#FAF8F5] text-stone-900 antialiased flex flex-col font-sans selection:bg-[#C6923B]/20 selection:text-[#885d1e]">
      {/* Top Header & Stepper */}
      <header className="w-full bg-[#FAF8F5] border-b border-stone-200/60 sticky top-0 z-30">
        <div className="max-w-5xl mx-auto px-4 py-4 sm:py-5 flex flex-col md:flex-row md:items-center justify-between gap-4">
          {/* Back link & Title */}
          <div className="flex items-center gap-3">
            <button
              type="button"
              onClick={handleBack}
              className="inline-flex items-center gap-1.5 text-xs sm:text-sm font-medium text-stone-600 hover:text-stone-950 transition-colors"
            >
              <svg className="w-4 h-4" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M10 19l-7-7m0 0l7-7m-7 7h18" />
              </svg>
              <span>Back</span>
            </button>
            <span className="text-stone-300">|</span>
            <span className="font-serif text-lg sm:text-xl text-stone-800 tracking-tight">Plan Your Trip</span>
          </div>

          {/* Stepper */}
          <div className="flex items-center justify-center flex-1 max-w-md mx-auto md:mx-0">
            <div className="flex items-center w-full justify-between relative">
              {/* Connecting progress lines background */}
              <div className="absolute top-4 left-6 right-6 h-0.5 bg-stone-200 -z-0" />
              <div
                className="absolute top-4 left-6 h-0.5 bg-[#C6923B] transition-all duration-300 -z-0"
                style={{
                  width: `${((Math.min(currentStep, 4) - 1) / 3) * 100}%`,
                  maxWidth: "calc(100% - 3rem)",
                }}
              />

              {stepsList.map((step) => {
                const isCompleted = currentStep > step.number;
                const isActive = currentStep === step.number;

                return (
                  <div
                    key={step.number}
                    className="flex flex-col items-center relative z-10 cursor-pointer group"
                    onClick={() => {
                      if (step.number < currentStep) {
                        setCurrentStep(step.number);
                      }
                    }}
                  >
                    <div
                      className={`w-8 h-8 rounded-full flex items-center justify-center text-xs font-semibold transition-all duration-200 ${isCompleted
                        ? "bg-[#C6923B] text-white shadow-xs"
                        : isActive
                          ? "bg-[#C6923B] text-white ring-4 ring-[#C6923B]/15 shadow-xs"
                          : "bg-white border border-stone-300 text-stone-400 group-hover:border-stone-400"
                        }`}
                    >
                      {isCompleted ? (
                        <svg className="w-4 h-4 text-white" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                          <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2.5} d="M5 13l4 4L19 7" />
                        </svg>
                      ) : (
                        step.number
                      )}
                    </div>
                    <span
                      className={`mt-1.5 text-[11px] sm:text-xs transition-colors whitespace-nowrap ${isActive
                        ? "font-semibold text-[#C6923B]"
                        : isCompleted
                          ? "font-medium text-[#C6923B]/90"
                          : "text-stone-400 font-normal"
                        }`}
                    >
                      {step.label}
                    </span>
                  </div>
                );
              })}
            </div>
          </div>
        </div>
      </header>

      {/* Main Content Area */}
      <main className="flex-1 max-w-3xl w-full mx-auto px-4 py-8 sm:py-12 flex flex-col justify-center">
        <div className="bg-white rounded-2xl border border-[#EAE6DF] shadow-xs p-6 sm:p-10 transition-all">
          {/* Unauthenticated Alert Banner */}
          {!authLoading && !currentUser && (
            <div className="mb-6 p-4 rounded-xl border border-amber-200 bg-amber-50/70 text-amber-900 flex flex-col sm:flex-row sm:items-center justify-between gap-3 animate-in fade-in shadow-xs">
              <div className="flex items-center gap-2.5">
                <svg className="w-5 h-5 text-[#C6923B] shrink-0" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M12 9v2m0 4h.01m-6.938 4h13.856c1.54 0 2.502-1.667 1.732-3L13.732 4c-.77-1.333-2.694-1.333-3.464 0L3.34 16c-.77 1.333.192 3 1.732 3z" />
                </svg>
                <div>
                  <p className="text-sm font-semibold text-stone-900">Sign in required to save</p>
                  <p className="text-xs text-stone-600">You must be logged in to create and save a trip to your account.</p>
                </div>
              </div>
              <div className="flex items-center gap-2 shrink-0">
                <Link
                  href="/login"
                  className="inline-flex items-center justify-center px-3.5 py-1.5 text-xs font-semibold rounded-lg bg-[#C6923B] text-white hover:bg-[#b08133] transition-colors shadow-xs"
                >
                  Log In
                </Link>
                <Link
                  href="/register"
                  className="inline-flex items-center justify-center px-3.5 py-1.5 text-xs font-semibold rounded-lg border border-stone-300 bg-white text-stone-700 hover:bg-stone-50 transition-colors"
                >
                  Sign Up
                </Link>
              </div>
            </div>
          )}

          {/* General Form Error */}
          {fieldErrors.general && (
            <div className="mb-6 p-3.5 bg-red-50 border border-red-200 text-red-800 text-xs sm:text-sm rounded-xl flex items-center gap-2 animate-in fade-in">
              <span>⚠️</span>
              <span className="font-medium">{fieldErrors.general}</span>
            </div>
          )}

          {/* STEP 1: TRIP BASICS */}
          {currentStep === 1 && (
            <div className="space-y-7 animate-in fade-in duration-200">
              <div>
                <h1 className="font-serif text-2xl sm:text-3xl font-normal text-stone-900 tracking-tight">
                  Trip Basics
                </h1>
                <p className="mt-1 text-xs sm:text-sm text-stone-500">
                  Start with the essentials — you can refine everything later.
                </p>
              </div>


              {/* Trip Type */}
              <div>
                <label className="block text-[11px] font-semibold text-stone-500 uppercase tracking-wider mb-2.5">
                  Trip Type
                </label>
                <div className="grid grid-cols-2 gap-3.5">
                  <button
                    type="button"
                    onClick={() => {
                      setTripType("destination");
                      setFieldErrors({});
                    }}
                    className={`flex items-center justify-center gap-2.5 py-3 px-4 rounded-xl border text-sm font-medium transition-all ${tripType === "destination"
                      ? "border-[#C6923B] bg-[#FDF9F2] text-[#A27228] shadow-xs ring-1 ring-[#C6923B]"
                      : "border-stone-200 bg-white text-stone-600 hover:border-stone-300 hover:bg-stone-50/50"
                      }`}
                  >
                    <svg className="w-4 h-4 text-current" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                      <path
                        strokeLinecap="round"
                        strokeLinejoin="round"
                        strokeWidth={1.8}
                        d="M17.657 16.657L13.414 20.9a1.998 1.998 0 01-2.827 0l-4.244-4.243a8 8 0 1111.314 0z"
                      />
                      <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={1.8} d="M15 11a3 3 0 11-6 0 3 3 0 016 0z" />
                    </svg>
                    <span>Destination Trip</span>
                  </button>

                  <button
                    type="button"
                    onClick={() => {
                      setTripType("road_trip");
                      setFieldErrors({});
                    }}
                    className={`flex items-center justify-center gap-2.5 py-3 px-4 rounded-xl border text-sm font-medium transition-all ${tripType === "road_trip"
                      ? "border-[#C6923B] bg-[#FDF9F2] text-[#A27228] shadow-xs ring-1 ring-[#C6923B]"
                      : "border-stone-200 bg-white text-stone-600 hover:border-stone-300 hover:bg-stone-50/50"
                      }`}
                  >
                    <svg className="w-4 h-4 text-current" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                      <path
                        strokeLinecap="round"
                        strokeLinejoin="round"
                        strokeWidth={1.8}
                        d="M8 17a2 2 0 100-4 2 2 0 000 4zm8 0a2 2 0 100-4 2 2 0 000 4zM4 17h1m10 0h1m2 0h2a1 1 0 001-1v-4a1 1 0 00-.293-.707l-3.414-3.414A1 1 0 0014.586 7H5a2 2 0 00-2 2v7a1 1 0 001 1h1"
                      />
                    </svg>
                    <span>Road Trip</span>
                  </button>
                </div>
              </div>

              {/* Trip Name */}
              <div>
                <label className="block text-[11px] font-semibold text-stone-500 uppercase tracking-wider mb-2">
                  Trip Name <span className="text-red-500">*</span>
                </label>
                <input
                  type="text"
                  value={tripName}
                  onChange={(e) => {
                    setTripName(e.target.value);
                    if (fieldErrors.name) {
                      setFieldErrors((prev) => ({ ...prev, name: undefined, general: undefined }));
                    }
                  }}
                  placeholder='e.g. "Summer in Spain"'
                  className={`w-full rounded-lg border bg-white px-3.5 py-2.5 text-sm text-stone-900 placeholder:text-stone-400 focus:outline-none transition-all ${
                    fieldErrors.name
                      ? "border-red-500 ring-2 ring-red-500/20"
                      : "border-stone-300 focus:border-[#C6923B] focus:ring-2 focus:ring-[#C6923B]/20"
                  }`}
                />
                {fieldErrors.name && (
                  <p className="text-xs text-red-600 mt-1.5 flex items-center gap-1 font-medium">
                    <span>⚠️</span>
                    <span>{fieldErrors.name}</span>
                  </p>
                )}
              </div>

              {/* Destination Trip: Primary Destination & Additional Stops */}
              {tripType === "destination" ? (
                <>
                  <div>
                    <label className="block text-[11px] font-semibold text-stone-500 uppercase tracking-wider mb-2">
                      Primary Destination
                    </label>
                    <input
                      type="text"
                      value={primaryDestination}
                      onChange={(e) => {
                        setPrimaryDestination(e.target.value);
                        if (fieldErrors.primaryDestination) {
                          setFieldErrors((prev) => ({ ...prev, primaryDestination: undefined, general: undefined }));
                        }
                      }}
                      placeholder="e.g. Barcelona, Spain"
                      className={`w-full rounded-lg border bg-white px-3.5 py-2.5 text-sm text-stone-900 placeholder:text-stone-400 focus:outline-none transition-all ${
                        fieldErrors.primaryDestination
                          ? "border-red-500 ring-2 ring-red-500/20"
                          : "border-stone-300 focus:border-[#C6923B] focus:ring-2 focus:ring-[#C6923B]/20"
                      }`}
                    />
                    {fieldErrors.primaryDestination && (
                      <p className="text-xs text-red-600 mt-1.5 flex items-center gap-1 font-medium">
                        <span>⚠️</span>
                        <span>{fieldErrors.primaryDestination}</span>
                      </p>
                    )}
                  </div>

                  <div>
                    <label className="block text-[11px] font-semibold text-stone-500 uppercase tracking-wider mb-2">
                      Additional Stops <span className="text-stone-400 font-normal">— optional</span>
                    </label>
                    <div className="flex gap-2">
                      <input
                        type="text"
                        value={stopInputText}
                        onChange={(e) => setStopInputText(e.target.value)}
                        onKeyDown={handleStopKeyDown}
                        placeholder="Add a place and press Enter"
                        className="flex-1 rounded-lg border border-stone-300 bg-white px-3.5 py-2.5 text-sm text-stone-900 placeholder:text-stone-400 focus:outline-none focus:border-[#C6923B] focus:ring-2 focus:ring-[#C6923B]/20 transition-all"
                      />
                      <button
                        type="button"
                        onClick={handleAddStop}
                        aria-label="Add stop"
                        className="w-10 h-10 rounded-lg bg-[#C6923B] hover:bg-[#B3802F] text-white flex items-center justify-center font-bold text-lg transition-colors shrink-0 shadow-xs"
                      >
                        +
                      </button>
                    </div>
                    {additionalStops.length > 0 && (
                      <div className="flex flex-wrap gap-2 mt-2.5">
                        {additionalStops.map((stop) => (
                          <span
                            key={stop}
                            className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full text-xs font-medium bg-[#FDF9F2] text-[#A27228] border border-[#C6923B]/30"
                          >
                            {stop}
                            <button
                              type="button"
                              onClick={() => handleRemoveStop(stop)}
                              className="hover:text-stone-900 text-stone-400 ml-0.5"
                              aria-label={`Remove ${stop}`}
                            >
                              ×
                            </button>
                          </span>
                        ))}
                      </div>
                    )}
                  </div>
                </>
              ) : (
                /* Road Trip: Starting City, Ending City & Stops Along The Way */
                <>
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                    <div>
                      <label className="block text-[11px] font-semibold text-stone-500 uppercase tracking-wider mb-2">
                        Starting City
                      </label>
                      <input
                        type="text"
                        value={startingCity}
                        onChange={(e) => {
                          setStartingCity(e.target.value);
                          if (fieldErrors.startingCity) {
                            setFieldErrors((prev) => ({ ...prev, startingCity: undefined, general: undefined }));
                          }
                        }}
                        placeholder="e.g. Nashville, TN"
                        className={`w-full rounded-lg border bg-white px-3.5 py-2.5 text-sm text-stone-900 placeholder:text-stone-400 focus:outline-none transition-all ${
                          fieldErrors.startingCity
                            ? "border-red-500 ring-2 ring-red-500/20"
                            : "border-stone-300 focus:border-[#C6923B] focus:ring-2 focus:ring-[#C6923B]/20"
                        }`}
                      />
                      {fieldErrors.startingCity && (
                        <p className="text-xs text-red-600 mt-1.5 flex items-center gap-1 font-medium">
                          <span>⚠️</span>
                          <span>{fieldErrors.startingCity}</span>
                        </p>
                      )}
                    </div>
                    <div>
                      <label className="block text-[11px] font-semibold text-stone-500 uppercase tracking-wider mb-2">
                        Ending City
                      </label>
                      <input
                        type="text"
                        value={endingCity}
                        onChange={(e) => {
                          setEndingCity(e.target.value);
                          if (fieldErrors.endingCity) {
                            setFieldErrors((prev) => ({ ...prev, endingCity: undefined, general: undefined }));
                          }
                        }}
                        placeholder="e.g. New Orleans, LA"
                        className={`w-full rounded-lg border bg-white px-3.5 py-2.5 text-sm text-stone-900 placeholder:text-stone-400 focus:outline-none transition-all ${
                          fieldErrors.endingCity
                            ? "border-red-500 ring-2 ring-red-500/20"
                            : "border-stone-300 focus:border-[#C6923B] focus:ring-2 focus:ring-[#C6923B]/20"
                        }`}
                      />
                      {fieldErrors.endingCity && (
                        <p className="text-xs text-red-600 mt-1.5 flex items-center gap-1 font-medium">
                          <span>⚠️</span>
                          <span>{fieldErrors.endingCity}</span>
                        </p>
                      )}
                    </div>
                  </div>

                  <div>
                    <label className="block text-[11px] font-semibold text-stone-500 uppercase tracking-wider mb-2">
                      Stops Along the Way <span className="text-stone-400 font-normal">— optional</span>
                    </label>
                    <div className="flex gap-2">
                      <input
                        type="text"
                        value={roadTripStopText}
                        onChange={(e) => setRoadTripStopText(e.target.value)}
                        onKeyDown={handleRoadTripStopKeyDown}
                        placeholder="Add a stop and press Enter"
                        className="flex-1 rounded-lg border border-stone-300 bg-white px-3.5 py-2.5 text-sm text-stone-900 placeholder:text-stone-400 focus:outline-none focus:border-[#C6923B] focus:ring-2 focus:ring-[#C6923B]/20 transition-all"
                      />
                      <button
                        type="button"
                        onClick={handleAddRoadTripStop}
                        aria-label="Add stop along the way"
                        className="w-10 h-10 rounded-lg bg-[#C6923B] hover:bg-[#B3802F] text-white flex items-center justify-center font-bold text-lg transition-colors shrink-0 shadow-xs"
                      >
                        +
                      </button>
                    </div>
                    {stopsAlongWay.length > 0 && (
                      <div className="flex flex-wrap gap-2 mt-2.5">
                        {stopsAlongWay.map((stop) => (
                          <span
                            key={stop}
                            className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full text-xs font-medium bg-[#FDF9F2] text-[#A27228] border border-[#C6923B]/30"
                          >
                            {stop}
                            <button
                              type="button"
                              onClick={() => handleRemoveRoadTripStop(stop)}
                              className="hover:text-stone-900 text-stone-400 ml-0.5"
                              aria-label={`Remove ${stop}`}
                            >
                              ×
                            </button>
                          </span>
                        ))}
                      </div>
                    )}
                  </div>

                  {/* Max Off-Path Distance */}
                  <div className="p-3.5 rounded-xl border border-stone-200 bg-stone-50/50 space-y-2.5">
                    <div className="flex items-center justify-between">
                      <div>
                        <div className="text-xs sm:text-sm font-medium text-stone-800">
                          Max Off-Path Detour
                        </div>
                        <div className="text-[11px] text-stone-500 mt-0.5 leading-snug">
                          Allowed detour distance off your route for stops and attractions
                        </div>
                      </div>
                      <span className="text-xs font-semibold text-[#C6923B] bg-white px-2.5 py-1 rounded-md border border-stone-200">
                        {maxOffPathMiles ? `${maxOffPathMiles} mi` : "15 mi"}
                      </span>
                    </div>
                    <div className="flex items-center gap-3 pt-1">
                      <input
                        type="range"
                        min="1"
                        max="50"
                        step="1"
                        value={maxOffPathMiles || "15"}
                        onChange={(e) => {
                          setMaxOffPathMiles(e.target.value);
                          if (fieldErrors.maxOffPathMiles) {
                            setFieldErrors((prev) => ({ ...prev, maxOffPathMiles: undefined, general: undefined }));
                          }
                        }}
                        className="flex-1 accent-[#C6923B] h-1.5 bg-stone-200 rounded-lg cursor-pointer"
                      />
                      <div className="relative w-20 shrink-0">
                        <input
                          type="number"
                          min="1"
                          max="50"
                          value={maxOffPathMiles}
                          onChange={(e) => {
                            const val = e.target.value;
                            setMaxOffPathMiles(val);
                            if (fieldErrors.maxOffPathMiles) {
                              setFieldErrors((prev) => ({ ...prev, maxOffPathMiles: undefined, general: undefined }));
                            }
                          }}
                          placeholder="15"
                          className={`w-full rounded-lg border bg-white px-2.5 py-1 text-center text-xs font-medium text-stone-900 focus:outline-none transition-all ${
                            fieldErrors.maxOffPathMiles
                              ? "border-red-500 ring-2 ring-red-500/20"
                              : "border-stone-300 focus:border-[#C6923B] focus:ring-1 focus:ring-[#C6923B]"
                          }`}
                        />
                        <span className="absolute right-2 top-1.5 text-[10px] text-stone-400 pointer-events-none">mi</span>
                      </div>
                    </div>
                    {fieldErrors.maxOffPathMiles && (
                      <p className="text-xs text-red-600 mt-1 flex items-center gap-1 font-medium">
                        <span>⚠️</span>
                        <span>{fieldErrors.maxOffPathMiles}</span>
                      </p>
                    )}
                    <div className="flex justify-between text-[10px] text-stone-400 px-0.5">
                      <span>1 mi (tight corridor)</span>
                      <span>25 mi</span>
                      <span>50 mi (broad search)</span>
                    </div>
                  </div>
                </>
              )}

              {/* Round Trip Toggle */}
              <div className="flex items-center justify-between p-3.5 rounded-xl border border-stone-200 bg-stone-50/50">
                <div>
                  <div className="text-xs sm:text-sm font-medium text-stone-800">Round Trip</div>
                  <div className="text-[11px] text-stone-500 mt-0.5 leading-snug">
                    {tripType === "road_trip"
                      ? "End your road trip back in your starting city"
                      : "Return to your starting destination"}
                  </div>
                </div>
                <button
                  type="button"
                  role="switch"
                  aria-checked={isRoundTrip}
                  onClick={() => {
                    const next = !isRoundTrip;
                    setIsRoundTrip(next);
                    if (next && tripType === "road_trip" && startingCity && !endingCity) {
                      setEndingCity(startingCity);
                      if (fieldErrors.endingCity) {
                        setFieldErrors((prev) => ({ ...prev, endingCity: undefined, general: undefined }));
                      }
                    }
                  }}
                  className={`relative inline-flex h-6 w-11 shrink-0 cursor-pointer rounded-full border-2 border-transparent transition-colors duration-200 ease-in-out focus:outline-none ${isRoundTrip ? "bg-[#C6923B]" : "bg-stone-300"
                    }`}
                >
                  <span
                    className={`pointer-events-none inline-block h-5 w-5 transform rounded-full bg-white shadow-xs ring-0 transition duration-200 ease-in-out ${isRoundTrip ? "translate-x-5" : "translate-x-0"
                      }`}
                  />
                </button>
              </div>

              {/* Departure & Return Dates */}
              <div>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                  <div>
                    <label className="block text-[11px] font-semibold text-stone-500 uppercase tracking-wider mb-2">
                      Departure Date <span className="text-red-500">*</span>
                    </label>
                    <input
                      type="date"
                      value={departureDate}
                      onChange={(e) => {
                        setDepartureDate(e.target.value);
                        if (fieldErrors.departureDate || fieldErrors.returnDate) {
                          setFieldErrors((prev) => ({
                            ...prev,
                            departureDate: undefined,
                            returnDate: undefined,
                            general: undefined,
                          }));
                        }
                      }}
                      className={`w-full rounded-lg border bg-white px-3.5 py-2.5 text-sm text-stone-900 placeholder:text-stone-400 focus:outline-none transition-all ${
                        fieldErrors.departureDate
                          ? "border-red-500 ring-2 ring-red-500/20"
                          : "border-stone-300 focus:border-[#C6923B] focus:ring-2 focus:ring-[#C6923B]/20"
                      }`}
                    />
                    {fieldErrors.departureDate && (
                      <p className="text-xs text-red-600 mt-1.5 flex items-center gap-1 font-medium">
                        <span>⚠️</span>
                        <span>{fieldErrors.departureDate}</span>
                      </p>
                    )}
                  </div>
                  <div>
                    <label className="block text-[11px] font-semibold text-stone-500 uppercase tracking-wider mb-2">
                      Return Date <span className="text-red-500">*</span>
                    </label>
                    <input
                      type="date"
                      value={returnDate}
                      onChange={(e) => {
                        setReturnDate(e.target.value);
                        if (fieldErrors.returnDate) {
                          setFieldErrors((prev) => ({ ...prev, returnDate: undefined, general: undefined }));
                        }
                      }}
                      className={`w-full rounded-lg border bg-white px-3.5 py-2.5 text-sm text-stone-900 placeholder:text-stone-400 focus:outline-none transition-all ${
                        fieldErrors.returnDate
                          ? "border-red-500 ring-2 ring-red-500/20"
                          : "border-stone-300 focus:border-[#C6923B] focus:ring-2 focus:ring-[#C6923B]/20"
                      }`}
                    />
                    {fieldErrors.returnDate && (
                      <p className="text-xs text-red-600 mt-1.5 flex items-center gap-1 font-medium">
                        <span>⚠️</span>
                        <span>{fieldErrors.returnDate}</span>
                      </p>
                    )}
                  </div>
                </div>
              </div>

              {/* Trip Style & Total Budget */}
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                <div>
                  <label className="block text-[11px] font-semibold text-stone-500 uppercase tracking-wider mb-2">
                    Trip Style
                  </label>
                  <div className="relative">
                    <select
                      value={tripStyle}
                      onChange={(e) => setTripStyle(e.target.value)}
                      className="w-full appearance-none rounded-lg border border-stone-300 bg-white px-3.5 py-2.5 pr-8 text-sm text-stone-900 focus:outline-none focus:border-[#C6923B] focus:ring-2 focus:ring-[#C6923B]/20 transition-all"
                    >
                      {STYLE_OPTIONS.map((opt) => (
                        <option key={opt.value} value={opt.value}>
                          {opt.label}
                        </option>
                      ))}
                    </select>
                    <div className="pointer-events-none absolute inset-y-0 right-0 flex items-center px-3 text-stone-400">
                      <svg className="w-4 h-4" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                        <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M19 9l-7 7-7-7" />
                      </svg>
                    </div>
                  </div>
                </div>

                <div>
                  <label className="block text-[11px] font-semibold text-stone-500 uppercase tracking-wider mb-2">
                    Total Budget <span className="text-red-500">*</span>
                  </label>
                  <div className="relative">
                    <span className="absolute inset-y-0 left-0 pl-3.5 flex items-center text-stone-400 text-sm font-medium">
                      $
                    </span>
                    <input
                      type="text"
                      value={budget}
                      onChange={(e) => {
                        setBudget(e.target.value);
                        if (fieldErrors.budget) {
                          setFieldErrors((prev) => ({ ...prev, budget: undefined, general: undefined }));
                        }
                      }}
                      placeholder="e.g. 4500"
                      className={`w-full rounded-lg border bg-white pl-8 pr-3.5 py-2.5 text-sm text-stone-900 placeholder:text-stone-400 focus:outline-none transition-all ${
                        fieldErrors.budget
                          ? "border-red-500 ring-2 ring-red-500/20"
                          : "border-stone-300 focus:border-[#C6923B] focus:ring-2 focus:ring-[#C6923B]/20"
                      }`}
                    />
                  </div>
                  {fieldErrors.budget && (
                    <p className="text-xs text-red-600 mt-1.5 flex items-center gap-1 font-medium">
                      <span>⚠️</span>
                      <span>{fieldErrors.budget}</span>
                    </p>
                  )}
                </div>
              </div>

              {/* Trip Pacing */}
              <div>
                <label className="block text-[11px] font-semibold text-stone-500 uppercase tracking-wider mb-2.5">
                  Trip Pacing
                </label>
                <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                  <button
                    type="button"
                    onClick={() => setPacing("relaxed")}
                    className={`p-3.5 rounded-xl border text-center transition-all ${pacing === "relaxed"
                      ? "border-[#C6923B] bg-[#FDF9F2] ring-1 ring-[#C6923B] shadow-xs"
                      : "border-stone-200 bg-white hover:border-stone-300"
                      }`}
                  >
                    <div className="font-semibold text-sm text-stone-900">Relaxed</div>
                    <div className="text-[11px] text-stone-500 mt-0.5 leading-snug">Few stops, lots of downtime</div>
                  </button>

                  <button
                    type="button"
                    onClick={() => setPacing("moderate")}
                    className={`p-3.5 rounded-xl border text-center transition-all ${pacing === "moderate"
                      ? "border-[#C6923B] bg-[#FDF9F2] ring-1 ring-[#C6923B] shadow-xs"
                      : "border-stone-200 bg-white hover:border-stone-300"
                      }`}
                  >
                    <div className="font-semibold text-sm text-stone-900">Moderate</div>
                    <div className="text-[11px] text-stone-500 mt-0.5 leading-snug">Balanced mix of activity and rest</div>
                  </button>

                  <button
                    type="button"
                    onClick={() => setPacing("packed")}
                    className={`p-3.5 rounded-xl border text-center transition-all ${pacing === "packed"
                      ? "border-[#C6923B] bg-[#FDF9F2] ring-1 ring-[#C6923B] shadow-xs"
                      : "border-stone-200 bg-white hover:border-stone-300"
                      }`}
                  >
                    <div className="font-semibold text-sm text-stone-900">Packed</div>
                    <div className="text-[11px] text-stone-500 mt-0.5 leading-snug">Maximize every day</div>
                  </button>
                </div>
              </div>
            </div>
          )}

          {/* STEP 2: ACCOMMODATION */}
          {currentStep === 2 && (
            <div className="space-y-7 animate-in fade-in duration-200">
              <div>
                <h1 className="font-serif text-2xl sm:text-3xl font-normal text-stone-900 tracking-tight">
                  Accommodation
                </h1>
                <p className="mt-1 text-xs sm:text-sm text-stone-500">
                  Where do you like to stay? Select all that apply.
                </p>
              </div>

              {/* Accommodation Tag Pills */}
              <div className="flex flex-wrap gap-2.5">
                {ACCOMMODATION_OPTIONS.map((option) => {
                  const isSelected = selectedAccommodations.includes(option);
                  return (
                    <button
                      key={option}
                      type="button"
                      onClick={() => toggleAccommodation(option)}
                      className={`px-4 py-2 rounded-lg text-xs sm:text-sm font-medium border transition-all ${isSelected
                        ? "border-[#C6923B] bg-[#FDF9F2] text-[#A27228] shadow-xs ring-1 ring-[#C6923B]"
                        : "border-stone-200 bg-white text-stone-700 hover:border-stone-300 hover:bg-stone-50/50"
                        }`}
                    >
                      {option}
                    </button>
                  );
                })}
              </div>

              {/* Specific Accommodation Requests */}
              <div className="pt-2">
                <label className="block text-[11px] font-semibold text-stone-500 uppercase tracking-wider mb-2">
                  Any Specific Accommodation Requests?
                </label>
                <textarea
                  rows={4}
                  value={accommodationRequests}
                  onChange={(e) => setAccommodationRequests(e.target.value)}
                  placeholder="e.g. prefer ocean-facing rooms, need accessible facilities..."
                  className="w-full rounded-lg border border-stone-300 bg-white px-3.5 py-2.5 text-sm text-stone-900 placeholder:text-stone-400 focus:outline-none focus:border-[#C6923B] focus:ring-2 focus:ring-[#C6923B]/20 transition-all resize-y"
                />
              </div>
            </div>
          )}

          {/* STEP 3: ACTIVITIES */}
          {currentStep === 3 && (
            <div className="space-y-7 animate-in fade-in duration-200">
              <div>
                <h1 className="font-serif text-2xl sm:text-3xl font-normal text-stone-900 tracking-tight">
                  Activities
                </h1>
                <p className="mt-1 text-xs sm:text-sm text-stone-500">
                  What do you want to do? We&apos;ll build your itinerary around these.
                </p>
              </div>

              {/* Activity Tag Pills */}
              <div className="flex flex-wrap gap-2.5">
                {ACTIVITY_OPTIONS.map((option) => {
                  const isSelected = selectedActivities.includes(option);
                  return (
                    <button
                      key={option}
                      type="button"
                      onClick={() => toggleActivity(option)}
                      className={`px-4 py-2 rounded-lg text-xs sm:text-sm font-medium border transition-all ${isSelected
                        ? "border-[#C6923B] bg-[#FDF9F2] text-[#A27228] shadow-xs ring-1 ring-[#C6923B]"
                        : "border-stone-200 bg-white text-stone-700 hover:border-stone-300 hover:bg-stone-50/50"
                        }`}
                    >
                      {option}
                    </button>
                  );
                })}
              </div>

              {/* Anything Else You'd Like to Include */}
              <div className="pt-2">
                <label className="block text-[11px] font-semibold text-stone-500 uppercase tracking-wider mb-2">
                  Anything Else You&apos;d Like to Include?
                </label>
                <textarea
                  rows={4}
                  value={activityRequests}
                  onChange={(e) => setActivityRequests(e.target.value)}
                  placeholder="e.g. a day trip to a nearby island, a concert, local markets..."
                  className="w-full rounded-lg border border-stone-300 bg-white px-3.5 py-2.5 text-sm text-stone-900 placeholder:text-stone-400 focus:outline-none focus:border-[#C6923B] focus:ring-2 focus:ring-[#C6923B]/20 transition-all resize-y"
                />
              </div>
            </div>
          )}

          {/* STEP 4: REVIEW */}
          {currentStep === 4 && (
            <div className="space-y-7 animate-in fade-in duration-200">
              <div>
                <h1 className="font-serif text-2xl sm:text-3xl font-normal text-stone-900 tracking-tight">
                  Review your trip
                </h1>
                <p className="mt-1 text-xs sm:text-sm text-stone-500">
                  Everything look good? Hit generate to build your itinerary.
                </p>
              </div>

              {/* Summary Card with Golden Banner */}
              <div className="rounded-xl border border-stone-200/90 overflow-hidden bg-white shadow-xs">
                {/* Golden Ochre Banner */}
                <div className="bg-[#C6923B] px-6 py-5 text-white">
                  <div className="text-[10px] font-semibold uppercase tracking-widest text-white/80">
                    {tripType === "destination" ? "Destination Trip" : "Road Trip"}
                  </div>
                  <div className="font-serif text-2xl font-normal mt-0.5 tracking-tight">
                    {tripName.trim() || "Untitled Trip"}
                  </div>
                </div>

                {/* Details Table */}
                <div className="p-6 divide-y divide-stone-100 text-xs sm:text-sm">
                  <div className="grid grid-cols-[140px_1fr] sm:grid-cols-[170px_1fr] py-3 text-stone-700">
                    <span className="text-stone-400 font-medium">Type</span>
                    <span className="font-medium text-stone-900">
                      {tripType === "destination" ? "Destination Trip" : "Road Trip"}
                    </span>
                  </div>

                  {tripType === "destination" ? (
                    <>
                      <div className="grid grid-cols-[140px_1fr] sm:grid-cols-[170px_1fr] py-3 text-stone-700">
                        <span className="text-stone-400 font-medium">Destination</span>
                        <span className="text-stone-900">{primaryDestination || "—"}</span>
                      </div>

                      <div className="grid grid-cols-[140px_1fr] sm:grid-cols-[170px_1fr] py-3 text-stone-700">
                        <span className="text-stone-400 font-medium">Additional Stops</span>
                        <span className="text-stone-900">
                          {additionalStops.length > 0 ? additionalStops.join(", ") : "—"}
                        </span>
                      </div>
                    </>
                  ) : (
                    <>
                      <div className="grid grid-cols-[140px_1fr] sm:grid-cols-[170px_1fr] py-3 text-stone-700">
                        <span className="text-stone-400 font-medium">Starting City</span>
                        <span className="text-stone-900">{startingCity || "—"}</span>
                      </div>

                      <div className="grid grid-cols-[140px_1fr] sm:grid-cols-[170px_1fr] py-3 text-stone-700">
                        <span className="text-stone-400 font-medium">Ending City</span>
                        <span className="text-stone-900">{endingCity || "—"}</span>
                      </div>

                      <div className="grid grid-cols-[140px_1fr] sm:grid-cols-[170px_1fr] py-3 text-stone-700">
                        <span className="text-stone-400 font-medium">Stops Along the Way</span>
                        <span className="text-stone-900">
                          {stopsAlongWay.length > 0 ? stopsAlongWay.join(", ") : "—"}
                        </span>
                      </div>

                      <div className="grid grid-cols-[140px_1fr] sm:grid-cols-[170px_1fr] py-3 text-stone-700">
                        <span className="text-stone-400 font-medium">Max Detour</span>
                        <span className="text-stone-900">
                          {maxOffPathMiles ? `${maxOffPathMiles} miles` : "15 miles (default)"}
                        </span>
                      </div>
                    </>
                  )}

                  <div className="grid grid-cols-[140px_1fr] sm:grid-cols-[170px_1fr] py-3 text-stone-700">
                    <span className="text-stone-400 font-medium">Dates</span>
                    <span className="text-stone-900">{formatDatesDisplay()}</span>
                  </div>

                  <div className="grid grid-cols-[140px_1fr] sm:grid-cols-[170px_1fr] py-3 text-stone-700">
                    <span className="text-stone-400 font-medium">Round Trip</span>
                    <span className="text-stone-900">{isRoundTrip ? "Yes" : "No"}</span>
                  </div>

                  <div className="grid grid-cols-[140px_1fr] sm:grid-cols-[170px_1fr] py-3 text-stone-700">
                    <span className="text-stone-400 font-medium">Style</span>
                    <span className="text-stone-900">{tripStyle || "—"}</span>
                  </div>

                  <div className="grid grid-cols-[140px_1fr] sm:grid-cols-[170px_1fr] py-3 text-stone-700">
                    <span className="text-stone-400 font-medium">Budget</span>
                    <span className="text-stone-900">{formatBudgetDisplay()}</span>
                  </div>

                  <div className="grid grid-cols-[140px_1fr] sm:grid-cols-[170px_1fr] py-3 text-stone-700">
                    <span className="text-stone-400 font-medium">Pacing</span>
                    <span className="text-stone-900 capitalize">{pacing || "—"}</span>
                  </div>

                  <div className="grid grid-cols-[140px_1fr] sm:grid-cols-[170px_1fr] py-3 text-stone-700">
                    <span className="text-stone-400 font-medium">Accommodation</span>
                    <span className="text-stone-900">
                      {selectedAccommodations.length > 0 ? selectedAccommodations.join(", ") : "—"}
                    </span>
                  </div>

                  <div className="grid grid-cols-[140px_1fr] sm:grid-cols-[170px_1fr] py-3 text-stone-700">
                    <span className="text-stone-400 font-medium">Activities</span>
                    <span className="text-stone-900">
                      {selectedActivities.length > 0 ? selectedActivities.join(", ") : "—"}
                    </span>
                  </div>
                </div>
              </div>

              {submitSuccess && (
                <div className="p-3.5 bg-emerald-50 border border-emerald-200 text-emerald-800 text-sm rounded-lg text-center animate-in fade-in">
                  Trip plan saved! Redirecting to your trips...
                </div>
              )}
            </div>
          )}


          {/* Card Footer Across All Steps */}
          <div className="mt-10 pt-6 border-t border-stone-100 flex items-center justify-between">
            {/* Left Action: Home on step 1, Back on step 2-4 */}
            {currentStep === 1 ? (
              <Link
                href="/trips"
                className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg border border-stone-200 bg-white text-stone-700 text-xs sm:text-sm font-medium hover:bg-stone-50 transition-colors"
              >
                <span>←</span>
                <span>Home</span>
              </Link>
            ) : (
              <button
                type="button"
                onClick={handleBack}
                className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg border border-stone-200 bg-white text-stone-700 text-xs sm:text-sm font-medium hover:bg-stone-50 transition-colors"
              >
                <span>←</span>
                <span>Back</span>
              </button>
            )}

            {/* Center: Pagination Dots */}
            <div className="flex items-center gap-1.5">
              {[1, 2, 3, 4].map((dot) => (
                <span
                  key={dot}
                  className={`transition-all duration-300 ${currentStep === dot
                    ? "w-6 h-1.5 bg-[#C6923B] rounded-full"
                    : "w-1.5 h-1.5 bg-stone-300 rounded-full"
                    }`}
                />
              ))}
            </div>

            {/* Right Action: Continue on steps 1-3, Open trip plan on step 4 */}
            {currentStep < 4 ? (
              <button
                type="button"
                onClick={handleNext}
                className="inline-flex items-center gap-1.5 px-6 py-2.5 rounded-lg bg-[#C6923B] hover:bg-[#B3802F] text-white text-xs sm:text-sm font-medium transition-colors shadow-xs"
              >
                <span>Continue</span>
                <span>→</span>
              </button>
            ) : (
              <button
                type="button"
                onClick={handleOpenTripPlan}
                disabled={isSubmitting}
                className="inline-flex items-center gap-1.5 px-6 py-2.5 rounded-lg bg-[#C6923B] hover:bg-[#B3802F] text-white text-xs sm:text-sm font-medium transition-colors shadow-xs disabled:opacity-60"
              >
                {isSubmitting ? (
                  <>
                    <svg className="animate-spin -ml-1 mr-2 h-4 w-4 text-white" fill="none" viewBox="0 0 24 24">
                      <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
                      <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8v8H4z" />
                    </svg>
                    <span>Generating...</span>
                  </>
                ) : (
                  <span>Open trip plan</span>
                )}
              </button>
            )}
          </div>
        </div>
      </main>
    </div>
  );
}
