import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import PlaceReviews from "@/components/trip/PlaceReviews";
import type { PlaceReviews as Reviews } from "@/lib/travel";

const review = (uid: string, username: string, stars: number, text: string, edited = false) => ({
  activityKey: "belem", placeName: "Belém Tower", day: 1, uid, username, stars, text,
  createdAt: "2026-06-01T10:00:00Z", updatedAt: edited ? "2026-06-01T12:00:00Z" : "2026-06-01T10:00:00Z",
});
const REVIEWS: Reviews = {
  reviews: [review("uid-1", "traveler", 5, "Loved it"), review("uid-2", "ana", 2, "Too crowded", true)],
  places: { belem: { average: 3.5, count: 2 } },
};

describe("a place's reviews (Story 5)", () => {
  it("shows its average and how many, opening to each with their username", async () => {
    render(<PlaceReviews placeKey="belem" placeName="Belém Tower" reviews={REVIEWS} myUid="uid-1" />);
    const summary = screen.getByRole("button", { name: /3\.5/ });
    expect(summary).toHaveTextContent("3.5· 2 reviews");
    expect(screen.queryByRole("list")).toBeNull();
    await userEvent.click(summary);
    const list = screen.getByRole("list", { name: "Reviews of Belém Tower" });
    const [mine, theirs] = within(list).getAllByRole("listitem");
    expect(mine).toHaveTextContent("@traveler");
    expect(within(mine).getByRole("img", { name: "5 out of 5 stars" })).toBeInTheDocument();
    expect(theirs).toHaveTextContent("@ana(edited)");
    expect(theirs).toHaveTextContent("Too crowded");
  });

  it("lets the member edit or delete their own review, and nobody else's", async () => {
    const onSave = vi.fn(async () => {});
    const onDelete = vi.fn(async () => {});
    render(<PlaceReviews placeKey="belem" placeName="Belém Tower" reviews={REVIEWS} myUid="uid-1"
      onSave={onSave} onDelete={onDelete} />);
    await userEvent.click(screen.getByRole("button", { name: /3\.5/ }));
    const [mine, theirs] = within(screen.getByRole("list")).getAllByRole("listitem");
    expect(within(theirs).queryByRole("button", { name: "Edit" })).toBeNull();
    expect(within(theirs).queryByRole("button", { name: "Delete" })).toBeNull();

    await userEvent.click(within(mine).getByRole("button", { name: "Delete" }));
    expect(onDelete).toHaveBeenCalledWith("belem");

    await userEvent.click(within(mine).getByRole("button", { name: "Edit" }));
    expect(screen.getByLabelText("Your review of Belém Tower")).toHaveValue("Loved it");
    await userEvent.click(screen.getByRole("radio", { name: /^4 stars/ }));
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
    expect(onSave).toHaveBeenCalledWith("belem", 4, "Loved it");
  });

  it("offers to review a checked-off place the member hasn't reviewed yet", async () => {
    const onSave = vi.fn(async () => {});
    render(<PlaceReviews placeKey="belem" placeName="Belém Tower" reviews={REVIEWS} myUid="uid-3"
      onSave={onSave} canReview />);
    await userEvent.click(screen.getByRole("button", { name: "Review it" }));
    expect(screen.getByText("How was Belém Tower?")).toBeInTheDocument();
  });

  it("shows nothing for a place with no reviews that can't be reviewed yet", () => {
    const { container } = render(<PlaceReviews placeKey="pena" placeName="Pena Palace" reviews={REVIEWS} myUid="uid-1"
      onSave={vi.fn()} />);
    expect(container).toBeEmptyDOMElement();
  });
});
