import { Link } from "react-router-dom";
import {
  Compass,
  LoaderCircle,
  ArrowRight,
  TriangleAlert,
  Sparkles,
} from "lucide-react";
import { useState } from "react";
export function Logo() {
  return (
    <Link className="brand" to="/" aria-label="ThinkAway home">
      <Compass size={29} />
      <b className="wordmark">
        Think<span>Away</span>
      </b>
    </Link>
  );
}
export function Busy({ children = "Loading…" }) {
  return (
    <div className="row" role="status">
      <LoaderCircle className="spin" />
      {children}
    </div>
  );
}
export function Problem({ error, retry }) {
  return error ? (
    <div role="alert" className="problem row">
      <TriangleAlert />
      {error}
      {retry && <button onClick={retry}>Retry</button>}
    </div>
  ) : null;
}
export const examples = [
  [
    "Goa getaway",
    "Plan a 4 day trip to Goa from Delhi in March, budget 40000, 2 people, beaches and food",
  ],
  ["Manali weather", "Weather in Manali next week"],
  ["Pune stays", "Cheap hotels in Pune for 2 nights"],
];
export function Prompt({
  send,
  initial = "",
  label = "Start Planning",
  hint = "Describe your trip",
  busy = false,
  quick = true,
}) {
  const [text, set] = useState(initial);
  return (
    <form
      className="prompt"
      onSubmit={(e) => {
        e.preventDefault();
        if (!busy && text.trim()) send(text.trim());
      }}
    >
      <div className="compose">
        <label>
          <Sparkles size={17} />
          {hint}
          <textarea
            id="query"
            required
            disabled={busy}
            value={text}
            onChange={(e) => set(e.target.value)}
            onKeyDown={(e) => {
              if ((e.ctrlKey || e.metaKey) && e.key === "Enter")
                e.currentTarget.form.requestSubmit();
            }}
            maxLength="2000"
            placeholder="Plan 4 days in Goa from Delhi for two, with beaches and local food under ₹40,000…"
          />
        </label>
        <div className="between">
          <small>{text.length} / 2000</small>
          <button className="primary" disabled={busy}>
            {label}
            <ArrowRight />
          </button>
        </div>
      </div>
      {quick && (
        <div className="examples row">
          <small>Try a prompt</small>
          {examples.map(([title, q]) => (
            <button
              type="button"
              key={title}
              disabled={busy}
              onClick={() => {
                set(q);
                document.querySelector("#query").focus();
              }}
            >
              {title}
            </button>
          ))}
        </div>
      )}
    </form>
  );
}
