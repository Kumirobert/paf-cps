import { FormEvent, useMemo, useState } from "react";
import { api, setToken } from "../api";
import trace from "../landing/gulf_trace.json";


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
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [show, setShow] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      const r = await api.post<{ token: string }>("/auth/login", { email: username, password });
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

          <label className="field">
            <span>Username</span>
            <input type="text" autoComplete="username" autoCapitalize="none" spellCheck={false} required autoFocus
              value={username} onChange={(e) => setUsername(e.target.value)} />
          </label>

          <label className="field">
            <span>Password</span>
            <div className="pw">
              <input type={show ? "text" : "password"} autoComplete="current-password" required value={password}
                onChange={(e) => setPassword(e.target.value)} />
              <button type="button" className="pw-toggle" onClick={() => setShow((s) => !s)} aria-pressed={show}>
                {show ? "Hide" : "Show"}
              </button>
            </div>
          </label>

          {error && <div className="signin-err" role="alert">{error}</div>}
          <button className="signin-submit" type="submit" disabled={busy}>{busy ? "Signing in…" : "Sign in"}</button>

          <p className="signin-hint">Access is by invitation. If you need a sign-in, ask the project owner.</p>
          <a className="signin-back" href="#/welcome">Back to the home page</a>
        </form>
      </main>
    </div>
  );
}
