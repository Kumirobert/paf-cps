import { FormEvent, useEffect, useMemo, useState } from "react";
import { api, setToken } from "../api";
import trace from "../landing/gulf_trace.json";

const ACCOUNTS = [
  { email: "robert@paf-cps.demo", name: "Robert", role: "Product owner", scope: "administrator for all operators" },
  { email: "analyst.gulf@paf-cps.demo", name: "Gulf analyst", role: "Security analyst", scope: "Gulf Coast Storage" },
  { email: "approver.gulf@paf-cps.demo", name: "Gulf supervisor", role: "Shift supervisor", scope: "Gulf Coast Storage" },
  { email: "analyst.prairie@paf-cps.demo", name: "Prairie analyst", role: "Security analyst", scope: "Prairie Grid Storage" },
  { email: "engineer@paf-cps.demo", name: "Engineer", role: "OT engineer", scope: "writes the safety rules for all operators" },
];

/** A single gold line: rack temperature from the Gulf Coast replay, with the 45 °C limit. */
function Signature() {
  const W = 600, H = 170, lo = 22, hi = 98;
  const pts = useMemo(() => (trace as { temp: number }[]).map((p, i, a) => {
    const x = (i / (a.length - 1)) * W;
    const y = H - ((p.temp - lo) / (hi - lo)) * H;
    return `${i ? "L" : "M"}${x.toFixed(1)},${y.toFixed(1)}`;
  }).join(" "), []);
  const limitY = H - ((45 - lo) / (hi - lo)) * H;
  return (
    <svg className="sig" viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" aria-hidden="true">
      <line x1="0" x2={W} y1={limitY} y2={limitY} className="sig-limit" />
      <path d={pts} className="sig-line" />
    </svg>
  );
}

export default function Login({ onDone }: { onDone: () => void }) {
  const [demo, setDemo] = useState(true);
  useEffect(() => {
    api.get<{ env: string }>("/system").then((s) => setDemo(s.env !== "production")).catch(() => setDemo(false));
  }, []);
  const [email, setEmail] = useState(ACCOUNTS[0].email);
  const [password, setPassword] = useState("");
  const [show, setShow] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      const r = await api.post<{ token: string }>("/auth/login", { email, password });
      setToken(r.token);
      onDone();
    } catch (err: any) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="signin">
      <aside className="signin-side">
        <a className="signin-brand" href="#/welcome">
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 15 L8 15 L10.5 7 L13.5 18 L16 11 L21 11" /></svg>
          PAF-CPS
        </a>
        <div className="signin-pitch">
          <p className="signin-quote">Every alert, checked against the physics before it reaches you.</p>
          <Signature />
          <p className="signin-caption">Rack temperature during the Gulf Coast incident replay. The dashed line is the 45 °C limit.</p>
        </div>
      </aside>

      <main className="signin-main">
        <form className="signin-form" onSubmit={submit} aria-labelledby="signin-h">
          <h1 id="signin-h">Sign in</h1>
          <p className="signin-sub">to the operator workspace</p>

          {demo ? (
            <fieldset className="acct">
              <legend>Demo account</legend>
              {ACCOUNTS.map((a) => (
                <label key={a.email} className={`acct-opt${email === a.email ? " on" : ""}`}>
                  <input type="radio" name="account" value={a.email} checked={email === a.email} onChange={() => setEmail(a.email)} />
                  <span className="acct-name">{a.name}</span>
                  <span className="acct-role">{a.role}, {a.scope}</span>
                </label>
              ))}
            </fieldset>
          ) : (
            <label className="field">
              <span>Email</span>
              <input type="email" autoComplete="username" required value={email} onChange={(e) => setEmail(e.target.value)} />
            </label>
          )}

          <label className="field">
            <span>Password</span>
            <div className="pw">
              <input type={show ? "text" : "password"} autoComplete="current-password" required value={password}
                onChange={(e) => setPassword(e.target.value)} autoFocus />
              <button type="button" className="pw-toggle" onClick={() => setShow((s) => !s)} aria-pressed={show}>
                {show ? "Hide" : "Show"}
              </button>
            </div>
          </label>

          {error && <div className="signin-err" role="alert">{error}</div>}
          <button className="signin-submit" type="submit" disabled={busy}>{busy ? "Signing in…" : "Sign in"}</button>

          {demo && (
            <p className="signin-hint">
              Every demo account uses the password <span className="mono">paf-cps-demo</span>. The data is synthetic.
            </p>
          )}
          <a className="signin-back" href="#/welcome">Back to the home page</a>
        </form>
      </main>
    </div>
  );
}
