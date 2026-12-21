import { test } from "node:test";
import assert from "node:assert/strict";
import { dates, filename, budgetStatus, splitDays } from "../src/utils/trips.js";
test("Export a safe destination filename", () =>
  assert.equal(
    filename({ destination: "Goa, India", start_date: "2030-03-01" }),
    "ThinkAway_Goa_2030-03-01.pdf",
  ));
test("Dates preserve calendar boundaries", () =>
  assert.match(dates({ start_date: "2030-01-01" }), /1 Jan 2030/));
test("Use server verdict and difference", () => {
  assert.equal(
    budgetStatus({ within_budget: false, difference_inr: -200 }),
    "Over budget · ₹200 exceeded",
  );
  assert.equal(
    budgetStatus({ within_budget: true, difference_inr: 0 }),
    "Within budget · ₹0 remaining",
  );
  assert.equal(budgetStatus({}), "No budget set");
});

test("Do not claim missing travel quotes are within budget", () => {
  assert.match(budgetStatus({ partial: true, within_budget: null }), /Partial estimate/);
});

test("Group Groq day headings in the itinerary and PDF", () => {
  const days = "## Day 1\nArrival\n## Day\u202f2\nWalk\n## Day\u00a03\nFly";
  assert.equal(splitDays(days).length, 3);
  const sections = splitDays("Overview\n" + days);
  assert.equal(sections.length, 4);
  assert.equal(sections[2], "## Day\u202f2\nWalk\n");
  assert.equal(sections.join(""), "Overview\n" + days);
});
