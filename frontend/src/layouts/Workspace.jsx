import { NavLink, Outlet, Link } from "react-router-dom";
import {
  LayoutDashboard,
  Route,
  Settings,
  LogOut,
  Plus,
  Menu,
  X,
  BriefcaseBusiness,
} from "lucide-react";
import { useState } from "react";
import { Logo, Problem } from "../components/Common";
import { useAccount } from "../hooks/useAccount";
import { api } from "../services/api";
const links = [
  ["dashboard", "Overview", LayoutDashboard],
  ["planner", "Planner", Route],
  ["trips", "My Trips", BriefcaseBusiness],
  ["settings", "Account settings", Settings],
];
export default function Workspace() {
  const [open, toggle] = useState(false),
    { user, demo, keyless, reasoning } = useAccount(),
    [error, fail] = useState("");
  async function logout() {
    try {
      await api("logout", "POST", {});
      sessionStorage.removeItem("thinkaway.prompt");
      // Leave the protected route before the session guard can redirect to login.
      window.location.replace("/");
    } catch (e) {
      fail(e.message);
    }
  }
  return (
    <div className="workspace">
      <aside
        className="night"
        onKeyDown={(e) => {
          if (e.key === "Escape") toggle(false);
        }}
      >
        <div className="between">
          <Logo />
          <button
            aria-label="Toggle navigation"
            aria-expanded={open}
            className="toggle"
            onClick={() => toggle(!open)}
          >
            {open ? <X /> : <Menu />}
          </button>
        </div>
        <div className={"rail " + (open ? "open" : "")}>
          <Link
            className="btn primary"
            to="/planner"
            onClick={() => {
              sessionStorage.removeItem("thinkaway.prompt");
              toggle(false);
            }}
          >
            <Plus />
            New Trip
          </Link>
          <nav>
            {links.map(([path, name, Icon]) => (
              <NavLink key={path} to={"/" + path} onClick={() => toggle(false)}>
                <Icon />
                {name}
              </NavLink>
            ))}
          </nav>
          <div className="account">
            <Link to="/settings" onClick={() => toggle(false)} className="row">
              <span className="avatar">{user.name[0].toUpperCase()}</span>
              <div>
                <strong>{user.name}</strong>
                <small>{user.email}</small>
              </div>
            </Link>
            <button onClick={logout}>
              <LogOut />
              Log out
            </button>
            <Problem error={error} />
          </div>
        </div>
      </aside>
      <main className="workspace-body stack">
        <div className="mode">
          <b>{reasoning || (keyless ? "Keyless" : "AI")} planning</b>{" "}
          {demo ? "New searches use simulated travel data." : "New searches request live travel data."}
        </div>
        <Outlet />
      </main>
    </div>
  );
}
