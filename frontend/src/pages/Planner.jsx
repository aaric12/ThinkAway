import { useState, useEffect, useRef } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import {
  Check,
  RefreshCw,
  ShieldCheck,
  Workflow,
  Plane,
  Hotel,
  CloudSun,
  Wallet,
  CalendarDays,
  FileCheck,
  Map,
  Plus,
} from "lucide-react";
import { api } from "../services/api";
import { Busy, Problem, Prompt } from "../components/Common";
import Results, { DownloadPlan } from "../components/Results";
const agents = [
  ["guardrail", "Input guardrail", ShieldCheck],
  ["supervisor", "Supervisor", Workflow],
  ["flight", "Flight agent", Plane],
  ["hotel", "Hotel agent", Hotel],
  ["weather", "Weather agent", CloudSun],
  ["budget", "Budget agent", Wallet],
  ["itinerary", "Itinerary agent", CalendarDays],
  ["final", "Final response", FileCheck],
];
function WorkflowPanel({ trip }) {
  return (
    <section className="panel stack">
      <h2>Planning team</h2>
      {agents.map(([key, name, Icon]) => {
        const label = trip?.steps?.[key] || "—";
        return (
          <div key={key} className="between">
            <span className="row">
              <Icon />
              {name}
            </span>
            <small className={label === "Complete" ? "good" : ["Failed", "Unavailable"].includes(label) ? "warning" : ""}>
              {label}
            </small>
          </div>
        );
      })}
      {trip?.routing && <small>{trip.routing.reason}</small>}
    </section>
  );
}
export default function Planner() {
  const { id } = useParams(),
    [search, setSearch] = useSearchParams(),
    thread = id || search.get("trip");
  const [t, set] = useState(null),
    [error, fail] = useState(""),
    [busy, loading] = useState(false),
    [feedback, edit] = useState("");
  const active = useRef(true),
    lock = useRef(false),
    retry = useRef(),
    started = useRef(false);
  async function run(path, body = null) {
    if (lock.current) return;
    lock.current = true;
    loading(true);
    fail("");
    retry.current = () => run(path, body);
    try {
      const data = await api(
        path,
        body ? "POST" : "GET",
        body,
        body?.action ? t?.version : null,
      );
      if (!active.current) return;
      sessionStorage.removeItem("thinkaway.prompt");
      if (!id && data.thread_id !== thread) {
        setSearch({ trip: data.thread_id }, { replace: true });
        return;
      }
      set(data);
      edit("");
    } catch (e) {
      if (e.status === 429) retry.current = null;
      fail(e.message);
    } finally {
      loading(false);
      lock.current = false;
    }
  }
  useEffect(
    () => () => {
      active.current = false;
    },
    [],
  );
  useEffect(() => {
    if (started.current) return;
    started.current = true;
    const query = sessionStorage.getItem("thinkaway.prompt");
    if (thread) run("state/" + encodeURIComponent(thread));
    else if (query) {
      // Consume the login handoff once, even if the API rejects this prompt.
      sessionStorage.removeItem("thinkaway.prompt");
      run("plan", { query });
    }
    // A route key remounts the planner when switching trips.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  const pending = t?.status === "awaiting_approval",
    flightOnly = t?.routing?.selected_agents?.length === 1 && t.routing.selected_agents[0] === "flight",
    done = t?.status === "completed" && (!flightOnly || t.flights?.options?.length > 0),
    clarify = t?.status === "clarify";
  function ask(text) {
    if (!clarify) return run("plan", { query: text });
    run("plan", { thread_id: t.thread_id, query: text });
  }
  function review(action) {
    run("resume", {
      action,
      thread_id: t.thread_id,
      feedback: action === "revise" ? feedback : "",
    });
  }
  return (
    <div className="stack">
      <div className="between">
        <h1>{id ? "Trip details" : "AI planner"}</h1>
        {done && <DownloadPlan trip={t} />}
      </div>
      <div className="split">
        <div className="stack">
          {t && (
            <div className="panel stack">
              <div className="bubble">{t.query}</div>
              <p role="status">
                {pending
                  ? "Your draft is ready for review."
                  : done
                    ? (t.errors?.length ? "Some results are unavailable. Review the notes below." : flightOnly ? "Your flight options are ready." : "Your plan is ready.")
                    : t.message}
              </p>
              {t.feedback && <small>Latest feedback · {t.feedback}</small>}
            </div>
          )}
          {!pending && !done && (!thread || t) && (
            <Prompt
              key={t?.query}
              initial={
                t?.status === "blocked"
                  ? t.query
                  : sessionStorage.getItem("thinkaway.prompt") || ""
              }
              send={ask}
              hint={clarify ? "Your answer" : "Describe your trip"}
              busy={busy}
              label={clarify ? "Continue" : "Plan my trip"}
              quick={!clarify}
            />
          )}
          {busy && <Busy>Processing your request…</Busy>}
          <Problem error={error} retry={retry.current} />
          {pending && (
            <section id="review" className="panel stack">
              <h2>Review trip</h2>
              <strong id="counter">
                Revision {t.revision_count} of {t.revision_limit}
              </strong>
              <a className="text-link" href="#days">
                Jump to daily itinerary
              </a>
              <label>
                What would you change?
                <textarea
                  id="feedback"
                  maxLength="2000"
                  disabled={busy}
                  value={feedback}
                  onChange={(e) => edit(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.ctrlKey && e.key === "Enter" && feedback.trim())
                      review("revise");
                  }}
                  placeholder="More beaches, fewer temples"
                />
              </label>
              {t.revision_count >= t.revision_limit && (
                <p className="warning">
                  Revision limit reached. Another request will finalize the
                  current draft.
                </p>
              )}
              <button
                id="revise"
                disabled={busy || !feedback.trim()}
                onClick={() => review("revise")}
              >
                <RefreshCw />
                Request Changes
              </button>
              <button
                id="approve"
                className="primary"
                disabled={busy}
                onClick={() => review("approve")}
              >
                <Check />
                Approve Trip
              </button>
            </section>
          )}
          {done && (
            <Link className="btn dark" id="reset" to="/planner">
              <Plus />
              Plan another trip
            </Link>
          )}
          <WorkflowPanel trip={t} />
        </div>
        {pending || done || (clarify && t.constraints?.destination && (t.flights?.options?.length > 0 || t.hotels?.options?.length > 0 || t.weather?.daily?.length > 0)) ? (
          <Results trip={t} />
        ) : (
          <div className="panel empty">
            <Map />
            <h2>{busy ? "Working on your trip" : "Your trip overview"}</h2>
            <p>
              {busy
                ? "Results will appear when the planner responds."
                : "Tell us your destination, departure city, dates and budget. Or ask about just one part of a trip."}
            </p>
          </div>
        )}
      </div>
    </div>
  );
}
