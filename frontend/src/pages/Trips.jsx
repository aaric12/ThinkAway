import { useState, useEffect } from "react";
import { Link } from "react-router-dom";
import {
  ArrowRight,
  MapPin,
  CalendarDays,
  BriefcaseBusiness,
  Clock3,
  Trash2,
  Plus,
} from "lucide-react";
import { api } from "../services/api";
import { dates } from "../utils/trips";
import { useAccount } from "../hooks/useAccount";
import { Busy, Problem, Prompt } from "../components/Common";
import { useStart } from "./Home";
const labels = {
  clarify: "Needs details",
  awaiting_approval: "Awaiting approval",
  completed: "Completed",
};
export default function Trips({ dashboard = false }) {
  const { user } = useAccount(),
    start = useStart();
  const [data, set] = useState(null),
    [error, fail] = useState(""),
    [filter, choose] = useState("all"),
    [deleting, remove] = useState(null);
  function load() {
    fail("");
    api("trips")
      .then(set)
      .catch((e) => fail(e.message));
  }
  useEffect(load, []);
  async function discard(t) {
    if (
      !confirm(
        "Delete " +
          (t.destination || "this draft") +
          " from your saved trips? You cannot reopen it. The server retains planning checkpoints.",
      )
    )
      return;
    remove(t.thread_id);
    try {
      await api("trips/" + t.thread_id, "DELETE");
      set({
        ...data,
        items: data.items.filter((x) => x.thread_id !== t.thread_id),
      });
    } catch (e) {
      fail(e.message);
    } finally {
      remove(null);
    }
  }
  if (error) return <Problem error={error} retry={load} />;
  if (!data) return <Busy />;
  const trips = data.items,
    upcoming = trips.filter(
      (t) => t.status === "completed" && t.start_date >= data.today,
    ),
    pending = trips.filter((t) => t.status === "awaiting_approval");
  const visible = dashboard
    ? trips.slice(0, 5)
    : filter === "all"
      ? trips
      : trips.filter((t) => t.status === filter);
  return (
    <div className="stack">
      {dashboard ? (
        <>
          <div>
            <h1>Welcome, {user.name.split(" ")[0]}</h1>
            <p className="muted">Where would you like to go next?</p>
          </div>
          <section className="dashboard-prompt night">
            <Prompt send={start} hint="Plan a new trip" />
          </section>
          <div className="stats">
            {[
              [BriefcaseBusiness, "Saved trips", trips.length],
              [CalendarDays, "Upcoming trips", upcoming.length],
              [Clock3, "Awaiting approval", pending.length],
            ].map(([Icon, name, value]) => (
              <div className="panel row" key={name}>
                <div className="glyph">
                  <Icon />
                </div>
                <div>
                  <small>{name}</small>
                  <h2>{value}</h2>
                </div>
              </div>
            ))}
          </div>
        </>
      ) : (
        <div className="between">
          <h1>My Trips</h1>
          <Link className="btn primary" to="/planner">
            <Plus />
            New Trip
          </Link>
        </div>
      )}
      <section className="panel stack">
        <div className="between">
          <h2>{dashboard ? "Recent trips" : "Saved trips"}</h2>
          {dashboard ? (
            <Link className="text-link row" to="/trips">
              View all <ArrowRight />
            </Link>
          ) : (
            <select
              aria-label="Filter trips"
              value={filter}
              onChange={(e) => choose(e.target.value)}
            >
              <option value="all">All statuses</option>
              {Object.entries(labels).map(([k, v]) => (
                <option key={k} value={k}>
                  {v}
                </option>
              ))}
            </select>
          )}
        </div>
        {visible.length === 0 ? (
          <div className="empty">
            <BriefcaseBusiness />
            <h2>
              {trips.length
                ? "No matching trips"
                : "Your trips will appear here"}
            </h2>
            <p>
              {trips.length
                ? "Choose another status."
                : "Start a plan to save a draft and return to it later."}
            </p>
            {!trips.length && (
              <Link className="btn dark" to="/planner">
                Open planner <ArrowRight />
              </Link>
            )}
          </div>
        ) : (
          visible.map((t) => (
            <div className="between trip" key={t.thread_id}>
              <div className="row">
                <div className="glyph">
                  <MapPin />
                </div>
                <div>
                  <h3>{t.destination || "New trip"}</h3>
                  <small>{t.start_date ? dates(t) : "Dates to confirm"}</small>
                </div>
              </div>
              <div className="row">
                <span
                  className={
                    "badge " + (t.status === "completed" ? "good" : "warning")
                  }
                >
                  {labels[t.status]}
                </span>
                <Link className="btn" to={"/trips/" + t.thread_id}>
                  {t.status === "completed" ? "View Trip" : "Continue Planning"}
                  <ArrowRight />
                </Link>
                {!dashboard && (
                  <button
                    disabled={!!deleting}
                    className="trash"
                    aria-label={"Delete " + (t.destination || "draft")}
                    onClick={() => discard(t)}
                  >
                    <Trash2 />
                  </button>
                )}
              </div>
            </div>
          ))
        )}
      </section>
    </div>
  );
}
