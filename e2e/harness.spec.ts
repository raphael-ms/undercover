import { expect, test } from "@playwright/test";

test("the queue shows the run's to-do list and a claim shows what it read", async ({
  page,
  request,
}) => {
  const started = await request.post("/api/runs", { data: { cap: 2 } });
  const { run_id } = (await started.json()) as { run_id: string };
  const run = `/api/runs/${run_id}`;
  await request.put(`${run}/todos`, {
    data: {
      todos: [
        { content: "Work CLM-1005", status: "in_progress" },
        { content: "Work CLM-1006", status: "todo" },
      ],
    },
  });

  const decided = "/api/claims/CLM-1005";
  await request.post(`${decided}/start`, { data: { run_id } });
  await request.post(`${decided}/steps`, {
    data: {
      kind: "tool_call",
      text: 'read_section({"document": "claims-manual", "number": 9})',
    },
  });
  await request.post(`${decided}/steps`, {
    data: { kind: "reading", text: "Claims manual, 9. Repeat claims" },
  });
  await request.post(`${decided}/decision`, {
    data: {
      decision: "decline",
      payout: 0,
      reason: "The wording excludes it.",
      policy_section: "Section 9, General exclusions",
    },
  });

  const failed = "/api/claims/CLM-1006";
  await request.post(`${failed}/start`, { data: { run_id } });
  await request.post(`${failed}/fail`, {
    data: { error: "RuntimeError: Provider returned error 502" },
  });
  await request.put(`${run}/todos`, {
    data: {
      todos: [
        { content: "Work CLM-1005", status: "done" },
        { content: "Work CLM-1006", status: "todo" },
      ],
    },
  });

  await page.goto("/");
  const todos = page.getByRole("list", { name: "To-do list" });
  await expect(todos.getByRole("listitem")).toHaveText([
    "DoneWork CLM-1005",
    "To doWork CLM-1006",
  ]);
  await expect(page.getByText(/2 of 2 claims started/)).toBeVisible();

  await page.getByRole("link", { name: "CLM-1005" }).click();
  await expect(
    page
      .getByRole("region", { name: "Sections read" })
      .getByText("Claims manual, 9. Repeat claims"),
  ).toBeVisible();

  await page.goto("/#/claims/CLM-1006");
  await expect(page.getByText("Failed attempt", { exact: true })).toBeVisible();
  await expect(
    page.getByText("RuntimeError: Provider returned error 502"),
  ).toBeVisible();
});
