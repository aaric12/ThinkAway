import { useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { ArrowRight, LockKeyhole, Save } from "lucide-react";
import { Logo, Problem } from "../components/Common";
import { api } from "../services/api";
import { useAccount } from "../hooks/useAccount";
export default function AccountPage({ mode }) {
  const create = mode === "register",
    settings = mode === "settings",
    title = settings
      ? "Account settings"
      : create
        ? "Create your account"
        : "Sign in";
  const { user, setUser } = useAccount(),
    loc = useLocation();
  const [error, fail] = useState(""),
    [busy, setBusy] = useState(false),
    [saved, setSaved] = useState(false);
  async function submit(e) {
    e.preventDefault();
    if (busy) return;
    setBusy(true);
    fail("");
    setSaved(false);
    const fields = Object.fromEntries(new FormData(e.currentTarget));
    try {
      const result = await api(
        settings ? "account" : mode,
        settings ? "PATCH" : "POST",
        fields,
      );
      setUser(result.user);
      if (settings) setSaved(true);
    } catch (e) {
      fail(e.message);
    } finally {
      setBusy(false);
    }
  }
  const form = (
    <form className="panel stack" onSubmit={submit}>
      <h1>{title}</h1>
      {!settings && sessionStorage.getItem("thinkaway.prompt") && (
        <p>Your trip request is ready. Continue to start planning.</p>
      )}
      {(create || settings) && (
        <label>
          Name
          <input
            autoComplete="name"
            name="name"
            maxLength={80}
            required
            defaultValue={user?.name}
          />
        </label>
      )}
      <label>
        Email
        <input
          name="email"
          autoComplete="email"
          type="email"
          maxLength={254}
          disabled={settings}
          defaultValue={user?.email}
          required
        />
      </label>
      {!settings && (
        <label>
          Password
          <input
            type="password"
            name="password"
            autoComplete={create ? "new-password" : "current-password"}
            minLength={12}
            maxLength={128}
            required
          />
          <small>Use 12–128 characters.</small>
        </label>
      )}
      <Problem error={error} />
      {saved && (
        <p className="good" role="status">
          Your name has been updated.
        </p>
      )}
      <button disabled={busy} className="primary">
        {busy
          ? "Saving…"
          : settings
            ? "Save changes"
            : create
              ? "Create account"
              : "Sign in"}
        {settings ? <Save /> : <ArrowRight />}
      </button>
      {!settings && (
        <p>
          {create ? "Already have an account?" : "New to ThinkAway?"}{" "}
          <Link
            className="text-link"
            to={create ? "/login" : "/register"}
            state={loc.state}
          >
            {create ? "Sign in" : "Create account"}
          </Link>
        </p>
      )}
    </form>
  );
  return settings ? (
    <div className="settings">{form}</div>
  ) : (
    <main className="auth">
      <div className="stack">
        <Logo />
        {form}
        <p className="muted row">
          <LockKeyhole />
          Trips are private to your account.
        </p>
      </div>
    </main>
  );
}
