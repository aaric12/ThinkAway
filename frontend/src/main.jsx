import { Navigate, useLocation } from "react-router-dom";
import AccountPage from "./pages/Account";
import { lazy, Suspense } from "react";
const Planner = lazy(() => import("./pages/Planner"));

import { createRoot } from "react-dom/client";
import { BrowserRouter, Routes, Route } from "react-router-dom";
import { useState, useEffect } from "react";
import "@fontsource-variable/inter/index.css";
import "./styles/base.css";
import "./styles/public.css";
import "./styles/planner.css";
import "./styles/workspace.css";
import Workspace from "./layouts/Workspace";
import Trips from "./pages/Trips";
import Home from "./pages/Home";
import { Account } from "./hooks/useAccount";
import { api } from "./services/api";
import { Busy, Problem } from "./components/Common";
function Private({ user }) {
  const l = useLocation();
  return user ? (
    <Workspace />
  ) : (
    <Navigate to="/login" state={{ next: l.pathname + l.search }} replace />
  );
}
function Trip() {
  const l = useLocation();
  return (
    <Suspense fallback={<Busy />}>
      <Planner key={l.pathname + l.search} />
    </Suspense>
  );
}
function App() {
  const next = useLocation().state?.next;
  const redirect = /^\/(dashboard|settings|planner|trips)(?:[/?]|$)/.test(next)
    ? next
    : "/dashboard";
  const [mode, setMode] = useState({});
  const [user, setUser] = useState(),
    [error, setError] = useState("");
  useEffect(() => {
    const reset = () => {
      sessionStorage.removeItem("thinkaway.prompt");
      setUser(null);
    };
    window.addEventListener("signedout", reset);
    api("session")
      .then((d) => {
        setMode({ demo: d.demo, keyless: d.keyless, reasoning: d.reasoning });
        setUser(d.user);
      })
      .catch((e) => setError(e.message));
    return () => window.removeEventListener("signedout", reset);
  }, []);
  if (error) return <Problem error={error} retry={() => location.reload()} />;
  if (user === undefined) return <Busy />;
  return (
    <Account.Provider value={{ user, setUser, ...mode }}>
      <Routes>
        <Route path="/" element={<Home />} />
        {["login", "register"].map((mode) => (
          <Route
            key={mode}
            path={"/" + mode}
            element={
              user ? (
                <Navigate to={redirect} replace />
              ) : (
                <AccountPage key={mode} mode={mode} />
              )
            }
          />
        ))}
        <Route element={<Private user={user} />}>
          <Route
            path="/dashboard"
            element={<Trips key="dashboard" dashboard />}
          />
          <Route path="/trips" element={<Trips key="trips" />} />
          <Route path="/settings" element={<AccountPage mode="settings" />} />
          <Route path="/planner" element={<Trip />} />
          <Route path="/trips/:id" element={<Trip />} />
        </Route>
      </Routes>
    </Account.Provider>
  );
}
createRoot(document.getElementById("root")).render(
  <BrowserRouter>
    <App />
  </BrowserRouter>,
);
