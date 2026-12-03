import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import TripWrapUp from "@/components/trip/TripWrapUp";
import type { PlaceReviews } from "@/lib/travel";

const PLACES = [
  { key: "belem", name: "Belém Tower", day: 1 },
  { key: "alfama", name: "Alfama", day: 1 },
  { key: "sintra", name: "Sintra", day: 2 },
];
const review = (uid: string, key: string, name: string, stars: number) => ({
  activityKey: key, placeName: name, day: 1, uid, username: uid, stars, text: "", createdAt: "", updatedAt: "",
});
// The member already rated Belém Tower; someone else rated Alfama.
const REVIEWS: PlaceReviews = {
  reviews: [review("me", "belem", "Belém Tower", 5), review("ana", "alfama", "Alfama", 4)],
  places: { belem: { average: 5, count: 1 }, alfama: { average: 4, count: 1 } },
};

describe("wrapping up the trip", () => {
  it("lists every place, and shows the member's earlier ratings on them", async () => {
    const onSave = vi.fn(async () => {});
    render(<TripWrapUp places={PLACES} placeReviews={REVIEWS} tripReviews={null} myUid="me" onSave={onSave}
      submitLabel="Rate and end trip" />);
    for (const name of ["Belém Tower", "Alfama", "Sintra"]) {
      expect(screen.getByRole("radiogroup", { name: `Stars for ${name}` })).toBeInTheDocument();
    }
    expect(screen.getByText("You rated it 5★")).toBeInTheDocument(); // Belém Tower's, already filled in
    expect(screen.getByRole("radio", { name: /^5 stars/, checked: true })).toBeInTheDocument();
    expect(screen.getAllByText(/You rated it/)).toHaveLength(1); // Alfama was someone else's rating
    expect(screen.getByText("1 of 3 rated · optional")).toBeInTheDocument();

    // Changing it says so, and only the changed rating is sent.
    await userEvent.click(screen.getAllByRole("radio", { name: /^3 stars/ })[1]); // Belém Tower (the trip's is first)
    expect(screen.getByText("You rated it 5★ (changing it)")).toBeInTheDocument();
    await userEvent.click(screen.getAllByRole("radio", { name: /^4 stars/ })[0]); // the trip
    await userEvent.click(screen.getByRole("button", { name: "Rate and end trip" }));
    expect(onSave).toHaveBeenCalledWith(expect.objectContaining({ places: [{ key: "belem", stars: 3 }] }));
    // The stars stay where they are: no word beside them ("Great") to push them over as they're picked.
    expect(screen.queryByText(/^(Poor|Fair|Good|Great|Loved it)$/)).toBeNull();
  });
});
