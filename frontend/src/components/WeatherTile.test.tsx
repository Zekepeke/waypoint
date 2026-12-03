import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { DayWeatherTile } from "@/components/WeatherTile";

describe("DayWeatherTile (compact, the day header)", () => {
  it("shows the sunset and marks a typical day", () => {
    render(
      <DayWeatherTile
        variant="compact"
        weather={{ maxTemperature: 45, minTemperature: 33, sunset: "2026-12-19T16:31", isHistoricalAverage: true, source: "typical" }}
      />
    );
    expect(screen.getByText(/^Sunset \d{1,2}:31/)).toBeInTheDocument();
    expect(screen.getByText("Typical for this time of year")).toBeInTheDocument();
  });

  it("leaves both out for a forecast without a sunset", () => {
    render(<DayWeatherTile variant="compact" weather={{ maxTemperature: 45, source: "forecast" }} />);
    expect(screen.queryByText(/Sunset/)).not.toBeInTheDocument();
    expect(screen.queryByText("Typical for this time of year")).not.toBeInTheDocument();
  });
});
