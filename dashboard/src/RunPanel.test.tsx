import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { Run } from "./api";
import { RunPanel } from "./RunPanel";
import { stubApi } from "./testing";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const run: Run = {
  run_id: "run-1",
  cap: 5,
  started_at: "2026-12-07T10:00:00+00:00",
  finished_at: null,
  claims_started: 2,
  todos: [
    { content: "Work CLM-1001", status: "done" },
    { content: "Work CLM-1004", status: "left_for_handler" },
    { content: "Work CLM-1007", status: "in_progress" },
    { content: "Work CLM-1009", status: "todo" },
  ],
  still_to_work: ["CLM-1007", "CLM-1009"],
  summary: null,
};

it("shows the to-do list in order with its states", async () => {
  stubApi({ "/api/runs/latest": run });
  render(<RunPanel />);
  const items = within(
    await screen.findByRole("list", { name: "To-do list" }),
  ).getAllByRole("listitem");
  expect(items.map((item) => item.textContent)).toEqual([
    "DoneWork CLM-1001",
    "Left for a handlerWork CLM-1004",
    "In progressWork CLM-1007",
    "To doWork CLM-1009",
  ]);
  expect(screen.getByText(/2 of 5 claims started/)).toBeDefined();
  expect(screen.getByText(/Still running/)).toBeDefined();
});

it("shows the summary once the run finishes", async () => {
  stubApi({
    "/api/runs/latest": {
      ...run,
      finished_at: "2026-12-07T10:05:00+00:00",
      summary: "Four claims worked: two approved, one declined, one referred.",
    },
  });
  render(<RunPanel />);
  expect(
    await screen.findByText(
      "Four claims worked: two approved, one declined, one referred.",
    ),
  ).toBeDefined();
  expect(screen.getByText(/Finished/)).toBeDefined();
});

it("says when the agent has not planned yet", async () => {
  stubApi({ "/api/runs/latest": { ...run, todos: [] } });
  render(<RunPanel />);
  expect(
    await screen.findByText("The agent has not written its to-do list yet."),
  ).toBeDefined();
});

it("says when there are no runs yet", async () => {
  stubApi({});
  render(<RunPanel />);
  expect(await screen.findByText("No runs yet.")).toBeDefined();
});
