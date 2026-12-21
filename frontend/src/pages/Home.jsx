import { Link, useNavigate } from "react-router-dom";
import {
  Plane,
  Hotel,
  CloudSun,
  Wallet,
  CalendarDays,
  ListChecks,
  MessageSquareText,
  Workflow,
  FileDown,
  ArrowRight,
} from "lucide-react";
import { Logo, Prompt } from "../components/Common";
import { useAccount } from "../hooks/useAccount";
const features = [
  [
    Plane,
    "Flight recommendations",
    "Compare fares, stops and departure times.",
  ],
  [
    Hotel,
    "Personalized stays",
    "Find hotels that match your budget and style.",
  ],
  [CloudSun, "Weather insights", "Check conditions and what to pack."],
  [Wallet, "Budget planning", "See estimated costs and ways to save."],
  [
    CalendarDays,
    "Daily itineraries",
    "Organize activities around your interests.",
  ],
  [
    ListChecks,
    "Review & revise",
    "Request changes before approving your plan.",
  ],
];
export function useStart() {
  const { user } = useAccount(),
    go = useNavigate();
  return (text) => {
    sessionStorage.setItem("thinkaway.prompt", text);
    go(user ? "/planner" : "/login", { state: { next: "/planner" } });
  };
}
export default function Home() {
  const { user, demo } = useAccount(),
    start = useStart();
  return (
    <>
      <header className="night">
        <nav className="wrap between">
          <Logo />
          <div className="row">
            <a href="#how">How it works</a>
            <Link to="/trips">My Trips</Link>
            <Link to={user ? "/dashboard" : "/login"}>
              {user ? "Dashboard" : "Sign in"}
            </Link>
            <a className="btn primary" href="#query">
              Start Planning <ArrowRight />
            </a>
          </div>
        </nav>
      </header>
      <main className="wrap home stack">
        <section className="night hero">
          <div>
            <h1>
              Think smart. <span>Get away.</span>
            </h1>
            <p>One intelligent platform to plan your entire journey.</p>
          </div>
          <Prompt
            send={start}
            initial={sessionStorage.getItem("thinkaway.prompt") || ""}
          />
        </section>
        <section>
          <div className="between">
            <h2>Inside your travel plan</h2>
            {demo && <small>DEMO · Simulated prices</small>}
          </div>
          <div className="features">
            {features.map(([Icon, title, text]) => (
              <div className="feature" key={title}>
                <div className="glyph">
                  <Icon />
                </div>
                <div>
                  <h3>{title}</h3>
                  <p>{text}</p>
                </div>
              </div>
            ))}
          </div>
        </section>
        <section id="how">
          <h2>How it works</h2>
          <div className="features">
            {[
              [MessageSquareText, "Think", "Describe your travel preferences."],
              [Workflow, "Plan", "Specialized AI agents organize the journey."],
              [
                FileDown,
                "Enjoy",
                "Review, personalize, and download your trip.",
              ],
            ].map(([Icon, title, text], i) => (
              <div key={title} className="feature">
                <Icon />
                <div>
                  <h3>
                    0{i + 1} &nbsp; {title}
                  </h3>
                  <p>{text}</p>
                </div>
              </div>
            ))}
          </div>
        </section>
        <footer className="between">
          <Logo />
          <Link className="row" to={user ? "/dashboard" : "/register"}>
            {user ? "Open dashboard" : "Create account"} <ArrowRight />
          </Link>
        </footer>
      </main>
    </>
  );
}
