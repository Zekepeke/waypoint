/**
 * Acceptance: the preferences and trip form controls.
 * - airlines to prefer (several) and to avoid, with one card each: never both for one airline;
 * - hotel types to include or exclude with one card each, like trip styles.
 */
import { fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { describe, expect, it } from "vitest";

import IncludeExcludeCard from "@/components/IncludeExcludeCard";
import { cycleState, stateOf, toggleState, type IncludeExcludeLists } from "@/lib/includeExclude";

/** Cards for some choices, kept as the profile and the trip form keep them: preferred (included) and avoided. */
function Choices({ values, testId, disabled = false }: { values: string[]; testId: string; disabled?: boolean }) {
  const [lists, setLists] = useState<IncludeExcludeLists>({ included: [], excluded: [] });
  return (
    <>
      {values.map((value) => (
        <IncludeExcludeCard
          key={value}
          label={value}
          disabled={disabled}
          state={stateOf(value, lists)}
          onCycle={() => setLists(cycleState(value, lists))}
          onToggleInclude={() => setLists(toggleState(value, "include", lists))}
          onToggleExclude={() => setLists(toggleState(value, "exclude", lists))}
        />
      ))}
      <output data-testid={testId}>{JSON.stringify(lists)}</output>
    </>
  );
}

const AIRLINES = ["United Airlines", "Delta Air Lines", "Spirit Airlines"];

function HotelTypes() {
  return <Choices values={["Hotel", "Hostel"]} testId="kinds" />;
}

const lists = (id: string) => JSON.parse(screen.getByTestId(id).textContent ?? "{}");

describe("airlines to prefer or avoid, one card each", () => {
  it("lets several airlines be preferred, in the order picked", () => {
    render(<Choices values={AIRLINES} testId="airlines" />);
    fireEvent.click(screen.getByRole("button", { name: "Include United Airlines" }));
    fireEvent.click(screen.getByRole("button", { name: "Include Delta Air Lines" }));
    expect(lists("airlines")).toEqual({ included: ["United Airlines", "Delta Air Lines"], excluded: [] });
  });

  it("one card moves an airline from preferred to avoided to neither, never both", () => {
    render(<Choices values={AIRLINES} testId="airlines" />);
    fireEvent.click(screen.getByRole("button", { name: /Spirit Airlines: no preference/ }));
    expect(lists("airlines")).toEqual({ included: ["Spirit Airlines"], excluded: [] });
    fireEvent.click(screen.getByRole("button", { name: "Exclude Spirit Airlines" }));
    expect(lists("airlines")).toEqual({ included: [], excluded: ["Spirit Airlines"] });
    fireEvent.click(screen.getByRole("button", { name: /Spirit Airlines: excluded/ }));
    expect(lists("airlines")).toEqual({ included: [], excluded: [] });
  });

  it("can't be changed while flight suggestions are off", () => {
    render(<Choices values={AIRLINES} testId="airlines" disabled />);
    fireEvent.click(screen.getByRole("button", { name: /United Airlines: no preference/ }));
    expect(screen.getByRole("button", { name: "Include United Airlines" })).toBeDisabled();
    expect(lists("airlines")).toEqual({ included: [], excluded: [] });
  });
});

describe("hotel types to include or exclude", () => {
  it("one card cycles a type through include, exclude and off", () => {
    render(<HotelTypes />);
    const card = screen.getByRole("button", { name: /Hostel: no preference/ });
    fireEvent.click(card);
    expect(lists("kinds")).toEqual({ included: ["Hostel"], excluded: [] });
    fireEvent.click(screen.getByRole("button", { name: /Hostel: included/ }));
    expect(lists("kinds")).toEqual({ included: [], excluded: ["Hostel"] });
    fireEvent.click(screen.getByRole("button", { name: /Hostel: excluded/ }));
    expect(lists("kinds")).toEqual({ included: [], excluded: [] });
  });

  it("the ✓ and ✕ buttons include or exclude a type directly", () => {
    render(<HotelTypes />);
    fireEvent.click(screen.getByRole("button", { name: "Exclude Hostel" }));
    fireEvent.click(screen.getByRole("button", { name: "Include Hotel" }));
    expect(lists("kinds")).toEqual({ included: ["Hotel"], excluded: ["Hostel"] });
  });
});
