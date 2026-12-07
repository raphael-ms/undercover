import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { InstructionsPage } from "./InstructionsPage";
import { stubApi } from "./testing";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

it("shows both sets of instructions, read only", async () => {
  stubApi({
    "/api/instructions": {
      queue: "# Running the queue",
      claim: "# Working a claim",
    },
  });
  render(<InstructionsPage />);
  expect(await screen.findByText("# Running the queue")).toBeDefined();
  expect(screen.getByText("# Working a claim")).toBeDefined();
  expect(
    screen.getByRole("heading", { name: "Running the queue" }),
  ).toBeDefined();
  expect(
    screen.getByRole("heading", { name: "Working a claim" }),
  ).toBeDefined();
  expect(screen.queryByRole("textbox")).toBeNull();
  expect(screen.queryByRole("button")).toBeNull();
});

it("says when the instructions cannot load", async () => {
  stubApi({});
  render(<InstructionsPage />);
  expect(
    await screen.findByText("Could not load the instructions."),
  ).toBeDefined();
});
