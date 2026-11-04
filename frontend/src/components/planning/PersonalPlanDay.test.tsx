import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import PersonalPlanDay from "@/components/planning/PersonalPlanDay";
import type { TripLocation } from "@/components/planning/types";
import { ApiError } from "@/lib/api";
import { candidatesFromLocations, firstPinNumber, withPersonalStops, type PersonalPlan, type PersonalVisit } from "@/lib/personalPlans";
import { groupAddRefusal, shownStopCount, usePersonalPlans } from "@/lib/usePersonalPlans";

const api = vi.hoisted(() => ({
  fetchPersonalPlans: vi.fn(),
  createPersonalPlan: vi.fn(),
  savePersonalPlan: vi.fn(),
  deletePersonalPlan: vi.fn(),
  fetchPersonalCandidates: vi.fn(),
}));
vi.mock("@/lib/personalPlans", async (importOriginal) => ({ ...(await importOriginal<typeof import("@/lib/personalPlans")>()), ...api }));
vi.mock("@/components/PlaceImage", () => ({ default: ({ name }: { name: string }) => <span aria-hidden="true">{name}</span> }));

const DAY = "2026-11-02";

const visit = (name: string, start: string, end: string): PersonalVisit => ({
  placeId: `id-${name}`, name, category: "museum", startTime: start, endTime: end,
});
const COLOSSEUM = visit("Colosseum", "09:00", "10:30");
const FORUM = visit("Forum", "11:00", "12:00");
const PANTHEON = visit("Pantheon", "13:00", "14:00");

function plan(activities: PersonalVisit[], over: Partial<PersonalPlan> = {}): PersonalPlan {
  return { dayId: DAY, stopName: "Rome", groupStopName: "Rome", stopChanged: false, activities, updatedAt: "2026-11-01T00:00:00Z", ...over };
}

/** Stands in for the planning page: a header with the stop count, the day's group list (with its "place it here"
 * target) inside PersonalPlanDay, and the add button the Additional Activities panel ends in. */
function Day({ enabled = true, groupTotal = 3 }: { enabled?: boolean; groupTotal?: number }) {
  const personal = usePersonalPlans("t1", enabled, 1);
  const count = shownStopCount(groupTotal, personal.planFor(DAY), personal.showsMine(DAY));
  const refusal = groupAddRefusal(personal, DAY, 1);
  return (
    <section>
      <h2>Day 1</h2>
      <span data-testid="count">{count}</span>
      <PersonalPlanDay day={DAY} personal={personal} groupVisits={[{ placeId: "id-Colosseum", name: "Colosseum", category: "museum" }]}>
        <ul data-testid="group-list">
          <li>Group stop</li>
          <li><button type="button">Place it here</button></li>
        </ul>
      </PersonalPlanDay>
      <output data-testid="group-add-refusal">{refusal ?? "allowed"}</output>
    </section>
  );
}

beforeEach(() => {
  Object.values(api).forEach((fn) => fn.mockReset());
  api.fetchPersonalPlans.mockResolvedValue([]);
  api.fetchPersonalCandidates.mockResolvedValue([
    { placeId: "id-Trevi", name: "Trevi Fountain", category: "landmark" },
    { placeId: "id-Pantheon", name: "Pantheon", category: "landmark" },
  ]);
});

const toggle = (name: string) => screen.findByRole("button", { name });

describe("the Group plan / My plan toggle", () => {
  it("shows for a member, on the group plan when they have no plan for the day", async () => {
    render(<Day />);
    expect(await toggle("Group plan")).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("button", { name: "My plan" })).toHaveAttribute("aria-pressed", "false");
    expect(screen.getByTestId("group-list")).toBeInTheDocument();
  });

  it("opens on My plan when the member already has one for the day", async () => {
    api.fetchPersonalPlans.mockResolvedValue([plan([COLOSSEUM])]);
    render(<Day />);
    expect(await toggle("My plan")).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByText("Your plan. Only you can see this.")).toBeInTheDocument();
    expect(screen.queryByTestId("group-list")).not.toBeInTheDocument();
  });

  it("is not shown, and nothing is fetched, in the read-only shared view or for a non-member", () => {
    render(<Day enabled={false} />);
    expect(screen.queryByRole("button", { name: "My plan" })).not.toBeInTheDocument();
    expect(screen.getByTestId("group-list")).toBeInTheDocument();
    expect(api.fetchPersonalPlans).not.toHaveBeenCalled();
  });
});

