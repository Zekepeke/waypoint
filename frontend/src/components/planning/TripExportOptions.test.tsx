import { act, fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import TripExportOptions from "@/components/planning/TripExportOptions";

const icsButton = () => screen.getByRole("button", { name: /Calendar file \(\.ics\)/ });
const pdfButton = () => screen.getByRole("button", { name: /PDF itinerary/ });

describe("TripExportOptions", () => {
  it("shows the options as unavailable until the trip loads", () => {
    render(<TripExportOptions />);
    expect(screen.getByText("Coming soon")).toBeInTheDocument();
    expect(icsButton()).toBeDisabled();
    expect(pdfButton()).toBeDisabled();
    expect(icsButton()).toHaveAttribute("title", "Export isn't available yet");
  });

  it("exports in the chosen format, blocking both buttons while it runs", async () => {
    let finish: () => void = () => {};
    const onExport = vi.fn(() => new Promise<void>((resolve) => (finish = resolve)));
    render(<TripExportOptions onExport={onExport} />);
    expect(screen.getByText("All activities and meals")).toBeInTheDocument();

    fireEvent.click(icsButton());
    expect(onExport).toHaveBeenCalledWith("ics");
    expect(icsButton()).toBeDisabled();
    expect(pdfButton()).toBeDisabled();

    await act(async () => finish());
    expect(icsButton()).toBeEnabled();
    expect(icsButton()).toHaveTextContent("✓");
    expect(screen.getByText(/For Google Calendar, open/)).toBeInTheDocument();
  });

  it("doesn't show the calendar import steps after a PDF export", async () => {
    const onExport = vi.fn(() => Promise.resolve());
    render(<TripExportOptions onExport={onExport} />);
    await act(async () => fireEvent.click(pdfButton()));
    expect(onExport).toHaveBeenCalledWith("pdf");
    expect(pdfButton()).toHaveTextContent("✓");
    expect(screen.queryByText(/For Google Calendar, open/)).not.toBeInTheDocument();
  });

  it("shows why an export failed, and clears it on the next try", async () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    const onExport = vi
      .fn<(format: string) => Promise<void>>()
      .mockRejectedValueOnce(new Error("This trip doesn't have a plan to export yet."))
      .mockRejectedValueOnce("not an error")
      .mockResolvedValueOnce(undefined);
    render(<TripExportOptions onExport={onExport} />);

    await act(async () => fireEvent.click(icsButton()));
    expect(screen.getByText("This trip doesn't have a plan to export yet.")).toBeInTheDocument();
    expect(icsButton()).not.toHaveTextContent("✓");

    await act(async () => fireEvent.click(icsButton()));
    expect(screen.getByText("Couldn't export this trip. Please try again.")).toBeInTheDocument();

    await act(async () => fireEvent.click(icsButton()));
    expect(screen.queryByText("Couldn't export this trip. Please try again.")).not.toBeInTheDocument();
    expect(icsButton()).toHaveTextContent("✓");
  });
});
