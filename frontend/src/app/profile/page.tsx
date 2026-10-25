"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState, type FormEvent } from "react";
import { updatePassword, type User as FirebaseUser } from "firebase/auth";
import { FirebaseError } from "firebase/app";

import DeleteAccountSection from "@/components/account/DeleteAccountSection";
import GoogleLogo from "@/components/auth/GoogleLogo";
import { useAuth } from "@/context/AuthContext";
import {
  ApiError,
  authProviderLabel,
  isUsernameAvailable,
  updateProfile,
  type Pace,
  type User,
  type UserPreferences,
} from "@/lib/api";
import { routes } from "@/lib/routes";
import { normalizeUsername, USERNAME_HELP, USERNAME_TAKEN_MESSAGE, usernameFormatError } from "@/lib/username";
import { LocationMultiPicker, type VerifiedPlace } from "@/components/LocationPicker";

interface StyleOption {
  value: string;
  label: string;
  description: string;
  category: string;
}

const AVAILABLE_STYLES: StyleOption[] = [
  {
    value: "sightseeing",
    label: "Sightseeing",
    description: "Historic landmarks, scenic viewpoints, iconic architecture, and city highlights",
    category: "Classic",
  },
  {
    value: "museums",
    label: "Culture & Museums",
    description: "World-class art galleries, historical archives, museums, and exhibitions",
    category: "Cultural",
  },
  {
    value: "food",
    label: "Food & Dining",
    description: "Authentic local cuisines, street food markets, regional restaurants, and bakeries",
    category: "Culinary",
  },
  {
    value: "nature",
    label: "Nature & Outdoors",
    description: "National parks, mountain trails, botanical gardens, and scenic viewpoints",
    category: "Outdoors",
  },
  {
    value: "beaches",
    label: "Beaches & Coast",
    description: "Coastal drives, ocean beaches, seaside promenades, and swimming spots",
    category: "Outdoors",
  },
  {
    value: "relaxation",
    label: "Relaxation & Wellness",
    description: "Thermal spas, tranquil gardens, wellness centers, and peaceful pacing",
    category: "Leisure",
  },
  {
    value: "nightlife",
    label: "Nightlife & Social",
    description: "Evening entertainment, live music bars, night markets, and social clubs",
    category: "Entertainment",
  },
  {
    value: "adventure",
    label: "Adventure & Sports",
    description: "Outdoor expeditions, cycling routes, water sports, and thrill-seeking activities",
    category: "Active",
  },
  {
    value: "shopping",
    label: "Shopping & Markets",
    description: "Artisan boutiques, vintage flea markets, craft bazaars, and local goods",
    category: "Leisure",
  },
  {
    value: "roadside",
    label: "Roadside Stops",
    description: "Quirky highway attractions, scenic overlooks, and unique road trip pitstops",
    category: "Classic",
  },
  {
    value: "art",
    label: "Art & Architecture",
    description: "Public art installations, sculptures, iconic design landmarks, and indie studios",
    category: "Cultural",
  },
  {
    value: "history",
    label: "History & Heritage",
    description: "Ancient ruins, castles, heritage trails, and UNESCO World Heritage sites",
    category: "Cultural",
  },
];

const DEFAULT_STYLES = ["sightseeing", "museums"];

interface AccommodationOption {
  value: string;
  label: string;
  description: string;
}

const AVAILABLE_ACCOMMODATIONS: AccommodationOption[] = [
  {
    value: "Hotel",
    label: "Hotel",
    description: "Full-service hotels with daily housekeeping, front desk service, and standard amenities",
  },
  {
    value: "Boutique Inn",
    label: "Boutique Inn",
    description: "Intimate lodgings offering distinct local personality, boutique design, and charm",
  },
  {
    value: "Hostel",
    label: "Hostel",
    description: "Budget-friendly shared dorms or private rooms with social, community atmospheres",
  },
  {
    value: "Vacation Rental",
    label: "Vacation Rental",
    description: "Private apartments, flats, and villas with kitchen and home living essentials",
  },
  {
    value: "Camping",
    label: "Camping",
    description: "Traditional pitch-your-own-tent campsites in national parks, forests, and countryside",
  },
  {
    value: "Glamping",
    label: "Glamping",
    description: "Comfortable outdoor stays with furnished safari tents, yurts, domes, or treehouses",
  },
  {
    value: "Resort",
    label: "Resort",
    description: "All-in-one vacation destinations with pools, wellness spas, dining, and activities",
  },
  {
    value: "Bed & Breakfast",
    label: "Bed & Breakfast",
    description: "Cozy accommodations featuring homemade morning breakfast and local host hospitality",
  },
];

const AIRLINE_OPTIONS = [
  { label: "No Preference / Any Airline", value: "" },
  { label: "Delta Air Lines", value: "Delta Air Lines" },
  { label: "United Airlines", value: "United Airlines" },
  { label: "American Airlines", value: "American Airlines" },
  { label: "Southwest Airlines", value: "Southwest Airlines" },
  { label: "Alaska Airlines", value: "Alaska Airlines" },
  { label: "JetBlue Airways", value: "JetBlue Airways" },
  { label: "Spirit Airlines", value: "Spirit Airlines" },
  { label: "British Airways", value: "British Airways" },
  { label: "Air France", value: "Air France" },
  { label: "Lufthansa", value: "Lufthansa" },
  { label: "Emirates", value: "Emirates" },
  { label: "Qatar Airways", value: "Qatar Airways" },
  { label: "Air Canada", value: "Air Canada" },
  { label: "ANA (All Nippon Airways)", value: "ANA" },
  { label: "Singapore Airlines", value: "Singapore Airlines" },
  { label: "Qantas", value: "Qantas" },
];

const MIN_PASSWORD_LENGTH = 6;

interface ProfileEditorProps {
  profile: User;
  firebaseUser: FirebaseUser;
  refreshProfile: () => Promise<void>;
  sendPasswordReset: (email: string) => Promise<void>;
}

