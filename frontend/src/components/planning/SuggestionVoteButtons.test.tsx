import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import SuggestionVoteButtons from "@/components/planning/SuggestionVoteButtons";

const usernames = { me: "jianing", alex: "alex", sam: "sam" };

describe("SuggestionVoteButtons", () => {
  it("shows how many voted for it, who, and whether the caller did", () => {
    render(
      <SuggestionVoteButtons
        placeName="Sagrada Família"
        votes={{ me: "up", alex: "up" }}
        myUid="me"
        usernames={usernames}
        onVote={() => {}}
      />,
    );
    const vote = screen.getByRole("button", { name: "Take back your vote for Sagrada Família" });
    expect(vote).toHaveAttribute("aria-pressed", "true");
    expect(vote).toHaveTextContent("✓ Voted2");
    expect(vote).toHaveAttribute("title", "Take back your vote (you, alex)");
    expect(screen.getAllByRole("button")).toHaveLength(1); // no vote against
  });

  it("votes and takes the vote back without opening the card", () => {
    const onVote = vi.fn();
    const onCardClick = vi.fn();
    const { rerender } = render(
      <div onClick={onCardClick}>
        <SuggestionVoteButtons placeName="Park Güell" votes={{ sam: "up" }} myUid="me" usernames={usernames} onVote={onVote} />
      </div>,
    );
    const vote = screen.getByRole("button", { name: "Vote for Park Güell" });
    expect(vote).toHaveAttribute("aria-pressed", "false");
    expect(vote).toHaveTextContent("Vote1");
    fireEvent.click(vote);
    expect(onVote).toHaveBeenLastCalledWith("up");
    expect(onCardClick).not.toHaveBeenCalled();

    rerender(
      <div onClick={onCardClick}>
        <SuggestionVoteButtons placeName="Park Güell" votes={{ sam: "up", me: "up" }} myUid="me" usernames={usernames} onVote={onVote} />
      </div>,
    );
    fireEvent.click(screen.getByRole("button", { name: "Take back your vote for Park Güell" }));
    expect(onVote).toHaveBeenLastCalledWith(null);
  });
});
