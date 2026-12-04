import { FormEvent, useEffect, useState } from "react";
import { api, setToken } from "../api";

const ACCOUNTS = [
  ["robert@paf-cps.demo", "Product owner (admin, all operators)"],
  ["analyst.gulf@paf-cps.demo", "Analyst, Gulf Coast"],
  ["approver.gulf@paf-cps.demo", "Shift supervisor, Gulf Coast"],
  ["analyst.prairie@paf-cps.demo", "Analyst, Prairie Grid"],
  ["engineer@paf-cps.demo", "OT engineer, all operators"],
];

export default function Login({ onDone }: { onDone: () => void }) {
  const [demo, setDemo] = useState(true);
  useEffect(() => {
    api.get<{ env: string }>("/system").then((s) => setDemo(s.env !== "production")).catch(() => setDemo(false));
  }, []);
  const [email, setEmail] = useState("robert@paf-cps.demo");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    try {
      const r = await api.post<{ token: string }>("/auth/login", { email, password });
      setToken(r.token);
      onDone();
    } catch (err: any) {
      setError(err.message);
    }
  };

  return (
    <div className="login">
      <div className="card stack">
        <div>
          <h1>PAF-CPS</h1>
          <p className="muted" style={{ margin: "4px 0 0" }}>Physics-Aware Federated Cyber-Physical Security</p>
        </div>
        <form className="stack" onSubmit={submit}>
          <label className="f">
            Email
            {demo ? (
              <select value={email} onChange={(e) => setEmail(e.target.value)}>
                {ACCOUNTS.map(([a, d]) => (
                  <option key={a} value={a}>{a} · {d}</option>
                ))}
              </select>
            ) : (
              <input type="email" autoComplete="username" value={email} onChange={(e) => setEmail(e.target.value)} />
            )}
          </label>
          <label className="f">
            Password
            <input type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoFocus />
          </label>
          {error && <div className="err">{error}</div>}
          <button className="primary" type="submit">Sign in</button>
        </form>
        {demo && (
          <div className="hint">
            Demo accounts share the development password <span className="mono">paf-cps-demo</span>. Change it before the
            demo leaves your machine.
          </div>
        )}
      </div>
    </div>
  );
}
