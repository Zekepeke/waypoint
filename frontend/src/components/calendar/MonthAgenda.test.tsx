import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import MonthAgenda, { type AgendaDay } from "@/components/calendar/MonthAgenda";

const days: AgendaDay[] = [
  {
    dayNumber: 1,
    dateStr: "2027-05-14",
    stopName: "Chicago",
    items: [
      { id: "a", type: "activity", name: "Art Institute", startTime: "10:00" },
      { id: "t", type: "transit" },
      { id: "m", type: "meal", name: "Lou Mitchell's", startTime: "12:30" },
    ],
  },
  { dayNumber: 2, dateStr: "2027-05-15", stopName: "Chicago", items: [] },
];

const renderAgenda = (overrides: Partial<Parameters<typeof MonthAgenda>[0]> = {}) => {
  const props = {
    days,
    selectedDayNumber: null,
    logisticsOn: () => [],
    formatTime: (t?: string | null) => t ?? "",
    onOpenDay: vi.fn(),
    onOpenItem: vi.fn(),
    ...overrides,
  };
  render(<MonthAgenda {...props} />);
  return props;
};

describe("MonthAgenda", () => {
  it("lists each trip day with its date and its visits, not the travel between them", () => {
    renderAgenda();
    const [first, second] = screen.getAllByRole("listitem").filter((li) => li.parentElement?.tagName === "OL");
    expect(first).toHaveTextContent("Fri");
    expect(first).toHaveTextContent("14");
    expect(within(first).getAllByRole("button").map((b) => b.textContent)).toEqual([
      "Open day",
      "10:00Art Institute",
      "12:30Lou Mitchell's",
    ]);
    expect(second).toHaveTextContent("Nothing planned.");
  });

  it("opens a day or a visit, as the month grid does", () => {
    const props = renderAgenda();
    fireEvent.click(screen.getByRole("button", { name: "Open Day 2, Sat 15" }));
    expect(props.onOpenDay).toHaveBeenCalledWith(2);
    fireEvent.click(screen.getByRole("button", { name: /Art Institute/ }));
    expect(props.onOpenItem).toHaveBeenCalledWith("a");
  });

  it("says so when the trip has no days in the month", () => {
    renderAgenda({ days: [] });
    expect(screen.getByText(/no days this month/)).toBeInTheDocument();
  });
});