describe("making and changing my plan", () => {
  it("explains My plan and creates it on request", async () => {
    api.createPersonalPlan.mockResolvedValue(plan([COLOSSEUM, FORUM]));
    render(<Day />);
    await userEvent.click(await toggle("My plan"));
    expect(screen.getByText(/only yours for this day/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Create my plan" }));
    expect(api.createPersonalPlan).toHaveBeenCalledWith("t1", DAY);
    expect(await screen.findByText("Your plan. Only you can see this.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Remove Forum" })).toBeInTheDocument();
  });

  it("adds an activity found by name, and removes one", async () => {
    api.fetchPersonalPlans.mockResolvedValue([plan([COLOSSEUM, FORUM])]);
    api.savePersonalPlan.mockImplementation(async (_t: string, _d: string, visits: PersonalVisit[]) => plan(visits));
    render(<Day />);
    await userEvent.click(await screen.findByRole("button", { name: "Add activity" }));
    await userEvent.type(await screen.findByLabelText("Search places"), "trev");
    expect(screen.queryByRole("button", { name: "Add Pantheon" })).not.toBeInTheDocument();
    await userEvent.click(await screen.findByRole("button", { name: "Add Trevi Fountain" }));

    await waitFor(() => expect(api.savePersonalPlan).toHaveBeenCalledTimes(1));
    const sent = api.savePersonalPlan.mock.calls[0][2] as PersonalVisit[];
    expect(sent.map((v) => v.name)).toEqual(["Colosseum", "Forum", "Trevi Fountain"]);
    expect(sent[2].startTime > FORUM.endTime).toBe(true);
    expect(await screen.findByRole("button", { name: "Remove Trevi Fountain" })).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Remove Colosseum" }));
    await waitFor(() => expect(api.savePersonalPlan).toHaveBeenCalledTimes(2));
    expect((api.savePersonalPlan.mock.calls[1][2] as PersonalVisit[]).map((v) => v.name)).toEqual(["Forum", "Trevi Fountain"]);
    await waitFor(() => expect(screen.queryByRole("button", { name: "Remove Colosseum" })).not.toBeInTheDocument());
  });

  it("puts a place taken out of my plan back from the group day's visits", async () => {
    api.fetchPersonalPlans.mockResolvedValue([plan([FORUM])]);
    api.savePersonalPlan.mockImplementation(async (_t: string, _d: string, visits: PersonalVisit[]) => plan(visits));
    render(<Day />);
    await userEvent.click(await screen.findByRole("button", { name: "Add activity" }));
    await userEvent.click(await screen.findByRole("button", { name: "Add Colosseum" }));
    await waitFor(() => expect(api.savePersonalPlan).toHaveBeenCalled());
  });

  it("asks before resetting, then deletes my plan and shows the group plan again", async () => {
    api.fetchPersonalPlans.mockResolvedValue([plan([COLOSSEUM])]);
    api.deletePersonalPlan.mockResolvedValue(undefined);
    render(<Day />);
    await userEvent.click(await screen.findByRole("button", { name: "Reset to group plan" }));
    const dialog = await screen.findByRole("dialog");
    expect(api.deletePersonalPlan).not.toHaveBeenCalled();
    await userEvent.click(within(dialog).getByRole("button", { name: "Delete my plan" }));

    await waitFor(() => expect(api.deletePersonalPlan).toHaveBeenCalledWith("t1", DAY));
    expect(await toggle("Group plan")).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByTestId("group-list")).toBeInTheDocument();
  });

  it("keeps my plan if the reset is cancelled", async () => {
    api.fetchPersonalPlans.mockResolvedValue([plan([COLOSSEUM])]);
    render(<Day />);
    await userEvent.click(await screen.findByRole("button", { name: "Reset to group plan" }));
    await userEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Keep my plan" }));
    expect(api.deletePersonalPlan).not.toHaveBeenCalled();
    expect(screen.getByRole("button", { name: "Remove Colosseum" })).toBeInTheDocument();
  });

  it("says when the group plan for the date has changed", async () => {
    api.fetchPersonalPlans.mockResolvedValue([plan([COLOSSEUM], { stopChanged: true, groupStopName: "Florence" })]);
    render(<Day />);
    expect(await screen.findByText(/group plan for this date has changed/)).toHaveTextContent("Florence");
  });
});

