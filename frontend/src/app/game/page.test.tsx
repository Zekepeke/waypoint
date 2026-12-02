import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "@/lib/api";
import { router } from "@/test/navigation";

import GamePage from "./page";

// The map is a stand-in: a button that drops the guess pin, and a note of the spot once it's revealed.
// The street view is one too: it names its image, and can fail like the real one.
type MapProps = { guess: { lat: number; lng: number } | null; answer?: { lat: number; lng: number } | null;
                  onGuess?: (p: { lat: number; lng: number }) => void };
type StreetProps = { imageId: string; onError?: () => void };
vi.mock("next/dynamic", () => ({
  default: () => (props: MapProps | StreetProps) => ("imageId" in props ? (
    <div data-testid="street-view" data-image={props.imageId}>
      <button type="button" onClick={() => props.onError?.()}>Break street view</button>
    </div>
  ) : (
    <div data-testid={props.answer ? "reveal-map" : "guess-map"}>
      {props.onGuess && <button type="button" onClick={() => props.onGuess?.({ lat: 35.2, lng: -5.3 })}>Drop pin</button>}
    </div>
  )),
}));
vi.mock("next/navigation", () => import("@/test/navigation"));

const game = vi.hoisted(() => ({
  startRound: vi.fn(), submitGuess: vi.fn(), setVerdict: vi.fn(), getSuitcase: vi.fn(), fetchRoundPhoto: vi.fn(),
  buildTripFromSuitcase: vi.fn(), removeFromSuitcase: vi.fn(), emptySuitcase: vi.fn(),
}));
vi.mock("@/lib/game", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/game")>()), ...game, MAPILLARY_TOKEN: "MLY|test" }));
const api = vi.hoisted(() => ({ generateAndGetPlan: vi.fn(), deleteTrip: vi.fn(), rememberTripVersion: vi.fn() }));
vi.mock("@/lib/api", async (importOriginal) => ({ ...(await importOriginal<typeof import("@/lib/api")>()), ...api }));
const cache = vi.hoisted(() => ({ saveSharedTripWorkspace: vi.fn(), workspaceFromPlan: vi.fn(() => ({})) }));
vi.mock("@/lib/tripPlanCache", () => cache);

const CHEFCHAOUEN = {
  placeId: "wd_Q1", name: "Chefchaouen", summary: "A hillside medina washed in blue.", type: "Old town",
  city: "Chefchaouen", country: "Morocco", location: { lat: 35.171, lng: -5.27 },
  photoCredit: "Someone · CC BY-SA 4.0 · Wikimedia Commons", photoCreditUrl: "https://commons.wikimedia.org/x",
};
const RESULT = { distanceKm: 4.2, distancePoints: 5000, cityNamed: true, cityCorrect: true, cityBonus: 1000,
                 points: 6000, maxPoints: 6000, place: CHEFCHAOUEN };

let rounds = 0;
beforeEach(() => {
  rounds = 0;
  game.startRound.mockImplementation(async () => {
    rounds += 1;
    return { roundId: `r${rounds}`, photoPath: `/game/rounds/r${rounds}/photo`, streetViewImageId: null };
  });
  game.fetchRoundPhoto.mockResolvedValue("blob:photo");
  game.getSuitcase.mockResolvedValue([]);
  game.submitGuess.mockResolvedValue(RESULT);
  game.setVerdict.mockResolvedValue({ kept: true, suitcaseSize: 1 });
  globalThis.URL.revokeObjectURL = vi.fn();
});

async function guessRound(user: ReturnType<typeof userEvent.setup>, city = "") {
  await user.click(await screen.findByRole("button", { name: "Drop pin" }));
  if (city) await user.type(screen.getByLabelText(/Name the city/), city);
  await user.click(screen.getByRole("button", { name: "Guess" }));
  return screen.findByRole("region", { name: "Round result" });
}

describe("GamePage", () => {
  it("shows the photo without naming the place, and needs a pin before guessing", async () => {
    render(<GamePage />);
    expect(await screen.findByRole("img", { name: "The place to guess" })).toHaveAttribute("src", "blob:photo");
    expect(game.fetchRoundPhoto).toHaveBeenCalledWith("/game/rounds/r1/photo");
    expect(screen.getByRole("button", { name: "Drop a pin first" })).toBeDisabled();
    expect(screen.queryByText("Chefchaouen")).not.toBeInTheDocument();
  });

  it("scores the guess with the city bonus and reveals the place with its credit", async () => {
    const user = userEvent.setup();
    render(<GamePage />);
    const reveal = await guessRound(user, "Chaouen");
    expect(game.submitGuess).toHaveBeenCalledWith("r1", { lat: 35.2, lng: -5.3 }, "Chaouen");
    expect(within(reveal).getByRole("heading", { name: "Chefchaouen" })).toBeInTheDocument();
    expect(within(reveal).getByText("4 km away")).toBeInTheDocument();
    expect(within(reveal).getByText(/Right city: \+1,000/)).toBeInTheDocument();
    expect(within(reveal).getByTestId("round-score")).toHaveTextContent("+6,000");
    expect(within(reveal).getByRole("link", { name: /CC BY-SA/ })).toHaveAttribute("href", "https://commons.wikimedia.org/x");
    expect(screen.getByTestId("total-score")).toHaveTextContent("6,000");
  });

  it("keeps the place in the suitcase before moving on", async () => {
    const user = userEvent.setup();
    render(<GamePage />);
    const reveal = await guessRound(user);
    expect(within(reveal).getByRole("button", { name: "Next round" })).toBeDisabled();
    await user.click(within(reveal).getByRole("button", { name: /Keep/ }));
    expect(game.setVerdict).toHaveBeenCalledWith("r1", true);
    expect(await screen.findByRole("button", { name: "Open suitcase, 1 place" })).toBeInTheDocument();
    await user.click(within(reveal).getByRole("button", { name: "Toss" }));
    expect(game.setVerdict).toHaveBeenLastCalledWith("r1", false);
    expect(await screen.findByRole("button", { name: "Open suitcase, 0 places" })).toBeInTheDocument();
    await user.click(within(reveal).getByRole("button", { name: "Next round" }));
    await waitFor(() => expect(game.startRound).toHaveBeenCalledTimes(2));
    expect(await screen.findByRole("group", { name: "Round 2 of 5" })).toBeInTheDocument();
  });

  it("ends after five rounds with the total", async () => {
    const user = userEvent.setup();
    render(<GamePage />);
    for (let i = 0; i < 5; i += 1) {
      const reveal = await guessRound(user);
      await user.click(within(reveal).getByRole("button", { name: "Toss" }));
      await user.click(within(reveal).getByRole("button", { name: i === 4 ? "See your score" : "Next round" }));
    }
    const done = await screen.findByRole("region", { name: "Game complete" });
    expect(within(done).getByText("30,000")).toBeInTheDocument();
    expect(within(done).getByRole("button", { name: "Plan a trip from my suitcase" })).toBeDisabled();
  });

  it("opens on the street view when the place has one, with the photo a click away", async () => {
    game.startRound.mockResolvedValue({ roundId: "r1", photoPath: "/game/rounds/r1/photo", streetViewImageId: "pano-7" });
    const user = userEvent.setup();
    render(<GamePage />);
    expect(await screen.findByTestId("street-view")).toHaveAttribute("data-image", "pano-7");
    expect(screen.queryByRole("img", { name: "The place to guess" })).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Photo" }));
    expect(await screen.findByRole("img", { name: "The place to guess" })).toBeInTheDocument();
    expect(screen.queryByTestId("street-view")).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Street view" }));
    // Its credit links the image only after the reveal: the image's page shows where it is.
    const reveal = await guessRound(user);
    expect(within(reveal).getByRole("link", { name: /Mapillary contributors/ }))
      .toHaveAttribute("href", "https://www.mapillary.com/app/?pKey=pano-7");
  });

  it("falls back to the photo when the street view can't load", async () => {
    game.startRound.mockResolvedValue({ roundId: "r1", photoPath: "/game/rounds/r1/photo", streetViewImageId: "pano-7" });
    const user = userEvent.setup();
    render(<GamePage />);
    await user.click(await screen.findByRole("button", { name: "Break street view" }));
    expect(await screen.findByRole("img", { name: "The place to guess" })).toBeInTheDocument();
    expect(screen.queryByRole("group", { name: "How to see the place" })).not.toBeInTheDocument();
  });

  it("shows only the photo when the place has no street view", async () => {
    render(<GamePage />);
    expect(await screen.findByRole("img", { name: "The place to guess" })).toBeInTheDocument();
    expect(screen.queryByRole("group", { name: "How to see the place" })).not.toBeInTheDocument();
  });

  it("says so when there are no places to play", async () => {
    game.startRound.mockRejectedValue(new ApiError(503, "GAME_POOL_EMPTY", "The guessing game has no places."));
    render(<GamePage />);
    expect(await screen.findByRole("alert")).toHaveTextContent("There are no places to guess yet");
    expect(screen.queryByRole("button", { name: "Try again" })).not.toBeInTheDocument();
  });

  it("plans a trip from the suitcase and opens it in the planner", async () => {
    game.getSuitcase.mockResolvedValue([CHEFCHAOUEN]);
    game.buildTripFromSuitcase.mockResolvedValue({ trip: { id: "trip-9", version: 1 }, destination: "Chefchaouen, Morocco",
                                                    mustVisit: ["Chefchaouen"], styles: [], skipped: [] });
    api.generateAndGetPlan.mockResolvedValue({ plan: { version: 2 }, generated: {} });
    const user = userEvent.setup();
    render(<GamePage />);
    await user.click(await screen.findByRole("button", { name: "Open suitcase, 1 place" }));
    const drawer = screen.getByRole("complementary", { name: "Your suitcase" });
    expect(within(drawer).getByText(/To Chefchaouen, Morocco/)).toBeInTheDocument();
    await user.clear(within(drawer).getByLabelText("Budget (USD)"));
    await user.type(within(drawer).getByLabelText("Budget (USD)"), "900");
    await user.click(within(drawer).getByRole("button", { name: "Plan my trip" }));
    await waitFor(() => expect(router.push).toHaveBeenCalledWith("/trip-planning?id=trip-9"));
    expect(game.buildTripFromSuitcase).toHaveBeenCalledWith(expect.objectContaining({ budget: 900, pace: "moderate" }));
    expect(api.rememberTripVersion).toHaveBeenCalledWith("trip-9", 1);
    expect(api.generateAndGetPlan).toHaveBeenCalledWith("trip-9");
    expect(cache.saveSharedTripWorkspace).toHaveBeenCalled();
  });

  it("takes a place out of the suitcase", async () => {
    game.getSuitcase.mockResolvedValue([CHEFCHAOUEN]);
    game.removeFromSuitcase.mockResolvedValue(undefined);
    const user = userEvent.setup();
    render(<GamePage />);
    await user.click(await screen.findByRole("button", { name: "Open suitcase, 1 place" }));
    const drawer = screen.getByRole("complementary", { name: "Your suitcase" });
    await user.click(within(drawer).getByRole("button", { name: "Remove Chefchaouen" }));
    expect(game.removeFromSuitcase).toHaveBeenCalledWith("wd_Q1");
    expect(await within(drawer).findByText("Nothing packed yet")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Open suitcase, 0 places" })).toBeInTheDocument();
  });

  it("empties the whole suitcase after asking", async () => {
    game.getSuitcase.mockResolvedValue([CHEFCHAOUEN, { ...CHEFCHAOUEN, placeId: "wd_Q2", name: "Ras El Maa" }]);
    game.emptySuitcase.mockResolvedValue(undefined);
    const user = userEvent.setup();
    render(<GamePage />);
    await user.click(await screen.findByRole("button", { name: "Open suitcase, 2 places" }));
    const drawer = screen.getByRole("complementary", { name: "Your suitcase" });
    await user.click(within(drawer).getByRole("button", { name: "Remove all" }));
    expect(game.emptySuitcase).not.toHaveBeenCalled();
    const confirm = within(drawer).getByRole("group", { name: "Empty the suitcase" });
    expect(confirm).toHaveTextContent("Remove all 2 places?");
    await user.click(within(confirm).getByRole("button", { name: "Remove all" }));
    expect(game.emptySuitcase).toHaveBeenCalledTimes(1);
    expect(await within(drawer).findByText("Nothing packed yet")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Open suitcase, 0 places" })).toBeInTheDocument();
  });

  it("removes the trip again when its plan can't be made", async () => {
    game.getSuitcase.mockResolvedValue([CHEFCHAOUEN]);
    game.buildTripFromSuitcase.mockResolvedValue({ trip: { id: "trip-9", version: 1 }, destination: "x", mustVisit: [],
                                                    styles: [], skipped: [] });
    api.generateAndGetPlan.mockRejectedValue(new ApiError(502, "plan_generation_failed", "We couldn't generate your plan."));
    api.deleteTrip.mockResolvedValue(undefined);
    const user = userEvent.setup();
    render(<GamePage />);
    await user.click(await screen.findByRole("button", { name: "Open suitcase, 1 place" }));
    await user.click(screen.getByRole("button", { name: "Plan my trip" }));
    expect(await screen.findByText("We couldn't generate your plan.")).toBeInTheDocument();
    expect(api.deleteTrip).toHaveBeenCalledWith("trip-9");
    expect(router.push).not.toHaveBeenCalled();
  });
});
