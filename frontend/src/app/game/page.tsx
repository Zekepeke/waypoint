"use client";

import dynamic from "next/dynamic";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";

import Icon from "@/components/Icon";
import PhotoCredit from "@/components/PhotoCredit";
import SuitcaseDrawer from "@/components/game/SuitcaseDrawer";
import type { CreationStage } from "@/components/TripCreationProgress";
import { Button, Input } from "@/components/ui";
import { ApiError, deleteTrip, generateAndGetPlan, rememberTripVersion } from "@/lib/api";
import {
  MAPILLARY_TOKEN,
  ROUNDS_PER_GAME,
  buildTripFromSuitcase,
  closenessWord,
  emptySuitcase,
  fetchRoundPhoto,
  formatDistance,
  formatPoints,
  getSuitcase,
  removeFromSuitcase,
  setVerdict,
  startRound,
  streetViewUrl,
  submitGuess,
  type GamePlace,
  type GameRound,
  type GameTripRequest,
  type GuessResult,
  type LatLng,
} from "@/lib/game";
import { saveSharedTripWorkspace, workspaceFromPlan } from "@/lib/tripPlanCache";

// Mapbox touches the window: client only, like the trip map.
const GuessMap = dynamic(() => import("@/components/game/GuessMap"), { ssr: false });
const StreetView = dynamic(() => import("@/components/game/StreetView"), { ssr: false });

type Phase = "loading" | "guessing" | "revealed" | "done" | "error";
/** A round started ahead of time, with its photo (null: it couldn't be fetched). */
type UpcomingRound = { round: GameRound; photo: string | null };
type Verdict = "keep" | "toss" | null;
type View = "street" | "photo";

const POOL_EMPTY_MESSAGE = "There are no places to guess yet. Check back soon.";

function errorText(err: unknown, fallback: string): string {
  if (err instanceof ApiError && err.code === "GAME_POOL_EMPTY") return POOL_EMPTY_MESSAGE;
  return err instanceof ApiError ? err.message : fallback;
}

