"use client";

import React from "react";
import { cx } from "@/components/ui/cx";
import type { AssistantToolEvent } from "@/lib/assistant";

/** The tool the backend runs its proposal check under (trip_assistant/changes/validate.py). */
export const CHECK_TOOL = "check_proposal";

/** "running": in progress; "done": finished; "failed": the lookup or edit didn't work; "dropped": the proposal check
 * found something it couldn't fix, so part of the proposal was left out; "fixed": it found something and the
 * assistant fixed it. */
export type StepState = "running" | "done" | "failed" | "dropped" | "fixed";

export type AssistantStep = {
  id: string;
  name: string;
  label: string;
  state: StepState;
  /** The proposal check: an earlier run found a problem (so a clean later run reads "fixed"). */
  found?: boolean;
};

/** A step started. The proposal check shows once, however many times it runs: a later run reuses its row. */
export function stepStarted(steps: AssistantStep[], tool: AssistantToolEvent): AssistantStep[] {
  const id = tool.name === CHECK_TOOL ? CHECK_TOOL : tool.callId;
  if (steps.some((s) => s.id === id)) {
    return steps.map((s) => (s.id === id ? { ...s, state: "running" } : s));
  }
  return [...steps, { id, name: tool.name, label: tool.label ?? "Looking that up", state: "running" }];
}

/** A step finished. The check's row ends "dropped" when its last run still found a problem (that part was left
 * out), "fixed" when an earlier run found one and the last is clean, else "done". */
export function stepFinished(steps: AssistantStep[], tool: AssistantToolEvent): AssistantStep[] {
  const id = tool.name === CHECK_TOOL ? CHECK_TOOL : tool.callId;
  return steps.map((s) => {
    if (s.id !== id) return s;
    if (tool.name !== CHECK_TOOL) return { ...s, state: tool.ok === false ? "failed" : "done" };
    if (tool.ok === false) return { ...s, state: "dropped", found: true };
    return { ...s, state: s.found ? "fixed" : "done" };
  });
}

const NOTE: Partial<Record<StepState, string>> = {
  failed: "didn't work",
  dropped: "part left out",
  fixed: "fixed a problem",
};

function Mark({ state }: { state: StepState }) {
  if (state === "running") return <span className="wp-spinner" aria-hidden="true" style={{ width: 12, height: 12 }} />;
  const failed = state === "failed" || state === "dropped";
  return (
    <svg aria-hidden="true" width="12" height="12" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="2.2"
      className={failed ? "text-(--color-warning)" : "text-(--color-success)"}>
      {failed ? <path d="M4 4l8 8M12 4l-8 8" /> : <path d="m3 8.5 3.2 3L13 4.5" />}
    </svg>
  );
}

const SR_STATE: Record<StepState, string> = {
  running: "in progress",
  done: "done",
  failed: "didn't work",
  dropped: "part of the proposal left out",
  fixed: "a problem was found and fixed",
};

/** What the assistant did for an answer, step by step: live while it works, then kept under the reply. */
export default function AssistantSteps({ steps, className }: { steps: AssistantStep[]; className?: string }) {
  if (steps.length === 0) return null;
  return (
    <ol className={cx("space-y-1", className)} aria-label="What the assistant did">
      {steps.map((step) => (
        <li key={step.id} className="wp-meta flex items-center gap-2 leading-snug" data-state={step.state}>
          <span className="inline-flex w-3 shrink-0 justify-center">
            <Mark state={step.state} />
          </span>
          <span className={cx(step.state === "running" && "text-ink")}>{step.label}</span>
          {NOTE[step.state] && <span className="text-(--color-warning)">{NOTE[step.state]}</span>}
          <span className="sr-only">: {SR_STATE[step.state]}</span>
        </li>
      ))}
    </ol>
  );
}
