import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import BookingDetails from "@/components/bookings/BookingDetails";

describe("BookingDetails", () => {
  it("shows it's booked, its type, confirmation number, when it ends and its notes", () => {
    render(
      <BookingDetails booking={{ type: "flight", confirmationNumber: "QX7Z2P", endDate: "2026-11-04", endTime: "06:15",
                                 notes: "JFK to CDG. Seat 32A" }} />,
    );
    expect(screen.getByText("Booked")).toBeInTheDocument();
    expect(screen.getByText("Flight")).toBeInTheDocument();
    expect(screen.getByText("QX7Z2P")).toBeInTheDocument();
    expect(screen.getByText("Lands Wed, Nov 4 at 06:15")).toBeInTheDocument();
    expect(screen.getByText("JFK to CDG. Seat 32A")).toBeInTheDocument();
  });

  it("leaves out what the booking doesn't have", () => {
    render(<BookingDetails booking={{ type: "restaurant" }} />);
    expect(screen.getByText("Restaurant")).toBeInTheDocument();
    expect(screen.queryByText("Confirmation")).not.toBeInTheDocument();
    expect(screen.queryByText("Notes")).not.toBeInTheDocument();
  });
});
