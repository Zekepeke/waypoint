import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import DayReasons from "@/components/planning/DayReasons";
import type { TripPlanResponse } from "@/lib/api";
import { adaptPlanToTripLocations } from "@/lib/tripAdapter";

describe("DayReasons", () => {
  it("lists why the day is planned this way", () => {
    render(
      <DayReasons
        planDate="2026-12-05"
        reasons={[
          { code: "rain_moved", params: { from: "2026-12-05", to: "2026-12-06", chance: 90 } },
          { code: "sunset", params: { time: "16:31" } },
        ]}
      />
    );
    const list = screen.getByRole("list", { name: "Why this day is planned this way" });
    expect(list).toHaveTextContent("Outdoor day moved to Sun, Dec 6, a drier date.");
    expect(list).toHaveTextContent("Outdoor stops end before sunset at 4:31 PM.");
  });

  it("shows nothing for a day without reasons", () => {
    const { container } = render(<DayReasons reasons={[]} planDate="2026-12-05" />);
    expect(container).toBeEmptyDOMElement();
  });

  it("passes a plan's reasons through to its days, and an old plan's days have none", () => {
    const plan = {
      tripId: "t",
      status: "complete",
      days: [
        { date: "2026-12-05", dayIndex: 0, kind: "explore", stopName: "Barcelona", activities: [], reasons: [{ code: "typical_weather" }] },
        { date: "2026-12-06", dayIndex: 1, kind: "explore", stopName: "Barcelona", activities: [] },
      ],
    } as unknown as TripPlanResponse;
    const { days } = adaptPlanToTripLocations(plan, null);
    expect(days[0].dayReasons).toEqual([{ code: "typical_weather" }]);
    expect(days[1].dayReasons).toEqual([]);
    const { container } = render(<DayReasons reasons={days[1].dayReasons} planDate={days[1].planDate} />);
    expect(container).toBeEmptyDOMElement();
  });
});