export default function GamePage() {
  const router = useRouter();
  const [phase, setPhase] = useState<Phase>("loading");
  const [error, setError] = useState<string | null>(null);
  const [roundNumber, setRoundNumber] = useState(1);
  const [round, setRound] = useState<GameRound | null>(null);
  const [photoUrl, setPhotoUrl] = useState<string | null>(null);
  const [photoFailed, setPhotoFailed] = useState(false);
  const [view, setView] = useState<View>("street");
  const [streetFailed, setStreetFailed] = useState(false);
  const [guess, setGuess] = useState<LatLng | null>(null);
  const [city, setCity] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [result, setResult] = useState<GuessResult | null>(null);
  const [verdict, setVerdictState] = useState<Verdict>(null);
  const [savingVerdict, setSavingVerdict] = useState(false);
  const [scores, setScores] = useState<number[]>([]);
  const [suitcase, setSuitcase] = useState<GamePlace[]>([]);
  const [suitcaseOpen, setSuitcaseOpen] = useState(false);
  const [planning, setPlanning] = useState<CreationStage | null>(null);
  const [planError, setPlanError] = useState<string | null>(null);
  const photoUrlRef = useRef<string | null>(null);

  const showPhoto = useCallback((url: string | null) => {
    if (photoUrlRef.current) URL.revokeObjectURL(photoUrlRef.current);
    photoUrlRef.current = url;
    setPhotoUrl(url);
  }, []);

  // The next round, started once this one's verdict is in (what the player keeps steers the next pick), photo and
  // all: Next round then shows it at once instead of asking for it after the click.
  const upcoming = useRef<Promise<UpcomingRound> | null>(null);
  const prefetchNextRound = useCallback(() => {
    if (upcoming.current) return;
    const ahead: Promise<UpcomingRound> = startRound().then(async (round) => {
      try {
        return { round, photo: await fetchRoundPhoto(round.photoPath) };
      } catch {
        return { round, photo: null };
      }
    });
    // A failed start is dropped: Next round asks for a round itself, as it always has.
    ahead.catch(() => {
      if (upcoming.current === ahead) upcoming.current = null;
    });
    upcoming.current = ahead;
  }, []);

  const loadRound = useCallback(async (useAhead = false) => {
    const ahead = useAhead ? upcoming.current : null;
    // Not taking it (a skip, a retry): its photo is let go.
    if (!useAhead) void upcoming.current?.then((r) => r.photo && URL.revokeObjectURL(r.photo)).catch(() => {});
    upcoming.current = null;
    setPhase("loading");
    setError(null);
    setGuess(null);
    setCity("");
    setResult(null);
    setVerdictState(null);
    setPhotoFailed(false);
    setStreetFailed(false);
    setView("street");
    showPhoto(null);
    try {
      const ready = ahead ? await ahead.catch(() => null) : null;
      const next = ready?.round ?? await startRound();
      setRound(next);
      setPhase("guessing");
      if (ready) {
        if (ready.photo) showPhoto(ready.photo);
        else setPhotoFailed(true);
        return;
      }
      try {
        showPhoto(await fetchRoundPhoto(next.photoPath));
      } catch {
        setPhotoFailed(true);
      }
    } catch (err: unknown) {
      setError(errorText(err, "We couldn't start a round. Try again."));
      setPhase("error");
    }
  }, [showPhoto]);

  useEffect(() => {
    // Effects may not set state synchronously: start once the first render is in.
    queueMicrotask(() => void loadRound());
    getSuitcase().then(setSuitcase).catch(() => {});
    return () => {
      if (photoUrlRef.current) URL.revokeObjectURL(photoUrlRef.current);
      // A next round loaded but never shown: its photo is let go too.
      void upcoming.current?.then((r) => r.photo && URL.revokeObjectURL(r.photo)).catch(() => {});
      upcoming.current = null;
    };
  }, [loadRound]);

  const onGuess = async (e: FormEvent) => {
    e.preventDefault();
    if (!round || !guess || submitting) return;
    setSubmitting(true);
    setError(null);
    try {
      const scored = await submitGuess(round.roundId, guess, city);
      setResult(scored);
      setScores((s) => [...s, scored.points]);
      setPhase("revealed");
    } catch (err: unknown) {
      setError(errorText(err, "We couldn't score that guess. Try again."));
    } finally {
      setSubmitting(false);
    }
  };

  const decide = async (keep: boolean) => {
    if (!round || !result || savingVerdict) return;
    setSavingVerdict(true);
    setError(null);
    try {
      await setVerdict(round.roundId, keep);
      setVerdictState(keep ? "keep" : "toss");
      const place = result.place;
      setSuitcase((s) => (keep ? [place, ...s.filter((p) => p.placeId !== place.placeId)]
        : s.filter((p) => p.placeId !== place.placeId)));
      if (roundNumber < ROUNDS_PER_GAME) prefetchNextRound();
    } catch (err: unknown) {
      setError(errorText(err, "We couldn't save that. Try again."));
    } finally {
      setSavingVerdict(false);
    }
  };

  const removePlace = async (placeId: string) => {
    await removeFromSuitcase(placeId);
    setSuitcase((s) => s.filter((p) => p.placeId !== placeId));
    // Taken out while its reveal is still up: the Kept button shouldn't stay pressed.
    if (result?.place.placeId === placeId && verdict === "keep") setVerdictState(null);
  };

  const removeAll = async () => {
    await emptySuitcase();
    setSuitcase([]);
    if (verdict === "keep") setVerdictState(null);
  };

  const nextRound = () => {
    if (roundNumber >= ROUNDS_PER_GAME) {
      setPhase("done");
      return;
    }
    setRoundNumber((n) => n + 1);
    void loadRound(true);
  };

  const playAgain = () => {
    setScores([]);
    setRoundNumber(1);
    void loadRound();
  };

  const planTrip = async (request: GameTripRequest) => {
    setPlanError(null);
    setPlanning("creating");
    let tripId: string | null = null;
    try {
      const built = await buildTripFromSuitcase(request);
      tripId = built.trip.id;
      rememberTripVersion(tripId, built.trip.version);
      setPlanning("planning");
      const { plan } = await generateAndGetPlan(tripId);
      saveSharedTripWorkspace(tripId, workspaceFromPlan(built.trip, plan));
      setPlanning("opening");
      router.push(`/trip-planning?id=${encodeURIComponent(tripId)}`);
    } catch (err: unknown) {
      // As on the trip form: a trip whose plan couldn't be made is removed, so trying again doesn't leave a copy.
      if (tripId) await deleteTrip(tripId).catch(() => {});
      setPlanError(err instanceof ApiError ? err.message : "We couldn't plan that trip. Try again.");
      setPlanning(null);
    }
  };

  const total = scores.reduce((a, b) => a + b, 0);
  const place = result?.place ?? null;
  const lastRound = roundNumber >= ROUNDS_PER_GAME;
  const onScreen = phase === "guessing" || phase === "revealed";
  // A 360° view when the place has one and the browser has Mapillary's token; the photo is always one click away.
  const streetId = MAPILLARY_TOKEN && round?.streetViewImageId && !streetFailed ? round.streetViewImageId : null;
  const showStreet = onScreen && streetId !== null && view === "street";

  return (
    <div className="relative flex flex-col overflow-hidden bg-(color:--color-surface-inverse)"
      style={{ height: "calc(100dvh - var(--nav-height, 4rem))" }}>
      <header className="z-10 flex items-center justify-between gap-3 border-b border-(color:--color-border) bg-(color:--color-background) px-4 py-2.5 sm:px-6">
        <div className="min-w-0">
          <h1 className="wp-h4 m-0">Where in the world?</h1>
          <p className="m-0 hidden text-sm text-(color:--color-text-secondary) sm:block">
            Guess the spot. Keep the places you&apos;d go.
          </p>
        </div>
        <div className="flex items-center gap-2" role="group" aria-label={`Round ${Math.min(roundNumber, ROUNDS_PER_GAME)} of ${ROUNDS_PER_GAME}`}>
          <span className="wp-label">Round {Math.min(roundNumber, ROUNDS_PER_GAME)}/{ROUNDS_PER_GAME}</span>
          <span className="hidden gap-1.5 sm:flex" aria-hidden="true">
            {Array.from({ length: ROUNDS_PER_GAME }, (_, i) => (
              <span key={i} className="h-2 w-2 rounded-full"
                style={{ background: i < scores.length ? "var(--color-accent)" : i === roundNumber - 1
                  ? "var(--color-highlight)" : "var(--color-border)" }} />
            ))}
          </span>
        </div>
        <div className="flex items-center gap-3">
          <div className="text-right">
            <span className="hidden text-xs text-(color:--color-text-secondary) sm:block">Score</span>
            <span className="font-(family-name:--font-mono) text-lg font-bold" data-testid="total-score">
              {formatPoints(total)}
            </span>
          </div>
          <Button variant="secondary" size="sm" onClick={() => setSuitcaseOpen(true)}
            aria-label={`Open suitcase, ${suitcase.length} ${suitcase.length === 1 ? "place" : "places"}`}>
            <Icon name="luggage" size={16} />
            <span className="hidden sm:inline">Suitcase</span>
            <span className="rounded-full bg-(color:--color-highlight) px-1.5 text-xs text-(color:--color-on-accent)">
              {suitcase.length}
            </span>
          </Button>
        </div>
      </header>

      <main className="relative min-h-0 flex-1">
        {/* The photo, full bleed. Its credit (which can name the file's subject) waits for the reveal. */}
        {photoUrl && onScreen && !showStreet && (
          // eslint-disable-next-line @next/next/no-img-element -- an object URL of the proxied photo, not a static asset
          <img src={photoUrl} alt="The place to guess" className="absolute inset-0 h-full w-full object-cover" />
        )}
        {showStreet && streetId && (
          <div className="absolute inset-0">
            <StreetView key={streetId} imageId={streetId} onError={() => setStreetFailed(true)} className="h-full w-full" />
          </div>
        )}
        {(phase === "loading" || (phase === "guessing" && !showStreet && !photoUrl && !photoFailed)) && (
          <div className="absolute inset-0 flex items-center justify-center text-(color:--color-on-dark-muted)" role="status">
            Finding a place…
          </div>
        )}
        {onScreen && streetId && (
          <div className="absolute top-3 left-3 z-10 flex flex-col items-start gap-1.5 sm:top-6 sm:left-6">
            <div role="group" aria-label="How to see the place"
              className="flex gap-1 rounded-full bg-(color:--color-background) p-1 shadow-lg">
              {(["street", "photo"] as const).map((v) => (
                <button key={v} type="button" aria-pressed={view === v} onClick={() => setView(v)}
                  className={`rounded-full px-3 py-1 text-sm font-semibold ${view === v
                    ? "bg-(color:--color-accent) text-(color:--color-on-accent)" : "text-(color:--color-text-secondary)"}`}>
                  {v === "street" ? "Street view" : "Photo"}
                </button>
              ))}
            </div>
            {showStreet && (
              <span className="rounded-full bg-black/55 px-2 py-0.5 text-xs text-white">
                {"Drag to look around · "}
                <a href="https://www.mapillary.com" target="_blank" rel="noopener noreferrer" className="underline">Mapillary</a>
                {", CC BY-SA"}
              </span>
            )}
          </div>
        )}
        {phase === "guessing" && photoFailed && !showStreet && (
          <div className="absolute inset-0 flex flex-col items-center justify-center gap-3 text-(color:--color-on-dark)">
            <p className="m-0">This round&apos;s photo didn&apos;t load.</p>
            <Button variant="secondary" onClick={() => void loadRound()}>Skip to another place</Button>
          </div>
        )}
        {phase === "error" && (
          <div className="absolute inset-0 flex flex-col items-center justify-center gap-3 p-6 text-center text-(color:--color-on-dark)">
            <p className="m-0" role="alert">{error}</p>
            {error !== POOL_EMPTY_MESSAGE && <Button variant="secondary" onClick={() => void loadRound()}>Try again</Button>}
          </div>
        )}

        {phase === "guessing" && (
          <form onSubmit={onGuess} aria-label="Your guess"
            className="absolute inset-x-3 bottom-3 flex flex-col gap-3 rounded-2xl bg-(color:--color-background) p-4 shadow-xl sm:inset-x-auto sm:right-6 sm:bottom-6 sm:w-[30rem]">
            <div className="flex items-baseline justify-between gap-3">
              <h2 className="wp-h4 m-0">Where was this taken?</h2>
              <span className="text-sm text-(color:--color-text-secondary)">
                {guess ? "Click again to move your pin" : "Click the map to drop a pin"}
              </span>
            </div>
            <GuessMap guess={guess} onGuess={setGuess}
              className="h-56 overflow-hidden rounded-xl border border-(color:--color-border) sm:h-64" />
            <Input label="Name the city for +1,000 (optional)" placeholder="e.g. Kyoto" value={city}
              maxLength={100} onChange={(e) => setCity(e.target.value)} />
            {error && <p role="alert" className="m-0 text-sm text-(color:--color-error)">{error}</p>}
            <Button type="submit" disabled={!guess} loading={submitting}>
              {guess ? "Guess" : "Drop a pin first"}
            </Button>
          </form>
        )}

        {phase === "revealed" && result && place && (
          <section aria-label="Round result"
            className="absolute inset-x-0 bottom-0 flex max-h-[85%] flex-col gap-3 overflow-y-auto rounded-t-2xl bg-(color:--color-background) p-5 shadow-xl sm:inset-x-auto sm:top-6 sm:right-6 sm:bottom-6 sm:max-h-none sm:w-[28rem] sm:rounded-2xl">
            <GuessMap guess={guess} answer={place.location}
              className="aspect-2/1 w-full shrink-0 overflow-hidden rounded-xl border border-(color:--color-border)" />
            <div className="flex gap-4 text-xs text-(color:--color-text-secondary)">
              <span className="flex items-center gap-1.5"><span className="h-2.5 w-2.5 rounded-full bg-[#16291f]" />Your guess</span>
              <span className="flex items-center gap-1.5"><span className="h-2.5 w-2.5 rounded-full bg-[#b95a2b]" />The spot</span>
            </div>
            <div className="flex items-end justify-between gap-3">
              <div>
                <p className="m-0 font-(family-name:--font-display) text-2xl font-bold">{formatDistance(result.distanceKm)} away</p>
                <p className="m-0 text-sm text-(color:--color-text-secondary)">
                  {closenessWord(result.distancePoints)}
                  {result.cityNamed && (result.cityCorrect ? " Right city: +1,000." : ` It was ${place.city}.`)}
                </p>
              </div>
              <span className="font-(family-name:--font-mono) text-xl font-bold text-(color:--color-accent)" data-testid="round-score">
                +{formatPoints(result.points)}
              </span>
            </div>
            <div className="h-2 overflow-hidden rounded bg-(color:--color-surface-muted)" role="img"
              aria-label={`${formatPoints(result.points)} of ${formatPoints(result.maxPoints)} points`}>
              <div className="h-full rounded bg-(color:--color-sun)" style={{ width: `${(100 * result.points) / result.maxPoints}%` }} />
            </div>
            <hr className="m-0 border-(color:--color-border)" />
            <div className="flex flex-col gap-1">
              <span className="wp-eyebrow">{place.type}</span>
              <h2 className="wp-h3 m-0">{place.name}</h2>
              <span className="text-sm text-(color:--color-text-secondary)">{place.city}, {place.country}</span>
              <p className="m-0 mt-1 text-sm leading-relaxed">{place.summary}</p>
              {place.photoCredit && (
                <span className="text-xs text-(color:--color-text-secondary)">
                  Photo: <PhotoCredit credit={place.photoCredit} url={place.photoCreditUrl} inline />
                </span>
              )}
              {streetId && (
                <span className="text-xs text-(color:--color-text-secondary)">
                  Street view: <PhotoCredit credit="Mapillary contributors · CC BY-SA 4.0" url={streetViewUrl(streetId)} inline />
                </span>
              )}
            </div>
            <div className="mt-auto flex flex-col gap-2 pt-1">
              <span className="font-semibold">Pack it for a trip?</span>
              <div className="grid grid-cols-2 gap-2">
                <Button variant={verdict === "toss" ? "primary" : "secondary"} onClick={() => void decide(false)}
                  aria-pressed={verdict === "toss"} disabled={savingVerdict}>Toss</Button>
                <Button variant={verdict === "keep" ? "primary" : "secondary"} onClick={() => void decide(true)}
                  aria-pressed={verdict === "keep"} disabled={savingVerdict}>
                  <Icon name="luggage" size={16} /> Keep
                </Button>
              </div>
              {error && <p role="alert" className="m-0 text-sm text-(color:--color-error)">{error}</p>}
              <span className="text-xs text-(color:--color-text-secondary)">
                {verdict === "keep" ? "In your suitcase. Places like it will come up more."
                  : verdict === "toss" ? "Tossed. You'll see fewer places like it."
                    : "Kept places become must-visits when you plan a trip from your suitcase."}
              </span>
              <Button onClick={nextRound} disabled={verdict === null}>
                {lastRound ? "See your score" : "Next round"}
              </Button>
            </div>
          </section>
        )}

        {phase === "done" && (
          <section aria-label="Game complete"
            className="absolute inset-0 flex items-center justify-center p-4">
            <div className="flex w-full max-w-md flex-col gap-4 rounded-2xl bg-(color:--color-background) p-6 text-center shadow-xl">
              <span className="wp-eyebrow">Game complete</span>
              <p className="m-0 font-(family-name:--font-mono) text-4xl font-bold">{formatPoints(total)}</p>
              <p className="m-0 text-sm text-(color:--color-text-secondary)">
                out of {formatPoints(ROUNDS_PER_GAME * 6000)} · {suitcase.length} {suitcase.length === 1 ? "place" : "places"} in your suitcase
              </p>
              <div className="flex flex-col gap-2 sm:flex-row sm:justify-center">
                <Button variant="secondary" onClick={playAgain}>Play again</Button>
                <Button onClick={() => setSuitcaseOpen(true)} disabled={suitcase.length === 0}>Plan a trip from my suitcase</Button>
              </div>
            </div>
          </section>
        )}
      </main>

      {suitcaseOpen && (
        <SuitcaseDrawer places={suitcase} onClose={() => planning === null && setSuitcaseOpen(false)} onPlan={planTrip}
          onRemove={removePlace} onRemoveAll={removeAll} planning={planning} planError={planError} />
      )}
    </div>
  );
}