describe("my plan's cards", () => {
  it("number their stops from the pin number, show the time like the group's cards, and keep the must-visit badge", async () => {
    api.fetchPersonalPlans.mockResolvedValue([plan([{ ...COLOSSEUM, startTime: "07:35", endTime: "08:20", mustVisit: true }, FORUM])]);
    function Numbered() {
      const personal = usePersonalPlans("t1", true, 1);
      return (
        <PersonalPlanDay day={DAY} personal={personal} groupVisits={[]} firstNumber={4}>
          <p>group</p>
        </PersonalPlanDay>
      );
    }
    render(<Numbered />);
    const first = (await screen.findByRole("button", { name: "Remove Colosseum" })).closest("article") as HTMLElement;
    expect(within(first).getByText("4")).toBeInTheDocument();
    expect(within(first).getByText("7:35 AM – 8:20 AM")).toBeInTheDocument();
    expect(within(first).getByText("Must-visit")).toBeInTheDocument();
    const second = screen.getByRole("button", { name: "Remove Forum" }).closest("article") as HTMLElement;
    expect(within(second).getByText("5")).toBeInTheDocument();
    expect(within(second).getByText("11:00 AM – 12:00 PM")).toBeInTheDocument();
    expect(within(second).queryByText("Must-visit")).not.toBeInTheDocument();
  });
});

describe("the stop count in the day header", () => {
  it("follows the plan being shown", async () => {
    api.fetchPersonalPlans.mockResolvedValue([plan([COLOSSEUM, FORUM])]);
    api.savePersonalPlan.mockImplementation(async (_t: string, _d: string, visits: PersonalVisit[]) => plan(visits));
    render(<Day groupTotal={5} />);
    await screen.findByText("Your plan. Only you can see this.");
    expect(screen.getByTestId("count")).toHaveTextContent("2");
    await userEvent.click(screen.getByRole("button", { name: "Remove Forum" }));
    await waitFor(() => expect(screen.getByTestId("count")).toHaveTextContent("1"));
    await userEvent.click(screen.getByRole("button", { name: "Group plan" }));
    expect(screen.getByTestId("count")).toHaveTextContent("5");
  });

  it("is the group's count when no plan exists to show", () => {
    expect(shownStopCount(4, null, true)).toBe(4);
    expect(shownStopCount(4, plan([COLOSSEUM]), false)).toBe(4);
    expect(shownStopCount(4, plan([COLOSSEUM]), true)).toBe(1);
  });
});

