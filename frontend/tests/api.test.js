import { test } from "node:test";
import assert from "node:assert/strict";
import { api } from "../src/services/api.js";

test("Preserve actionable usage limits and handle an empty proxy response", async (t) => {
  const detail = "Daily planning limit reached. Try again after midnight UTC.";
  const responses = [
    Response.json({ detail }, { status: 429 }),
    new Response("", { status: 429 }),
  ];
  t.mock.method(globalThis, "fetch", async () => responses.shift());
  await assert.rejects(api("plan", "POST", {}), { status: 429, message: detail });
  await assert.rejects(api("resume", "POST", {}), {
    status: 429,
    message: "Usage limit reached. Please try again later.",
  });
});
