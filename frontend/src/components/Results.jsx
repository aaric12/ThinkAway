import { useState } from "react";
import {
  BarChart,
  Bar,
  XAxis,
  YAxis,
  ResponsiveContainer,
  Tooltip,
} from "recharts";
import {
  Plane,
  Hotel,
  CloudSun,
  Wallet,
  CalendarDays,
  MapPin,
  Download,
  Users,
  Check,
  Info,
} from "lucide-react";
import { marked } from "marked";
import DOMPurify from "dompurify";
import { dates, inr, budgetStatus, filename, splitDays } from "../utils/trips";
import { Problem } from "./Common";
function Section({ icon: Icon, title, children }) {
  return (
    <section className="panel stack">
      <h2 className="row">
        <Icon />
        {title}
      </h2>
      {children}
    </section>
  );
}
function Markdown({ text }) {
  const html = DOMPurify.sanitize(marked.parse(text), {
    ALLOWED_TAGS: [
      "h1",
      "h2",
      "h3",
      "h4",
      "strong",
      "em",
      "p",
      "ul",
      "ol",
      "li",
      "table",
      "thead",
      "tbody",
      "tr",
      "td",
      "th",
      "br",
      "blockquote",
      "code",
    ],
    ALLOWED_ATTR: [],
    ALLOW_DATA_ATTR: false,
    ALLOW_ARIA_ATTR: false,
  });
  return (
    <div className="markdown" dangerouslySetInnerHTML={{ __html: html }} />
  );
}
function Budget({ b }) {
  const data = Object.entries(b.breakdown).filter(([,value])=>value>0).map(([name, value]) => ({
    name: name.replaceAll("_", " "),
    value,
  }));
  return (
    <Section icon={Wallet} title="Budget breakdown">
      <small>Food, local transport and activities are local cost estimates. Buffer is calculated.</small>
      <div className="between">
        <div>
          <small>{b.partial ? "Included costs" : "Estimated total"} · group</small>
          <h2>{inr(b.total_inr)}</h2>
        </div>
        <div>
          <small>Requested group budget</small>
          <h3>{b.budget_inr ? inr(b.budget_inr) : "Not specified"}</h3>
        </div>
      </div>
      {b.per_person_inr != null && <p>Average per traveler · {inr(b.per_person_inr)} for included costs</p>}
      {b.missing_costs?.length > 0 && <p className="warning">Excluded from total · {b.missing_costs.join(", ")}</p>}
      {!b.partial && b.budget_inr > 0 && (
        <progress
          aria-label="Estimated spend against budget"
          max={b.budget_inr}
          value={Math.min(b.total_inr, b.budget_inr)}
        />
      )}
      <strong className={b.partial || b.within_budget === false ? "warning" : "good"}>
        {budgetStatus(b)}
      </strong>
      <div className="chart" aria-label="Estimated expenses by category">
        <ResponsiveContainer width="100%" height={data.length * 32}>
          <BarChart data={data} layout="vertical" margin={{ right: 12 }}>
            <XAxis type="number" hide />
            <YAxis
              type="category"
              dataKey="name"
              width={106}
              tick={{ fill: "#172B4D", fontSize: 12 }}
              axisLine={false}
              tickLine={false}
            />
            <Tooltip formatter={inr} />
            <Bar
              dataKey="value"
              name="Cost"
              fill="#4B91E8"
              radius={4}
              barSize={16}
              isAnimationActive={false}
            />
          </BarChart>
        </ResponsiveContainer>
      </div>
      <dl>
        {data.map((d) => (
          <div className="between" key={d.name}>
            <dt>{d.name}</dt>
            <dd>{inr(d.value)}</dd>
          </div>
        ))}
      </dl>
      {b.suggestions.map((text, i) => (
        <p key={i}>{text}</p>
      ))}
    </Section>
  );
}
export function DownloadPlan({ trip }) {
  const [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  async function save() {
    setBusy(true);
    setError("");
    try {
      const { default: html2pdf } = await import("html2pdf.js");
      const plan = document.querySelector("#print-plan").cloneNode(true);
      plan.removeAttribute("id");
      await document.fonts.ready;
      await html2pdf()
        .set({
          filename: filename(trip.constraints),
          margin: 12,
          html2canvas: { scale: 1.7, backgroundColor: "#ffffff" },
          jsPDF: { unit: "mm", format: "a4" },
          pagebreak: { mode: ["css"], avoid: [".day", "tr", "li"] },
        })
        .from(plan)
        .toPdf()
        .get("pdf")
        .then((pdf) =>
          pdf.setProperties({
            title: "ThinkAway travel plan",
            author: "ThinkAway",
            subject: "Think smart. Get away.",
          }),
        )
        .save();
    } catch {
      setError("Export failed. Retry or use Print to save as PDF.");
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
      <button id="pdf" className="primary" disabled={busy} onClick={save}>
        <Download />
        {busy ? "Preparing PDF…" : "Download PDF"}
      </button>
      <Problem error={error} />
    </>
  );
}
export default function Results({ trip: t }) {
  const { constraints: c, flights: f, hotels: h, weather: w, budget: b } = t;
  const complete = t.status === "completed";
  const flightOnly = t.routing?.selected_agents?.length === 1 && t.routing.selected_agents[0] === "flight";
  const note =
    (t.demo ? "Simulated data. " : "") +
    "Prices are estimates in INR. Confirm availability and conditions before travel. No reservations have been made.";
  return (
    <div className="stack results" id={complete ? "result" : "draft"}>
      <div className="panel night overview stack">
        <div className="between">
          <span className="row">
            <MapPin />
            {t.status === "clarify" ? "Available results" : flightOnly ? "Flight search" : complete ? "Trip overview" : "Draft itinerary"}
          </span>
          {t.demo && <span className="badge">DEMO · Simulated data</span>}
        </div>
        <h1>{c.destination}</h1>
        <div className="row">
          {c.starting_city && <span>Starting city · {c.starting_city}</span>}
          {c.origin && <span>{flightOnly ? "Departing" : "From"} {c.origin}</span>}
          <span className="row">
            <CalendarDays />
            {dates(c)}
          </span>
          <span className="row">
            <Users />
            {c.travelers} traveler{c.travelers !== 1 ? "s" : ""}
          </span>
        </div>
        <div className="row">
          {[c.style && c.style + " style", ...c.interests]
            .filter(Boolean)
            .map((x) => (
              <span key={x} className="chip">
                {x}
              </span>
            ))}
        </div>
        {c.arrival_airport && <p>Arrival airport · {c.arrival_airport}. Onward transfer to {c.destination} not priced. Confirm timing locally.</p>}
        {c.starting_city && <p>Ground transfer to {c.origin} is not included.</p>}
        {[...c.assumptions, c.notes].filter(Boolean).map((a, i) => (
          <p key={i}>{a}</p>
        ))}
      </div>
      {t.errors.map((e, i) => (
        <p key={i} className="warning row">
          <Info />
          {e}
        </p>
      ))}
      {f?.options.length > 0 && (
        <Section icon={Plane} title="Flights">
          {f.searched_route && <strong>Searched route · {f.searched_route}</strong>}
          <small>
            {f.notes} · {t.one_way ? "One way" : "Round trip · outbound schedules shown"} ·{" "}
            {inr(f.total_price_inr)} recommended total
          </small>
          {f.options.map((o, i) => (
            <div className="option between" key={i}>
              <div>
                <strong>
                  {o.airline} · {o.flight_no} {o.route}
                </strong>
                <p>
                  {o.depart_time} – {o.arrive_time}
                </p>
                <small>
                  {o.duration} ·{" "}
                  {o.stops === 0
                    ? "Nonstop"
                    : o.stops === 1
                      ? "1 stop"
                      : o.stops + " stops"}
                </small>
              </div>
              <div>
                {i === f.recommended_index && (
                  <span className="good row">
                    <Check />
                    Recommended
                  </span>
                )}
                <strong>{inr(o.price_per_person_inr)}</strong> / person
              </div>
            </div>
          ))}
        </Section>
      )}
      {h?.options.length > 0 && (
        <Section icon={Hotel} title="Accommodation">
          <small>
            {h.notes} · {h.nights} nights · {inr(h.total_price_inr)} recommended group stay
            total
          </small>
          {h.options.map((o, i) => (
            <div key={i} className="option between">
              <div>
                <strong>{o.name}</strong>
                <p>
                  {o.area} · {Number(o.rating.toFixed(1))}/5
                </p>
              </div>
              <div>
                {i === h.recommended_index && (
                  <span className="good row">
                    <Check />
                    Recommended
                  </span>
                )}
                <strong>{inr(o.price_per_night_inr)}</strong> / night
                {o.stay_price_inr != null && <p>{inr(o.stay_price_inr)} stay · {o.rate_note}</p>}
              </div>
            </div>
          ))}
        </Section>
      )}
      {w?.daily.length > 0 && (
        <Section icon={CloudSun} title="Weather and packing">
          <p>{w.summary}</p>
          {w.summary.includes("Open-Meteo") && (
            <small><a href="https://open-meteo.com/">Open-Meteo</a> · <a href="https://www.geonames.org/">GeoNames</a> · <a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a></small>
          )}
          <div className="forecast">
            {w.daily.map((d) => (
              <div key={d.date}>
                <strong>{d.date}</strong>
                {d.basis && <small>{d.basis}</small>}
                <p>
                  {d.condition}{" "}
                  {d.rain_chance_pct != null && "· " + d.rain_chance_pct + "%"}
                </p>
                {d.temp_min_c}–{d.temp_max_c} °C
              </div>
            ))}
          </div>
          <p>Pack {w.packing_tips.join(", ")}</p>
        </Section>
      )}
      {b && <Budget b={b} />}
      {t.itinerary && (
        <Section icon={CalendarDays} title="Daily itinerary">
          {splitDays(t.itinerary).map((text, i) => (
            <div className="day" id={i === 0 ? "days" : undefined} key={i}>
              <Markdown text={text} />
            </div>
          ))}
        </Section>
      )}
      {complete && (
        <>
          <details className="panel">
            <summary>{flightOnly ? "Flight details" : "Full plan & practical tips"}</summary>
            <Markdown text={t.message} />
          </details>
          <div className="print-holder">
            <article id="print-plan" className="print-plan">
              <b className="wordmark">
                Think<span>Away</span>
              </b>
              <p>Think smart. Get away.</p>
              <p>{note}</p>
              {splitDays(t.message).map((text, i) => (
                <div key={i} className={i ? "day" : ""}>
                  <Markdown text={text} />
                </div>
              ))}
            </article>
          </div>
        </>
      )}
      {t.status === "awaiting_approval" && (
        <a className="btn" href="#review">
          Review this draft
        </a>
      )}
      <small>{note}</small>
    </div>
  );
}