describe("a failed save", () => {
  it("shows the error, puts the last saved plan back, and never looks saved", async () => {
    api.fetchPersonalPlans.mockResolvedValue([plan([COLOSSEUM, FORUM])]);
    api.savePersonalPlan.mockRejectedValue(new ApiError(422, "PLAN_EDIT_INVALID", "Forum is closed at that time."));
    render(<Day />);
    await userEvent.click(await screen.findByRole("button", { name: "Remove Forum" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Forum is closed at that time.");
    expect(screen.getByRole("button", { name: "Remove Forum" })).toBeInTheDocument(); // still in the saved plan
    expect(screen.getByTestId("count")).toHaveTextContent("2");
    expect(screen.queryByText("Saving…")).not.toBeInTheDocument();
  });

  it("shows the error when creating fails, and offers to try again", async () => {
    api.createPersonalPlan.mockRejectedValue(new ApiError(503, "SERVICE_UNAVAILABLE", "Try again in a moment."));
    render(<Day />);
    await userEvent.click(await toggle("My plan"));
    await userEvent.click(screen.getByRole("button", { name: "Create my plan" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Try again in a moment.");
    expect(screen.getByRole("button", { name: "Create my plan" })).toBeEnabled();
  });

  it("runs one save at a time", async () => {
    api.fetchPersonalPlans.mockResolvedValue([plan([COLOSSEUM, FORUM, PANTHEON])]);
    let finish: (p: PersonalPlan) => void = () => {};
    api.savePersonalPlan.mockReturnValue(new Promise<PersonalPlan>((resolve) => (finish = resolve)));
    render(<Day />);
    await userEvent.click(await screen.findByRole("button", { name: "Remove Forum" }));
    expect(await screen.findByText("Saving…")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Remove Pantheon" })).toBeDisabled();
    finish(plan([COLOSSEUM, PANTHEON]));
    await waitFor(() => expect(screen.queryByText("Saving…")).not.toBeInTheDocument());
    expect(api.savePersonalPlan).toHaveBeenCalledTimes(1);
  });
});

describe("Additional Activities while My plan is showing", () => {
  it("can't add to the group plan: its places to put it are off screen and the page's add is refused", async () => {
    api.fetchPersonalPlans.mockResolvedValue([plan([COLOSSEUM])]);
    render(<Day />);
    await screen.findByText("Your plan. Only you can see this.");
    expect(screen.queryByRole("button", { name: "Place it here" })).not.toBeInTheDocument();
    expect(screen.getByTestId("group-add-refusal")).toHaveTextContent("Day 1 is showing your plan. Switch to the group plan to add to it.");

    await userEvent.click(screen.getByRole("button", { name: "Group plan" }));
    expect(screen.getByRole("button", { name: "Place it here" })).toBeInTheDocument();
    expect(screen.getByTestId("group-add-refusal")).toHaveTextContent("allowed");
  });
});

describe("the map's stops", () => {
  const group = (id: string, dayNumber: number): TripLocation => ({ id, name: id, dayNumber, placeId: `p-${id}`, latitude: 1, longitude: 2 });
  const days = [{ dayNumber: 1, planDate: DAY }, { dayNumber: 2, planDate: "2026-11-03" }];

  it("swaps only the day showing My plan for its own visits", () => {
    const stops = withPersonalStops([group("a", 1), group("b", 2)], days, { [DAY]: [{ ...COLOSSEUM, location: { lat: 41.9, lng: 12.5 } }] });
    expect(stops.map((s) => s.id)).toEqual([`personal-${DAY}-0`, "b"]); // in place: pin numbers follow the days' order
    expect(stops[0]).toMatchObject({ dayNumber: 1, latitude: 41.9, longitude: 12.5, name: "Colosseum" });
  });

  it("numbers my plan's first stop after the stops before it, as its pin is", () => {
    const stops = withPersonalStops(
      [group("a", 1), group("a2", 1), group("b", 2)],
      days,
      { "2026-11-03": [COLOSSEUM, FORUM] },
    );
    expect(stops.map((s) => s.id)).toEqual(["a", "a2", "personal-2026-11-03-0", "personal-2026-11-03-1"]);
    expect(firstPinNumber(stops, "2026-11-03")).toBe(3);
    expect(firstPinNumber(stops, null)).toBe(1);
  });

  it("leaves the group's stops alone when no day shows My plan", () => {
    const stops = [group("a", 1)];
    expect(withPersonalStops(stops, days, {})).toBe(stops);
  });

  it("offers the group day's visits (with a place id) back to the picker", () => {
    expect(candidatesFromLocations([group("a", 1), { id: "x", name: "No id" }]).map((c) => c.placeId)).toEqual(["p-a"]);
  });
});
