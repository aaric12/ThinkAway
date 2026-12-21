export const inr = (n) =>
  new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    maximumFractionDigits: 2,
    minimumFractionDigits: 0,
  }).format(n);
export const dates = (c) =>
  [c.start_date, c.end_date]
    .filter(Boolean)
    .map((d) =>
      new Date(d + "T00:00:00Z").toLocaleDateString("en-GB", {
        day: "numeric",
        month: "short",
        year: "numeric",
        timeZone: "UTC",
      }),
    )
    .join(" – ");
export const filename = (c) =>
  "ThinkAway_" +
  c.destination.split(",")[0].replace(/[^a-z0-9-]/gi, "_") +
  "_" +
  c.start_date +
  ".pdf";
export function budgetStatus(b) {
  if (b.partial) return "Partial estimate · unavailable costs excluded";
  if (b.within_budget == null) return "No budget set";
  return (
    (b.within_budget ? "Within budget · " : "Over budget · ") +
    inr(Math.abs(b.difference_inr)) +
    (b.within_budget ? " remaining" : " exceeded")
  );
}

// Model headings can contain non-breaking or narrow non-breaking spaces.
export const splitDays = (text) => text.split(/(?=^## Day[^\S\r\n]+\d+)/m);