function ProfileEditor({
  profile,
  firebaseUser,
  refreshProfile,
  sendPasswordReset,
}: ProfileEditorProps) {
  const router = useRouter();

  const handleBack = () => {
    if (typeof window !== "undefined" && window.history.length > 1) {
      router.back();
    } else {
      router.push(routes.myTrips);
    }
  };

  // Tab state (supports direct linking to ?tab=preferences)
  const searchParams = useSearchParams();
  const tabParam = searchParams.get("tab");
  const [activeTab, setActiveTab] = useState<"username" | "preferences" | "password">(() => {
    if (tabParam === "preferences" || tabParam === "password") return tabParam;
    return "username";
  });

  useEffect(() => {
    const currentTab = searchParams.get("tab");
    if (currentTab === "preferences" || currentTab === "password" || currentTab === "username") {
      setActiveTab(currentTab);
    }
  }, [searchParams]);

  // Username form state initialized from profile
  const [usernameInput, setUsernameInput] = useState(profile.username);
  const [usernameError, setUsernameError] = useState<string | null>(null);
  const [usernameSuccess, setUsernameSuccess] = useState<string | null>(null);
  const [usernameSaving, setUsernameSaving] = useState(false);

  // Preferences form state initialized from profile
  const [selectedStyles, setSelectedStyles] = useState<string[]>(() => {
    const userStyles = profile.preferences?.styles;
    return userStyles && userStyles.length > 0 ? userStyles : DEFAULT_STYLES;
  });
  const [selectedPacing, setSelectedPacing] = useState<Pace>(
    () => profile.preferences?.pacing ?? "moderate",
  );
  const [selectedAccommodations, setSelectedAccommodations] = useState<string[]>(
    () => profile.preferences?.accommodations ?? [],
  );
  const [selectedAirline, setSelectedAirline] = useState<string>(
    () => profile.preferences?.preferredAirline ?? "",
  );
  const [selectedTempUnit, setSelectedTempUnit] = useState<"F" | "C">(() => {
    const prefUnit = profile.preferences?.temperatureUnit;
    if (prefUnit === "F" || prefUnit === "C") return prefUnit;
    if (typeof window !== "undefined") {
      const saved = localStorage.getItem("waypoint_temp_unit");
      if (saved === "C" || saved === "F") return saved;
    }
    return "F";
  });
  const [selectedExcludedLocations, setSelectedExcludedLocations] = useState<VerifiedPlace[]>(
    () => (profile.preferences?.excludedLocations ?? []) as VerifiedPlace[]
  );
  const [suggestTransport, setSuggestTransport] = useState<boolean>(
    () => profile.preferences?.suggestTransport ?? true
  );
  const [suggestHotels, setSuggestHotels] = useState<boolean>(
    () => profile.preferences?.suggestHotels ?? true
  );
  const [selectedExcludedStyles, setSelectedExcludedStyles] = useState<string[]>(
    () => profile.preferences?.excludedStyles ?? []
  );
  const [prefsSuccess, setPrefsSuccess] = useState<string | null>(null);
  const [prefsError, setPrefsError] = useState<string | null>(null);
  const [prefsSaving, setPrefsSaving] = useState(false);

  function handleTempUnitSelect(unit: "F" | "C") {
    setSelectedTempUnit(unit);
    if (typeof window !== "undefined") {
      try {
        localStorage.setItem("waypoint_temp_unit", unit);
        window.dispatchEvent(new CustomEvent("waypoint:temp-unit-change", { detail: unit }));
      } catch {
        // ignore storage errors
      }
    }
    setPrefsSuccess(null);
    setPrefsError(null);
  }

  // Password reset email state
  const [resetEmailSending, setResetEmailSending] = useState(false);
  const [resetEmailSuccess, setResetEmailSuccess] = useState<string | null>(null);
  const [resetEmailError, setResetEmailError] = useState<string | null>(null);

  // Direct password update state
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [passwordError, setPasswordError] = useState<string | null>(null);
  const [passwordSuccess, setPasswordSuccess] = useState<string | null>(null);
  const [passwordSaving, setPasswordSaving] = useState(false);

  // --- Handlers: Username ---
  async function handleUsernameSubmit(e: FormEvent) {
    e.preventDefault();
    setUsernameError(null);
    setUsernameSuccess(null);

    const normalized = normalizeUsername(usernameInput);
    if (normalized === profile.username) {
      setUsernameSuccess("Username is unchanged.");
      return;
    }

    const fmtError = usernameFormatError(normalized);
    if (fmtError) {
      setUsernameError(fmtError);
      return;
    }

    setUsernameSaving(true);
    try {
      const isAvailable = await isUsernameAvailable(normalized);
      if (!isAvailable) {
        setUsernameError(USERNAME_TAKEN_MESSAGE);
        return;
      }

      await updateProfile({ username: normalized });
      await refreshProfile();
      setUsernameSuccess("Username successfully updated!");
    } catch (err: unknown) {
      if (err instanceof ApiError && (err.code === "USERNAME_TAKEN" || err.code === "INVALID_USERNAME")) {
        setUsernameError(err.message);
      } else if (err instanceof Error) {
        setUsernameError(err.message || "Failed to update username. Please try again.");
      } else {
        setUsernameError("Failed to update username. Please try again.");
      }
    } finally {
      setUsernameSaving(false);
    }
  }

  // --- Handlers: Style Preferences ---
  function toggleStyle(styleValue: string) {
    if (selectedExcludedStyles.includes(styleValue)) return;
    setSelectedStyles((prev) =>
      prev.includes(styleValue) ? prev.filter((s) => s !== styleValue) : [...prev, styleValue],
    );
    setSelectedExcludedStyles((prev) => prev.filter((s) => s !== styleValue));
    setPrefsSuccess(null);
    setPrefsError(null);
  }

  function toggleExcludedStyle(styleValue: string) {
    if (selectedStyles.includes(styleValue)) return;
    setSelectedExcludedStyles((prev) =>
      prev.includes(styleValue) ? prev.filter((s) => s !== styleValue) : [...prev, styleValue],
    );
    setPrefsSuccess(null);
    setPrefsError(null);
  }

  function selectAllStyles() {
    setSelectedStyles(AVAILABLE_STYLES.map((s) => s.value).filter((s) => !selectedExcludedStyles.includes(s)));
    setPrefsSuccess(null);
  }

  function clearStyles() {
    setSelectedStyles([]);
    setPrefsSuccess(null);
  }

  function resetToDefaultStyles() {
    setSelectedStyles(DEFAULT_STYLES.filter((s) => !selectedExcludedStyles.includes(s)));
    setPrefsSuccess(null);
  }

  // --- Handlers: Accommodation Preferences ---
  function toggleAccommodation(accValue: string) {
    setSelectedAccommodations((prev) =>
      prev.includes(accValue) ? prev.filter((a) => a !== accValue) : [...prev, accValue],
    );
    setPrefsSuccess(null);
    setPrefsError(null);
  }

  function selectAllAccommodations() {
    setSelectedAccommodations(AVAILABLE_ACCOMMODATIONS.map((a) => a.value));
    setPrefsSuccess(null);
    setPrefsError(null);
  }

  function clearAccommodations() {
    setSelectedAccommodations([]);
    setPrefsSuccess(null);
    setPrefsError(null);
  }

  async function handlePreferencesSubmit(e: FormEvent) {
    e.preventDefault();
    setPrefsError(null);
    setPrefsSuccess(null);
    setPrefsSaving(true);

    try {
      const prefsPayload: UserPreferences = {
        styles: selectedStyles,
        pacing: selectedPacing,
        accommodations: selectedAccommodations,
        preferredAirline: selectedAirline || null,
        temperatureUnit: selectedTempUnit,
        excludedLocations: selectedExcludedLocations,
        suggestTransport,
        suggestHotels,
        excludedStyles: selectedExcludedStyles,
      };
      await updateProfile({ preferences: prefsPayload });
      if (typeof window !== "undefined") {
        try {
          localStorage.setItem("waypoint_temp_unit", selectedTempUnit);
          window.dispatchEvent(new CustomEvent("waypoint:temp-unit-change", { detail: selectedTempUnit }));
        } catch {
          // ignore storage errors
        }
      }
      await refreshProfile();
      setPrefsSuccess("Trip preferences saved! Your preferred temperature unit, styles, pacing, accommodations, airline, and excluded locations have been updated.");
    } catch (err: unknown) {
      if (err instanceof Error) {
        setPrefsError(err.message || "Failed to save preferences. Please try again.");
      } else {
        setPrefsError("Failed to save preferences. Please try again.");
      }
    } finally {
      setPrefsSaving(false);
    }
  }

  // --- Handlers: Password Reset Email ---
  async function handleSendResetEmail() {
    if (!firebaseUser.email) return;
    setResetEmailError(null);
    setResetEmailSuccess(null);
    setResetEmailSending(true);

    try {
      await sendPasswordReset(firebaseUser.email);
      setResetEmailSuccess(
        `Password reset email sent to ${firebaseUser.email}. Please check your inbox and spam folder.`,
      );
    } catch (err: unknown) {
      if (err instanceof FirebaseError) {
        if (err.code === "auth/too-many-requests") {
          setResetEmailError("Too many attempts. Please wait a moment before trying again.");
        } else {
          setResetEmailError(err.message);
        }
      } else {
        setResetEmailError("Failed to send password reset email. Please try again.");
      }
    } finally {
      setResetEmailSending(false);
    }
  }

  // --- Handlers: Direct Password Update ---
  async function handleDirectPasswordSubmit(e: FormEvent) {
    e.preventDefault();
    setPasswordError(null);
    setPasswordSuccess(null);

    if (!newPassword) {
      setPasswordError("Please enter a new password.");
      return;
    }
    if (newPassword.length < MIN_PASSWORD_LENGTH) {
      setPasswordError(`Password must be at least ${MIN_PASSWORD_LENGTH} characters long.`);
      return;
    }
    if (newPassword !== confirmPassword) {
      setPasswordError("Passwords do not match.");
      return;
    }

    setPasswordSaving(true);
    try {
      await updatePassword(firebaseUser, newPassword);
      setPasswordSuccess("Password updated successfully! You can use your new password next time you sign in.");
      setNewPassword("");
      setConfirmPassword("");
    } catch (err: unknown) {
      if (err instanceof FirebaseError) {
        if (err.code === "auth/requires-recent-login") {
          setPasswordError(
            "For security purposes, this operation requires recent authentication. Please sign out and sign in again, or use the 'Send Password Reset Email' option above.",
          );
        } else if (err.code === "auth/weak-password") {
          setPasswordError("The chosen password is too weak. Please use numbers and special characters.");
        } else {
          setPasswordError(err.message);
        }
      } else {
        setPasswordError("Failed to update password. Please try again.");
      }
    } finally {
      setPasswordSaving(false);
    }
  }

  return (
    <div className="flex-1 text-(color:--color-text-primary) antialiased font-sans selection:bg-(color:--color-accent)/20 selection:text-(color:--color-accent)">
      {/* Main Content */}
      <main className="wp-container wp-container--narrow py-8 sm:py-12">
        <button
          type="button"
          onClick={handleBack}
          className="mb-6 flex items-center gap-2 text-sm text-(color:--color-text-secondary) hover:text-(color:--color-text-primary) transition-colors cursor-pointer bg-transparent border-0 p-0"
          aria-label="Back"
        >
          <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" aria-hidden="true">
            <path d="M13 8H3M7 4 3 8l4 4" />
          </svg>
          <span>Back</span>
        </button>
        {/* Profile Header Hero */}
        <div className="bg-(color:--color-surface) rounded-3xl border border-(color:--color-border)/80 shadow-xs p-6 sm:p-8 mb-8">
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-6">
            <div className="flex items-center gap-4 sm:gap-5">
              <div className="wp-avatar shrink-0 font-display font-semibold" style={{ width: "4.5rem", height: "4.5rem", fontSize: "1.75rem" }}>
                {profile.username.charAt(0).toUpperCase()}
              </div>
              <div>
                <div className="flex items-center gap-2">
                  <h1 className="text-xl sm:text-2xl font-display text-(color:--color-text-primary) font-semibold tracking-tight">
                    {profile.username}
                  </h1>
                  <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-xs font-medium bg-(color:--color-surface-muted) text-(color:--color-text-primary) border border-(color:--color-border)">
                    {profile.authProvider === "google.com" ? (
                      <>
                        <GoogleLogo size={12} /> Google
                      </>
                    ) : (
                      <>
                        <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                          <rect width="20" height="16" x="2" y="4" rx="2" />
                          <path d="m22 7-8.97 5.7a1.94 1.94 0 0 1-2.06 0L2 7" />
                        </svg>
                        Email
                      </>
                    )}
                  </span>
                </div>
                <p className="mt-1 text-xs sm:text-sm text-(color:--color-text-secondary) font-normal">{profile.email}</p>
                <p className="mt-1 text-xs text-(color:--color-text-secondary)">
                  {selectedStyles.length} trip {selectedStyles.length === 1 ? "style" : "styles"} favored
                </p>
              </div>
            </div>

            <Link
              href="/trips/create"
              className="inline-flex items-center justify-center gap-2 px-4 py-2.5 rounded-xl bg-(color:--color-accent) hover:bg-(color:--color-accent-hover) text-(color:--color-on-accent) font-medium text-xs sm:text-sm transition-all shadow-xs self-start sm:self-auto"
            >
              <span>+</span>
              <span>New Itinerary</span>
            </Link>
          </div>

          {/* Tab Navigation Controls */}
          <div className="mt-8 pt-6 border-t border-(color:--color-border) flex flex-wrap gap-2">
            <button
              type="button"
              onClick={() => setActiveTab("username")}
              aria-pressed={activeTab === "username"}
              className="wp-chip inline-flex items-center gap-2"
            >
              <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                <path d="M19 21v-2a4 4 0 0 0-4-4H9a4 4 0 0 0-4 4v2" />
                <circle cx="12" cy="7" r="4" />
              </svg>
              Account & Username
            </button>
            <button
              type="button"
              onClick={() => setActiveTab("preferences")}
              aria-pressed={activeTab === "preferences"}
              className="wp-chip inline-flex items-center gap-2"
            >
              <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                <circle cx="12" cy="12" r="10" />
                <path d="m16 12-4-4-4 4M12 16V8" />
              </svg>
              Trip Preferences
              {selectedStyles.length > 0 && (
                <span className={`px-1.5 py-0.2 rounded-full text-[10px] font-semibold ${
                  activeTab === "preferences" ? "bg-(color:--color-surface)/20 text-(color:--color-on-accent)" : "bg-(color:--color-surface-muted) text-(color:--color-text-primary)"
                }`}>
                  {selectedStyles.length}
                </span>
              )}
            </button>
            <button
              type="button"
              onClick={() => setActiveTab("password")}
              aria-pressed={activeTab === "password"}
              className="wp-chip inline-flex items-center gap-2"
            >
              <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                <rect width="18" height="11" x="3" y="11" rx="2" ry="2" />
                <path d="M7 11V7a5 5 0 0 1 10 0v4" />
              </svg>
              Password & Security
            </button>
          </div>
        </div>

        {/* Tab 1: Username & Profile Details */}
        {activeTab === "username" && (
          <section className="bg-(color:--color-surface) rounded-3xl border border-(color:--color-border)/80 shadow-xs p-6 sm:p-8">
            <div className="mb-6">
              <h2 className="text-lg sm:text-xl font-display text-(color:--color-text-primary) font-semibold">Change Username</h2>
              <p className="mt-1 text-xs sm:text-sm text-(color:--color-text-secondary)">
                Your username is unique and visible on trip invites, member rosters, and shared itineraries.
              </p>
            </div>

            {usernameSuccess && (
              <div className="mb-6 p-4 rounded-xl bg-(color:--color-success-subtle) border border-(color:--color-success)/80 flex items-start gap-3 text-(color:--color-success) text-xs sm:text-sm">
                <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" className="text-(color:--color-success) shrink-0 mt-0.5">
                  <path d="M20 6L9 17l-5-5"/>
                </svg>
                <span>{usernameSuccess}</span>
              </div>
            )}

            {usernameError && (
              <div className="mb-6 p-4 rounded-xl bg-(color:--color-error-subtle) border border-(color:--color-error)/80 flex items-start gap-3 text-(color:--color-error) text-xs sm:text-sm">
                <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" className="text-(color:--color-error) shrink-0 mt-0.5">
                  <circle cx="12" cy="12" r="10"/>
                  <line x1="12" y1="8" x2="12" y2="12"/>
                  <line x1="12" y1="16" x2="12.01" y2="16"/>
                </svg>
                <span>{usernameError}</span>
              </div>
            )}

            <form onSubmit={handleUsernameSubmit} noValidate className="space-y-6 max-w-lg">
              <div>
                <label htmlFor="username-input" className="block text-xs sm:text-sm font-medium text-(color:--color-text-primary) mb-1.5">
                  Username
                </label>
                <div className="relative">
                  <span className="absolute left-3.5 top-1/2 -translate-y-1/2 text-(color:--color-text-secondary) text-sm">@</span>
                  <input
                    id="username-input"
                    type="text"
                    value={usernameInput}
                    onChange={(e) => {
                      setUsernameInput(e.target.value);
                      setUsernameError(null);
                      setUsernameSuccess(null);
                    }}
                    disabled={usernameSaving}
                    autoCapitalize="none"
                    autoComplete="username"
                    spellCheck={false}
                    className="w-full pl-8 pr-4 py-2.5 rounded-xl border border-(color:--color-border) bg-(color:--color-background)/50 text-(color:--color-text-primary) text-sm focus:outline-none focus:ring-2 focus:ring-(color:--color-focus) focus:border-transparent transition-all"
                    placeholder="traveler_jane"
                  />
                </div>
                <p className="mt-2 text-xs text-(color:--color-text-secondary) leading-relaxed">{USERNAME_HELP}</p>
              </div>

              <div className="pt-2 flex items-center gap-3">
                <button
                  type="submit"
                  disabled={usernameSaving || normalizeUsername(usernameInput) === profile.username}
                  className="inline-flex items-center gap-2 px-5 py-2.5 rounded-xl bg-(color:--color-accent) hover:bg-(color:--color-accent-hover) text-(color:--color-on-accent) text-xs sm:text-sm font-medium transition-all shadow-xs disabled:opacity-50 disabled:cursor-not-allowed"
                >
                  {usernameSaving ? (
                    <>
                      <div className="w-4 h-4 border-2 border-(color:--color-surface) border-t-transparent rounded-full animate-spin" />
                      <span>Saving...</span>
                    </>
                  ) : (
                    "Save Username"
                  )}
                </button>
                {normalizeUsername(usernameInput) !== profile.username && (
                  <button
                    type="button"
                    onClick={() => {
                      setUsernameInput(profile.username);
                      setUsernameError(null);
                      setUsernameSuccess(null);
                    }}
                    className="px-4 py-2.5 rounded-xl border border-(color:--color-border) text-(color:--color-text-secondary) hover:bg-(color:--color-background) text-xs sm:text-sm font-medium transition-all"
                  >
                    Reset
                  </button>
                )}
              </div>
            </form>

            <div className="mt-10 pt-6 border-t border-(color:--color-border)">
              <h3 className="text-sm font-medium text-(color:--color-text-primary) mb-2">Account Info</h3>
              <dl className="grid grid-cols-1 sm:grid-cols-2 gap-4 text-xs sm:text-sm">
                <div className="p-4 rounded-2xl bg-(color:--color-background)/80 border border-(color:--color-border)/60">
                  <dt className="text-(color:--color-text-secondary) font-normal">Registered Email</dt>
                  <dd className="mt-1 font-medium text-(color:--color-text-primary)">{profile.email}</dd>
                </div>
                <div className="p-4 rounded-2xl bg-(color:--color-background)/80 border border-(color:--color-border)/60">
                  <dt className="text-(color:--color-text-secondary) font-normal">Sign-in Method</dt>
                  <dd className="mt-1 font-medium text-(color:--color-text-primary) flex items-center gap-1.5">
                    {profile.authProvider === "google.com" ? (
                      <>
                        <GoogleLogo size={14} /> Google Account
                      </>
                    ) : (
                      `${authProviderLabel(profile.authProvider)} Account`
                    )}
                  </dd>
                </div>
              </dl>
            </div>
          </section>
        )}

        {/* Tab 2: Trip Preferences */}
        {activeTab === "preferences" && (
          <section className="bg-(color:--color-surface) rounded-3xl border border-(color:--color-border)/80 shadow-xs p-6 sm:p-8">
            <div className="mb-6">
              <h2 className="text-lg sm:text-xl font-display text-(color:--color-text-primary) font-semibold">
                Trip Preferences
              </h2>
              <p className="mt-1 text-xs sm:text-sm text-(color:--color-text-secondary)">
                Customize your travel defaults. Waypoint will automatically pre-fill these preferences when you create new itineraries.
              </p>
            </div>

            {prefsSuccess && (
              <div className="mb-6 p-4 rounded-xl bg-(color:--color-success-subtle) border border-(color:--color-success)/80 flex items-start gap-3 text-(color:--color-success) text-xs sm:text-sm">
                <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" className="text-(color:--color-success) shrink-0 mt-0.5">
                  <path d="M20 6L9 17l-5-5"/>
                </svg>
                <span>{prefsSuccess}</span>
              </div>
            )}

            {prefsError && (
              <div className="mb-6 p-4 rounded-xl bg-(color:--color-error-subtle) border border-(color:--color-error)/80 flex items-start gap-3 text-(color:--color-error) text-xs sm:text-sm">
                <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" className="text-(color:--color-error) shrink-0 mt-0.5">
                  <circle cx="12" cy="12" r="10"/>
                  <line x1="12" y1="8" x2="12" y2="12"/>
                  <line x1="12" y1="16" x2="12.01" y2="16"/>
                </svg>
                <span>{prefsError}</span>
              </div>
            )}

            <form onSubmit={handlePreferencesSubmit}>
              {/* 1. Temperature Unit Preference */}
              <div className="mb-8">
                <label className="block text-xs sm:text-sm font-semibold text-(color:--color-text-primary) mb-1">
                  Temperature Unit
                </label>
                <p className="text-xs text-(color:--color-text-secondary) mb-4">
                  Choose how temperatures and weather forecasts appear across your trip itineraries and calendars.
                </p>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 max-w-md">
                  <button
                    type="button"
                    onClick={() => handleTempUnitSelect("F")}
                    className={`p-4 rounded-2xl border text-left transition-all cursor-pointer ${
                      selectedTempUnit === "F"
                        ? "border-(color:--color-accent) bg-(color:--color-accent-subtle) ring-1 ring-(color:--color-focus) shadow-xs"
                        : "border-(color:--color-border)/80 bg-(color:--color-background)/50 hover:bg-(color:--color-background)"
                    }`}
                  >
                    <div className="flex items-center justify-between">
                      <div className="font-semibold text-sm text-(color:--color-text-primary)">Fahrenheit (°F)</div>
                      <span className="text-xs font-bold text-(color:--color-accent) bg-(color:--color-accent)/15 px-2 py-0.5 rounded-full">°F</span>
                    </div>
                    <div className="text-xs text-(color:--color-text-secondary) mt-1 leading-snug">Standard US temperature format</div>
                  </button>
                  <button
                    type="button"
                    onClick={() => handleTempUnitSelect("C")}
                    className={`p-4 rounded-2xl border text-left transition-all cursor-pointer ${
                      selectedTempUnit === "C"
                        ? "border-(color:--color-accent) bg-(color:--color-accent-subtle) ring-1 ring-(color:--color-focus) shadow-xs"
                        : "border-(color:--color-border)/80 bg-(color:--color-background)/50 hover:bg-(color:--color-background)"
                    }`}
                  >
                    <div className="flex items-center justify-between">
                      <div className="font-semibold text-sm text-(color:--color-text-primary)">Celsius (°C)</div>
                      <span className="text-xs font-bold text-(color:--color-accent) bg-(color:--color-accent)/15 px-2 py-0.5 rounded-full">°C</span>
                    </div>
                    <div className="text-xs text-(color:--color-text-secondary) mt-1 leading-snug">Standard metric temperature format</div>
                  </button>
                </div>
              </div>

              {/* 2. Preferred Airline */}
              <div className="mb-8 pt-6 border-t border-(color:--color-border)">
                <label className="block text-xs sm:text-sm font-semibold text-(color:--color-text-primary) mb-1">
                  Preferred Airline
                </label>
                <p className="text-xs text-(color:--color-text-secondary) mb-3">
                  Specify a preferred airline for flight discovery and booking. This will automatically pre-fill when you create a new trip.
                </p>
                <div className="relative max-w-md">
                  <select
                    value={selectedAirline}
                    onChange={(e) => {
                      setSelectedAirline(e.target.value);
                      setPrefsSuccess(null);
                    }}
                    className="w-full appearance-none rounded-xl border border-(color:--color-border) bg-(color:--color-surface) px-4 py-2.5 pr-10 text-xs sm:text-sm text-(color:--color-text-primary) focus:outline-none focus:border-(color:--color-accent) focus:ring-2 focus:ring-(color:--color-focus)/20 transition-all cursor-pointer"
                  >
                    {AIRLINE_OPTIONS.map((airline) => (
                      <option key={airline.value} value={airline.value}>
                        {airline.label}
                      </option>
                    ))}
                  </select>
                  <div className="pointer-events-none absolute inset-y-0 right-0 flex items-center pr-3.5 text-(color:--color-text-secondary)">
                    <svg className="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                      <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M19 9l-7 7-7-7" />
                    </svg>
                  </div>
                </div>
              </div>

              {/* 2. Default Trip Pacing */}
              <div className="mb-8 pt-6 border-t border-(color:--color-border)">
                <label className="block text-xs sm:text-sm font-semibold text-(color:--color-text-primary) mb-1">
                  Default Trip Pacing
                </label>
                <p className="text-xs text-(color:--color-text-secondary) mb-4">
                  How full do you like your travel days? This sets the initial pacing on the trip creation page.
                </p>
                <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                  <button
                    type="button"
                    onClick={() => {
                      setSelectedPacing("relaxed");
                      setPrefsSuccess(null);
                    }}
                    className={`p-4 rounded-2xl border text-left transition-all ${
                      selectedPacing === "relaxed"
                        ? "border-(color:--color-accent) bg-(color:--color-accent-subtle) ring-1 ring-(color:--color-focus) shadow-xs"
                        : "border-(color:--color-border)/80 bg-(color:--color-background)/50 hover:bg-(color:--color-background)"
                    }`}
                  >
                    <div className="font-semibold text-sm text-(color:--color-text-primary)">Relaxed</div>
                    <div className="text-xs text-(color:--color-text-secondary) mt-1 leading-snug">Few stops, plenty of downtime</div>
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      setSelectedPacing("moderate");
                      setPrefsSuccess(null);
                    }}
                    className={`p-4 rounded-2xl border text-left transition-all ${
                      selectedPacing === "moderate"
                        ? "border-(color:--color-accent) bg-(color:--color-accent-subtle) ring-1 ring-(color:--color-focus) shadow-xs"
                        : "border-(color:--color-border)/80 bg-(color:--color-background)/50 hover:bg-(color:--color-background)"
                    }`}
                  >
                    <div className="font-semibold text-sm text-(color:--color-text-primary)">Moderate</div>
                    <div className="text-xs text-(color:--color-text-secondary) mt-1 leading-snug">Balanced mix of activity and rest</div>
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      setSelectedPacing("packed");
                      setPrefsSuccess(null);
                    }}
                    className={`p-4 rounded-2xl border text-left transition-all ${
                      selectedPacing === "packed"
                        ? "border-(color:--color-accent) bg-(color:--color-accent-subtle) ring-1 ring-(color:--color-focus) shadow-xs"
                        : "border-(color:--color-border)/80 bg-(color:--color-background)/50 hover:bg-(color:--color-background)"
                    }`}
                  >
                    <div className="font-semibold text-sm text-(color:--color-text-primary)">Packed</div>
                    <div className="text-xs text-(color:--color-text-secondary) mt-1 leading-snug">Maximize sightseeing every day</div>
                  </button>
                </div>
              </div>

              {/* 3. Accommodation Preferences */}
              <div className="mb-8 pt-6 border-t border-(color:--color-border)">
                <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 mb-4">
                  <div>
                    <label className="block text-xs sm:text-sm font-semibold text-(color:--color-text-primary)">
                      Accommodation Preferences
                    </label>
                    <p className="mt-0.5 text-xs text-(color:--color-text-secondary)">
                      Where do you prefer to stay? These choices will automatically pre-fill when you create a new trip.
                    </p>
                  </div>
                  <div className="flex items-center gap-2 text-xs">
                    <button
                      type="button"
                      onClick={selectAllAccommodations}
                      className="px-2.5 py-1.5 rounded-lg border border-(color:--color-border) text-(color:--color-text-secondary) hover:bg-(color:--color-background) font-medium transition-all"
                    >
                      Select All
                    </button>
                    <button
                      type="button"
                      onClick={clearAccommodations}
                      className="px-2.5 py-1.5 rounded-lg border border-(color:--color-border) text-(color:--color-text-secondary) hover:bg-(color:--color-background) font-medium transition-all"
                    >
                      Clear All
                    </button>
                  </div>
                </div>

                <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-4 gap-3">
                  {AVAILABLE_ACCOMMODATIONS.map((opt) => {
                    const isChecked = selectedAccommodations.includes(opt.value);
                    return (
                      <button
                        type="button"
                        key={opt.value}
                        onClick={() => toggleAccommodation(opt.value)}
                        className={`text-left p-3.5 rounded-2xl border transition-all relative flex flex-col justify-between ${
                          isChecked
                            ? "bg-(color:--color-accent-subtle) border-(color:--color-accent) shadow-xs ring-1 ring-(color:--color-focus)"
                            : "bg-(color:--color-background)/50 hover:bg-(color:--color-background) border-(color:--color-border)/80 hover:border-(color:--color-border)"
                        }`}
                      >
                        <div className="flex items-start justify-between gap-2 mb-1.5">
                          <h3 className={`text-sm font-semibold ${isChecked ? "text-(color:--color-accent)" : "text-(color:--color-text-primary)"}`}>
                            {opt.label}
                          </h3>
                          <div
                            className={`w-4 h-4 rounded flex items-center justify-center transition-colors shrink-0 mt-0.5 ${
                              isChecked
                                ? "bg-(color:--color-accent) text-(color:--color-on-accent)"
                                : "border border-(color:--color-border) bg-(color:--color-surface)"
                            }`}
                          >
                            {isChecked && (
                              <svg width="10" height="10" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="3">
                                <path d="M20 6L9 17l-5-5"/>
                              </svg>
                            )}
                          </div>
                        </div>
                        <p className="text-xs text-(color:--color-text-secondary) leading-relaxed">
                          {opt.description}
                        </p>
                      </button>
                    );
                  })}
                </div>
              </div>

              {/* 4. Trip Style Preferences */}
              <div className="mb-8 pt-6 border-t border-(color:--color-border)">
                <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 mb-4">
                  <div>
                    <label className="block text-xs sm:text-sm font-semibold text-(color:--color-text-primary)">
                      Trip Style Preferences
                    </label>
                    <p className="mt-0.5 text-xs text-(color:--color-text-secondary)">
                      Select your default travel styles. Waypoint customizes recommendations, landmark ranking, and meal spots around these preferences.
                    </p>
                  </div>

                  <div className="flex items-center gap-2 text-xs">
                    <button
                      type="button"
                      onClick={selectAllStyles}
                      className="px-2.5 py-1.5 rounded-lg border border-(color:--color-border) text-(color:--color-text-secondary) hover:bg-(color:--color-background) font-medium transition-all"
                    >
                      Select All
                    </button>
                    <button
                      type="button"
                      onClick={clearStyles}
                      className="px-2.5 py-1.5 rounded-lg border border-(color:--color-border) text-(color:--color-text-secondary) hover:bg-(color:--color-background) font-medium transition-all"
                    >
                      Clear All
                    </button>
                    <button
                      type="button"
                      onClick={resetToDefaultStyles}
                      className="px-2.5 py-1.5 rounded-lg border border-(color:--color-border) text-(color:--color-text-secondary) hover:bg-(color:--color-background) font-medium transition-all"
                    >
                      Defaults
                    </button>
                  </div>
                </div>

                <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 gap-3.5">
                  {AVAILABLE_STYLES.map((opt) => {
                    const isChecked = selectedStyles.includes(opt.value);
                    const isExcluded = selectedExcludedStyles.includes(opt.value);
                    return (
                      <button
                        type="button"
                        key={opt.value}
                        disabled={isExcluded}
                        onClick={() => toggleStyle(opt.value)}
                        className={`text-left p-4 rounded-2xl border transition-all relative flex flex-col justify-between ${
                          isExcluded
                            ? "opacity-40 bg-(color:--color-surface-muted)/80 border-(color:--color-border) text-(color:--color-text-secondary) cursor-not-allowed select-none"
                            : isChecked
                            ? "bg-(color:--color-accent-subtle) border-(color:--color-accent) shadow-xs ring-1 ring-(color:--color-focus)"
                            : "bg-(color:--color-background)/50 hover:bg-(color:--color-background) border-(color:--color-border)/80 hover:border-(color:--color-border)"
                        }`}
                      >
                        <div className="flex items-start justify-between gap-2 mb-2">
                          <span className="text-xs font-semibold uppercase tracking-wider text-(color:--color-text-secondary)">
                            {opt.category}
                          </span>
                          <div
                            className={`w-5 h-5 rounded-md flex items-center justify-center transition-colors ${
                              isExcluded
                                ? "border border-(color:--color-border) bg-(color:--color-surface-muted) text-(color:--color-text-secondary) text-xs font-bold"
                                : isChecked
                                ? "bg-(color:--color-accent) text-(color:--color-on-accent)"
                                : "border border-(color:--color-border) bg-(color:--color-surface)"
                            }`}
                          >
                            {isExcluded ? (
                              "—"
                            ) : isChecked ? (
                              <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="3">
                                <path d="M20 6L9 17l-5-5"/>
                              </svg>
                            ) : null}
                          </div>
                        </div>
                        <div>
                          <h3 className={`text-sm font-semibold mb-1 ${isExcluded ? "text-(color:--color-text-secondary)" : isChecked ? "text-(color:--color-accent)" : "text-(color:--color-text-primary)"}`}>
                            {opt.label}
                          </h3>
                          <p className="text-xs text-(color:--color-text-secondary) line-clamp-2 leading-relaxed">
                            {opt.description}
                          </p>
                        </div>
                      </button>
                    );
                  })}
                </div>
              </div>

              {/* Trip Styles to Not Recommend */}
              <div className="mb-8 pt-6 border-t border-(color:--color-border)">
                <div className="flex items-center justify-between mb-4">
                  <div>
                    <div className="flex items-center gap-1.5">
                      <svg width="12" height="12" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="2.2" className="text-(color:--color-text-secondary) shrink-0">
                        <path d="M4 4l8 8M12 4l-8 8" />
                      </svg>
                      <h3 className="text-xs sm:text-sm font-semibold text-(color:--color-text-primary)">
                        Trip Styles & Activities to Not Recommend
                      </h3>
                    </div>
                    <p className="mt-0.5 text-xs text-(color:--color-text-secondary)">
                      Styles and activities you want Waypoint to avoid suggesting on your trips.
                    </p>
                  </div>
                  {selectedExcludedStyles.length > 0 && (
                    <button
                      type="button"
                      onClick={() => setSelectedExcludedStyles([])}
                      className="text-xs text-(color:--color-text-secondary) hover:text-(color:--color-text-secondary) transition-colors"
                    >
                      Clear all
                    </button>
                  )}
                </div>

                <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 gap-3.5">
                  {AVAILABLE_STYLES.map((opt) => {
                    const isExcluded = selectedExcludedStyles.includes(opt.value);
                    const isSelected = selectedStyles.includes(opt.value);
                    return (
                      <button
                        type="button"
                        key={opt.value}
                        disabled={isSelected}
                        onClick={() => toggleExcludedStyle(opt.value)}
                        className={`text-left p-4 rounded-2xl border transition-all relative flex flex-col justify-between ${
                          isSelected
                            ? "opacity-40 bg-(color:--color-surface-muted)/80 border-(color:--color-border) text-(color:--color-text-secondary) cursor-not-allowed select-none"
                            : isExcluded
                            ? "bg-rose-50/60 border-rose-300 shadow-xs ring-1 ring-rose-400"
                            : "bg-(color:--color-background)/50 hover:bg-(color:--color-background) border-(color:--color-border)/80 hover:border-(color:--color-border)"
                        }`}
                      >
                        <div className="flex items-start justify-between gap-2 mb-2">
                          <span className="text-xs font-semibold uppercase tracking-wider text-(color:--color-text-secondary)">
                            {opt.category}
                          </span>
                          <div
                            className={`w-5 h-5 rounded-md flex items-center justify-center transition-colors text-xs font-bold ${
                              isSelected
                                ? "border border-(color:--color-border) bg-(color:--color-surface-muted) text-(color:--color-text-secondary)"
                                : isExcluded
                                ? "bg-rose-600 text-(color:--color-on-accent)"
                                : "border border-(color:--color-border) bg-(color:--color-surface) text-(color:--color-text-secondary)"
                            }`}
                          >
                            {isSelected ? "—" : isExcluded ? "✕" : ""}
                          </div>
                        </div>
                        <div>
                          <h3 className={`text-sm font-semibold mb-1 ${isSelected ? "text-(color:--color-text-secondary)" : isExcluded ? "text-rose-900" : "text-(color:--color-text-primary)"}`}>
                            {opt.label}
                          </h3>
                          <p className="text-xs text-(color:--color-text-secondary) line-clamp-2 leading-relaxed">
                            {opt.description}
                          </p>
                        </div>
                      </button>
                    );
                  })}
                </div>
              </div>

              {/* 5. Travel & Hotel Suggestions */}
              <div className="mb-8 pt-6 border-t border-(color:--color-border)">
                <div className="mb-4">
                  <h3 className="text-xs sm:text-sm font-semibold text-(color:--color-text-primary)">
                    Travel & Hotel Suggestions
                  </h3>
                  <p className="mt-0.5 text-xs text-(color:--color-text-secondary)">
                    Control whether Waypoint suggests flights and hotel accommodations. These defaults will automatically prefill when you create a new trip.
                  </p>
                </div>

                <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                  {/* Flight Suggestions Toggle */}
                  <div className="flex items-center justify-between p-4 rounded-2xl border border-(color:--color-border)/80 bg-(color:--color-background)/50">
                    <div className="pr-4">
                      <div className="font-semibold text-sm text-(color:--color-text-primary) flex items-center gap-1.5">
                        <span>✈️</span>
                        <span>Travel (Flight) Suggestions</span>
                      </div>
                      <div className="text-xs text-(color:--color-text-secondary) mt-1 leading-snug">
                        {suggestTransport
                          ? "Suggested flight bookings and transit enabled"
                          : "Flight and travel suggestions disabled"}
                      </div>
                    </div>
                    <button
                      type="button"
                      role="switch"
                      aria-checked={suggestTransport}
                      onClick={() => {
                        setSuggestTransport((prev) => !prev);
                        setPrefsSuccess(null);
                      }}
                      className={`relative inline-flex h-6 w-11 shrink-0 cursor-pointer rounded-full border-2 border-transparent transition-colors duration-200 ease-in-out focus:outline-none ${
                        suggestTransport ? "bg-(color:--color-accent)" : "bg-(color:--color-border)"
                      }`}
                    >
                      <span
                        className={`pointer-events-none inline-block h-5 w-5 transform rounded-full bg-(color:--color-surface) shadow-xs ring-0 transition duration-200 ease-in-out ${
                          suggestTransport ? "translate-x-5" : "translate-x-0"
                        }`}
                      />
                    </button>
                  </div>

                  {/* Hotel Suggestions Toggle */}
                  <div className="flex items-center justify-between p-4 rounded-2xl border border-(color:--color-border)/80 bg-(color:--color-background)/50">
                    <div className="pr-4">
                      <div className="font-semibold text-sm text-(color:--color-text-primary) flex items-center gap-1.5">
                        <span>🏨</span>
                        <span>Hotel (Accommodation) Suggestions</span>
                      </div>
                      <div className="text-xs text-(color:--color-text-secondary) mt-1 leading-snug">
                        {suggestHotels
                          ? "Suggested hotel bookings and stays enabled"
                          : "Hotel and accommodation suggestions disabled"}
                      </div>
                    </div>
                    <button
                      type="button"
                      role="switch"
                      aria-checked={suggestHotels}
                      onClick={() => {
                        setSuggestHotels((prev) => !prev);
                        setPrefsSuccess(null);
                      }}
                      className={`relative inline-flex h-6 w-11 shrink-0 cursor-pointer rounded-full border-2 border-transparent transition-colors duration-200 ease-in-out focus:outline-none ${
                        suggestHotels ? "bg-(color:--color-accent)" : "bg-(color:--color-border)"
                      }`}
                    >
                      <span
                        className={`pointer-events-none inline-block h-5 w-5 transform rounded-full bg-(color:--color-surface) shadow-xs ring-0 transition duration-200 ease-in-out ${
                          suggestHotels ? "translate-x-5" : "translate-x-0"
                        }`}
                      />
                    </button>
                  </div>
                </div>
              </div>

              {/* Excluded Locations / Do Not Suggest */}
              <div className="pt-6 border-t border-(color:--color-border)/80">
                <div className="mb-4">
                  <div className="flex items-center gap-2">
                    <svg width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="2.2" className="text-(color:--color-text-secondary) shrink-0">
                      <path d="M4 4l8 8M12 4l-8 8" />
                    </svg>
                    <h3 className="text-sm sm:text-base font-semibold text-(color:--color-text-primary)">
                      Locations to Not Suggest
                    </h3>
                  </div>
                  <p className="mt-1 text-xs sm:text-sm text-(color:--color-text-secondary)">
                    Default locations to avoid suggesting on trips. When you create a new trip, these locations will be automatically prefilled.
                  </p>
                </div>
                <LocationMultiPicker
                  label="Add default location to not suggest"
                  placeholder="Search places or cities to avoid..."
                  places={selectedExcludedLocations}
                  onAddPlace={(place) => {
                    if (!selectedExcludedLocations.some((p) => p.placeId === place.placeId)) {
                      setSelectedExcludedLocations((prev) => [...prev, place]);
                    }
                  }}
                  onRemovePlace={(placeId) => {
                    setSelectedExcludedLocations((prev) => prev.filter((p) => p.placeId !== placeId));
                  }}
                />
              </div>

              <div className="flex items-center justify-between pt-4 border-t border-(color:--color-border)">
                <span className="text-xs sm:text-sm text-(color:--color-text-secondary) font-medium">
                  {selectedStyles.length} styles • {selectedAccommodations.length} accommodations
                  {selectedAirline ? ` • ${selectedAirline}` : ""}
                  {selectedExcludedStyles.length > 0 ? ` • ${selectedExcludedStyles.length} styles excluded` : ""}
                  {selectedExcludedLocations.length > 0 ? ` • ${selectedExcludedLocations.length} locations excluded` : ""}
                </span>
                <button
                  type="submit"
                  disabled={prefsSaving}
                  className="inline-flex items-center gap-2 px-6 py-2.5 rounded-xl bg-(color:--color-accent) hover:bg-(color:--color-accent-hover) text-(color:--color-on-accent) text-xs sm:text-sm font-medium transition-all shadow-xs disabled:opacity-50"
                >
                  {prefsSaving ? (
                    <>
                      <div className="w-4 h-4 border-2 border-(color:--color-surface) border-t-transparent rounded-full animate-spin" />
                      <span>Saving Preferences...</span>
                    </>
                  ) : (
                    "Save Preferences"
                  )}
                </button>
              </div>
            </form>
          </section>
        )}

        {/* Tab 3: Password & Security */}
        {activeTab === "password" && (
          <section className="bg-(color:--color-surface) rounded-3xl border border-(color:--color-border)/80 shadow-xs p-6 sm:p-8">
            <div className="mb-6">
              <h2 className="text-lg sm:text-xl font-display text-(color:--color-text-primary) font-semibold">
                Password & Security
              </h2>
              <p className="mt-1 text-xs sm:text-sm text-(color:--color-text-secondary)">
                Manage your credentials, trigger a password reset email, or update your password.
              </p>
            </div>

            {profile.authProvider === "google.com" ? (
              <div className="p-6 rounded-2xl bg-(color:--color-background) border border-(color:--color-border)/80 flex items-start gap-4">
                <div className="p-3 bg-(color:--color-surface) rounded-xl shadow-xs border border-(color:--color-border)/60">
                  <GoogleLogo size={24} />
                </div>
                <div>
                  <h3 className="text-sm font-semibold text-(color:--color-text-primary)">Linked with Google</h3>
                  <p className="mt-1 text-xs sm:text-sm text-(color:--color-text-secondary) leading-relaxed">
                    You sign in with your Google Account ({profile.email}). Passwords and two-factor authentication are managed through your Google security settings.
                  </p>
                  <a
                    href="https://myaccount.google.com/security"
                    target="_blank"
                    rel="noopener noreferrer"
                    className="inline-flex items-center gap-1.5 mt-3 text-xs font-medium text-(color:--color-accent) hover:text-(color:--color-accent-hover) hover:underline"
                  >
                    <span>Manage Google Security</span>
                    <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                      <path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/>
                      <polyline points="15 3 21 3 21 9"/>
                      <line x1="10" y1="14" x2="21" y2="3"/>
                    </svg>
                  </a>
                </div>
              </div>
            ) : (
              <div className="space-y-10">
                {/* Method A: Password Reset Email */}
                <div className="p-6 rounded-2xl bg-(color:--color-background) border border-(color:--color-border)/80">
                  <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
                    <div>
                      <h3 className="text-sm sm:text-base font-semibold text-(color:--color-text-primary)">
                        Reset via Email Link
                      </h3>
                      <p className="mt-1 text-xs sm:text-sm text-(color:--color-text-secondary) max-w-lg">
                        We will send a secure password reset link to <strong>{firebaseUser.email}</strong>. Use this if you prefer resetting through your inbox.
                      </p>
                    </div>
                    <button
                      type="button"
                      onClick={handleSendResetEmail}
                      disabled={resetEmailSending}
                      className="px-4 py-2.5 rounded-xl border border-(color:--color-border) bg-(color:--color-surface) hover:bg-(color:--color-background) text-(color:--color-text-primary) text-xs sm:text-sm font-medium transition-all shadow-xs shrink-0 disabled:opacity-50"
                    >
                      {resetEmailSending ? (
                        <div className="flex items-center gap-2">
                          <div className="w-3.5 h-3.5 border-2 border-(color:--color-border-strong) border-t-transparent rounded-full animate-spin" />
                          <span>Sending...</span>
                        </div>
                      ) : (
                        "Send Reset Link"
                      )}
                    </button>
                  </div>

                  {resetEmailSuccess && (
                    <div className="mt-4 p-3.5 rounded-xl bg-(color:--color-success-subtle) border border-(color:--color-success) flex items-start gap-2.5 text-xs sm:text-sm text-(color:--color-success)">
                      <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" className="text-(color:--color-success) shrink-0 mt-0.5">
                        <path d="M20 6L9 17l-5-5"/>
                      </svg>
                      <span>{resetEmailSuccess}</span>
                    </div>
                  )}

                  {resetEmailError && (
                    <div className="mt-4 p-3.5 rounded-xl bg-(color:--color-error-subtle) border border-(color:--color-error) flex items-start gap-2.5 text-xs sm:text-sm text-(color:--color-error)">
                      <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" className="text-(color:--color-error) shrink-0 mt-0.5">
                        <circle cx="12" cy="12" r="10"/>
                        <line x1="12" y1="8" x2="12" y2="12"/>
                        <line x1="12" y1="16" x2="12.01" y2="16"/>
                      </svg>
                      <span>{resetEmailError}</span>
                    </div>
                  )}
                </div>

                {/* Method B: Direct Password Change */}
                <div>
                  <h3 className="text-sm sm:text-base font-semibold text-(color:--color-text-primary) mb-1">
                    Set a New Password Now
                  </h3>
                  <p className="text-xs sm:text-sm text-(color:--color-text-secondary) mb-6">
                    Enter your new password below. It must be at least {MIN_PASSWORD_LENGTH} characters long.
                  </p>

                  {passwordSuccess && (
                    <div className="mb-6 p-4 rounded-xl bg-(color:--color-success-subtle) border border-(color:--color-success)/80 flex items-start gap-3 text-(color:--color-success) text-xs sm:text-sm">
                      <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" className="text-(color:--color-success) shrink-0 mt-0.5">
                        <path d="M20 6L9 17l-5-5"/>
                      </svg>
                      <span>{passwordSuccess}</span>
                    </div>
                  )}

                  {passwordError && (
                    <div className="mb-6 p-4 rounded-xl bg-(color:--color-error-subtle) border border-(color:--color-error)/80 flex items-start gap-3 text-(color:--color-error) text-xs sm:text-sm">
                      <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" className="text-(color:--color-error) shrink-0 mt-0.5">
                        <circle cx="12" cy="12" r="10"/>
                        <line x1="12" y1="8" x2="12" y2="12"/>
                        <line x1="12" y1="16" x2="12.01" y2="16"/>
                      </svg>
                      <span>{passwordError}</span>
                    </div>
                  )}

                  <form onSubmit={handleDirectPasswordSubmit} className="space-y-4 max-w-md">
                    <div>
                      <div className="flex items-center justify-between mb-1.5">
                        <label htmlFor="new-pwd" className="text-xs sm:text-sm font-medium text-(color:--color-text-primary)">
                          New Password
                        </label>
                        <button
                          type="button"
                          onClick={() => setShowPassword((prev) => !prev)}
                          className="text-xs text-(color:--color-text-secondary) hover:text-(color:--color-text-primary) font-medium"
                        >
                          {showPassword ? "Hide" : "Show"}
                        </button>
                      </div>
                      <input
                        id="new-pwd"
                        type={showPassword ? "text" : "password"}
                        value={newPassword}
                        onChange={(e) => {
                          setNewPassword(e.target.value);
                          setPasswordError(null);
                        }}
                        autoComplete="new-password"
                        disabled={passwordSaving}
                        className="w-full px-4 py-2.5 rounded-xl border border-(color:--color-border) bg-(color:--color-background)/50 text-(color:--color-text-primary) text-sm focus:outline-none focus:ring-2 focus:ring-(color:--color-focus) focus:border-transparent transition-all"
                        placeholder="••••••••"
                      />
                    </div>

                    <div>
                      <label htmlFor="confirm-pwd" className="block text-xs sm:text-sm font-medium text-(color:--color-text-primary) mb-1.5">
                        Confirm New Password
                      </label>
                      <input
                        id="confirm-pwd"
                        type={showPassword ? "text" : "password"}
                        value={confirmPassword}
                        onChange={(e) => {
                          setConfirmPassword(e.target.value);
                          setPasswordError(null);
                        }}
                        autoComplete="new-password"
                        disabled={passwordSaving}
                        className="w-full px-4 py-2.5 rounded-xl border border-(color:--color-border) bg-(color:--color-background)/50 text-(color:--color-text-primary) text-sm focus:outline-none focus:ring-2 focus:ring-(color:--color-focus) focus:border-transparent transition-all"
                        placeholder="••••••••"
                      />
                    </div>

                    <div className="pt-2">
                      <button
                        type="submit"
                        disabled={passwordSaving || !newPassword || !confirmPassword}
                        className="inline-flex items-center gap-2 px-5 py-2.5 rounded-xl bg-(color:--color-accent) hover:bg-(color:--color-accent-hover) text-(color:--color-on-accent) text-xs sm:text-sm font-medium transition-all shadow-xs disabled:opacity-50 disabled:cursor-not-allowed"
                      >
                        {passwordSaving ? (
                          <>
                            <div className="w-4 h-4 border-2 border-(color:--color-surface) border-t-transparent rounded-full animate-spin" />
                            <span>Updating Password...</span>
                          </>
                        ) : (
                          "Update Password"
                        )}
                      </button>
                    </div>
                  </form>
                </div>
              </div>
            )}
          </section>
        )}
        <DeleteAccountSection />
      </main>
    </div>
  );
}

