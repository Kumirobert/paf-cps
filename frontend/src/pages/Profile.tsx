import { useState } from "react";
import type { Me } from "../main";
import { api } from "../api";
import { Head, useAction, useLoad } from "../components/ui";

export default function Profile({ me }: { me: Me }) {
  const act = useAction();
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [again, setAgain] = useState("");
  const [done, setDone] = useState(false);
  const mismatch = again.length > 0 && next !== again;
  const { data: sys } = useLoad<{ env: string }>("/system");
  const shared = sys?.env !== "production" && me.role !== "admin" && me.email.endsWith("@paf-cps.demo");

  return (
    <>
      <Head title="Profile" sub={`${me.full_name}, ${me.role}`} />
      <div className="grid g2">
        <div className="card stack" style={{ gap: 10 }}>
          <h2 style={{ margin: 0 }}>Your access</h2>
          <div>Email: <span className="mono">{me.email}</span></div>
          <div>Role: {me.role}</div>
          <div>Operators: {me.operators.map((o) => o.company_name.replace(" (synthetic)", "")).join(", ") || "none"}</div>
          <p className="note" style={{ margin: 0 }}>An administrator changes your role or operators.</p>
        </div>
        {shared ? (
          <div className="card stack" style={{ gap: 10 }}>
            <h2 style={{ margin: 0 }}>Password</h2>
            <p style={{ margin: 0 }}>This demo sign-in is shared with other testers, so only the project owner can change its password.</p>
          </div>
        ) : (
        <form className="card stack" style={{ gap: 10 }} onSubmit={(e) => {
          e.preventDefault();
          act.run(async () => { await api.post("/me/password", { current_password: current, new_password: next }); setDone(true); setCurrent(""); setNext(""); setAgain(""); });
        }}>
          <h2 style={{ margin: 0 }}>Change password</h2>
          <label className="f">Current password<input type="password" autoComplete="current-password" value={current} onChange={(e) => setCurrent(e.target.value)} /></label>
          <label className="f">New password (12+ characters)<input type="password" autoComplete="new-password" value={next} onChange={(e) => { setNext(e.target.value); setDone(false); }} /></label>
          <label className="f">New password again<input type="password" autoComplete="new-password" value={again} onChange={(e) => setAgain(e.target.value)} /></label>
          {mismatch && <div className="note">The new passwords don't match.</div>}
          {act.error && <div className="err">{act.error}</div>}
          {done && <div className="explain">Password changed.</div>}
          <div><button className="primary" type="submit" disabled={act.busy || !current || next.length < 12 || next !== again}>Change password</button></div>
        </form>
        )}
      </div>
    </>
  );
}
