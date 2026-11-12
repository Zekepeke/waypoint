import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import PlaceAndPrice, { tripPriceLabel } from "@/components/browse/TripPrice";

describe("a trip's price on its photo", () => {
  it("sits at the end of the place's line: what the trip costs one traveler", () => {
    render(<PlaceAndPrice place="Lisbon" title="Lisbon, Portugal" costUsd={1014.4} />);
    const line = screen.getByText("Lisbon").parentElement as HTMLElement;
    const price = screen.getByLabelText("About $1,014 per traveler");
    expect(line).toContainElement(price);
    expect(line.lastElementChild).toBe(price); // the right end of the line
    expect(screen.getByText("Lisbon")).toHaveAttribute("title", "Lisbon, Portugal");
  });

  it("isn't there until the price is known", () => {
    render(<PlaceAndPrice place="Lisbon" costUsd={null} />);
    expect(screen.queryByText(/\$/)).toBeNull();
    expect(tripPriceLabel(0)).toBeNull();
    expect(tripPriceLabel(undefined)).toBeNull();
  });
});
