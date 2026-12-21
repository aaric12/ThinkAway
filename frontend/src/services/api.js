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
  if (res.status === 401 && path !== "session" && path !== "login")
    window.dispatchEvent(new Event("signedout"));
  if (
    !res.ok &&
    res.status === 422 &&
    ["login", "register", "account"].includes(path)
  )
    throw new Error("Check your name, email and password length.");
  if (!res.ok || !data || data.status === "error")
    throw new Error(
      data?.detail ||
        data?.message ||
        "Unable to reach the planner. Please retry.",
    );
  return data;
}