function ProfileContent() {
  const router = useRouter();
  const { firebaseUser, profile, loading, refreshProfile, sendPasswordReset } = useAuth();

  // Auth guard: redirect unauthenticated users to login
  useEffect(() => {
    if (!loading && !firebaseUser) {
      router.replace(`${routes.login}?next=${encodeURIComponent(routes.profile)}`);
    }
  }, [loading, firebaseUser, router]);

  if (loading || !firebaseUser || !profile) {
    return (
      <div className="min-h-screen bg-(color:--color-background) flex items-center justify-center">
        <div className="flex flex-col items-center gap-3 text-(color:--color-text-secondary)">
          <div className="w-8 h-8 border-3 border-(color:--color-accent) border-t-transparent rounded-full animate-spin" />
          <p className="text-sm font-medium">Loading profile...</p>
        </div>
      </div>
    );
  }

  return (
    <ProfileEditor
      key={`${profile.userId}-${profile.username}`}
      profile={profile}
      firebaseUser={firebaseUser}
      refreshProfile={refreshProfile}
      sendPasswordReset={sendPasswordReset}
    />
  );
}

export default function ProfilePage() {
  return (
    <Suspense
      fallback={
        <div className="min-h-screen bg-(color:--color-background) flex items-center justify-center">
          <div className="flex flex-col items-center gap-3 text-(color:--color-text-secondary)">
            <div className="w-8 h-8 border-3 border-(color:--color-accent) border-t-transparent rounded-full animate-spin" />
            <p className="text-sm font-medium">Loading profile...</p>
          </div>
        </div>
      }
    >
      <ProfileContent />
    </Suspense>
  );
}

