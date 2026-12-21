export async function api(path, method = "GET", body, version) {
  const res = await fetch("/api/" + path, {
    method,
    credentials: "same-origin",
    headers: {
      ...(version ? { "If-Match": version } : {}),
      "X-ThinkAway": "1",
      ...(body ? { "Content-Type": "application/json" } : {}),
    },
    body: body ? JSON.stringify(body) : undefined,
  });
  const data = await res.json().catch(() => null);
  if (res.status === 429) {
    const message = typeof data?.detail === "string"
      ? data.detail
      : "Usage limit reached. Please try again later.";
    const error = new Error(message);
    error.status = 429;
    throw error;
  }
  if (res.status === 401 && path !== "session" && path !== "login")
    window.dispatchEvent(new Event("signedout"));
  if (!res.ok || !data || data.status === "error")
    throw new Error(
      data?.detail ||
        data?.message ||
        "Unable to reach the planner. Please retry.",
    );
  return data;
}
