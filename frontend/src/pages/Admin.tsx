import { useState } from "react";
import type { Me } from "../main";
import { api, fmtTime } from "../api";
import { Head, Loading, Tag, useAction, useLoad } from "../components/ui";

const ROLES = ["analyst", "engineer", "approver", "tester", "admin"];

export default function Admin({ me }: { me: Me }) {
  const users = useLoad<any[]>("/users");
  const ops = useLoad<any[]>("/operators");
  const events = useLoad<any[]>("/security-events");
  const act = useAction();
  const [form, setForm] = useState({ email: "", full_name: "", role: "analyst", temporary_password: "", operator_ids: [] as string[] });
  const [op, setOp] = useState({ company_name: "", region_zone: "", compliance_tier: "", enroll_in_federation: false, agreement_ref: "" });
  if (!users.data || !ops.data) return <Loading error={users.error || ops.error} />;
  const reload = () => { users.reload(); ops.reload(); events.reload(); };
  const toggleOp = (id: string) =>
    setForm({ ...form, operator_ids: form.operator_ids.includes(id) ? form.operator_ids.filter((x) => x !== id) : [...form.operator_ids, id] });

  return (
    <>
      <Head title="Administration" sub="Accounts, operator access and sign-in security. Every change here is written to the audit log." />
      {act.error && <div className="err" style={{ marginBottom: 14 }}>{act.error}</div>}
      <div className="card table-wrap" style={{ marginBottom: 22 }}>
        <h2>People</h2>
        <table>
          <thead><tr><th>Name</th><th>Email</th><th>Role</th><th>Operators</th><th>Status</th><th></th></tr></thead>
          <tbody>
            {users.data.map((u) => (
              <tr key={u.user_id}>
                <td>{u.full_name}</td>
                <td className="mono">{u.email}</td>
                <td>
                  {u.user_id === me.user_id || !u.is_active && u.email.endsWith(".local") ? u.role : (
                    <select value={u.role} aria-label={`Role for ${u.full_name}`}
                      onChange={(e) => act.run(() => api.patch(`/users/${u.user_id}`, { role: e.target.value }), reload)}>
                      {ROLES.map((r) => <option key={r}>{r}</option>)}
                    </select>
                  )}
                </td>
                <td className="note">{(u.operators || []).map((o: string) => o.replace(" (synthetic)", "")).join(", ") || "none"}</td>
                <td><Tag kind={u.is_active ? "ok" : "neutral"}>{u.is_active ? "active" : "inactive"}</Tag></td>
                <td>
                  {u.user_id !== me.user_id && !u.email.endsWith(".local") && (
                    <button onClick={() => act.run(() => api.patch(`/users/${u.user_id}`, { is_active: !u.is_active }), reload)}>
                      {u.is_active ? "Deactivate" : "Reactivate"}
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div className="grid g2" style={{ marginBottom: 22 }}>
        <div className="card stack" style={{ gap: 10 }}>
          <h2 style={{ margin: 0 }}>Add a person</h2>
          <div className="grid g2">
            <label className="f">Full name<input value={form.full_name} onChange={(e) => setForm({ ...form, full_name: e.target.value })} /></label>
            <label className="f">Email<input type="email" value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} /></label>
            <label className="f">Role
              <select value={form.role} onChange={(e) => setForm({ ...form, role: e.target.value })}>{ROLES.map((r) => <option key={r}>{r}</option>)}</select>
            </label>
            <label className="f">Temporary password (12+ characters)
              <input type="password" autoComplete="new-password" value={form.temporary_password} onChange={(e) => setForm({ ...form, temporary_password: e.target.value })} />
            </label>
          </div>
          <fieldset style={{ border: 0, padding: 0, margin: 0 }}>
            <legend className="note" style={{ marginBottom: 6 }}>Operators this person can see</legend>
            <div className="row">
              {ops.data.map((o) => (
                <label key={o.operator_id} className="row" style={{ gap: 6, marginRight: 14 }}>
                  <input type="checkbox" checked={form.operator_ids.includes(o.operator_id)} onChange={() => toggleOp(o.operator_id)} />
                  {o.company_name.replace(" (synthetic)", "")}
                </label>
              ))}
            </div>
          </fieldset>
          <div>
            <button className="primary" disabled={act.busy || !form.email || form.full_name.length < 2 || form.temporary_password.length < 12}
              onClick={() => act.run(async () => {
                await api.post("/users", form);
                setForm({ email: "", full_name: "", role: "analyst", temporary_password: "", operator_ids: [] });
              }, reload)}>Add person</button>
          </div>
          <p className="note" style={{ margin: 0 }}>Share the temporary password privately. The person changes it on their Profile page.</p>
        </div>

        <div className="card stack" style={{ gap: 10 }}>
          <h2 style={{ margin: 0 }}>Register an operator</h2>
          <div className="grid g2">
            <label className="f">Company name<input value={op.company_name} onChange={(e) => setOp({ ...op, company_name: e.target.value })} /></label>
            <label className="f">Region or zone<input value={op.region_zone} onChange={(e) => setOp({ ...op, region_zone: e.target.value })} /></label>
            <label className="f">Compliance tier<input value={op.compliance_tier} onChange={(e) => setOp({ ...op, compliance_tier: e.target.value })} /></label>
            <label className="f">Data-use agreement reference<input value={op.agreement_ref} onChange={(e) => setOp({ ...op, agreement_ref: e.target.value })} /></label>
          </div>
          <label className="row"><input type="checkbox" checked={op.enroll_in_federation} onChange={(e) => setOp({ ...op, enroll_in_federation: e.target.checked })} /> Enroll in federated learning (needs the agreement reference)</label>
          <div>
            <button className="primary" disabled={act.busy || op.company_name.length < 2}
              onClick={() => act.run(async () => {
                await api.post("/operators", { ...op, agreement_ref: op.agreement_ref || null });
                setOp({ company_name: "", region_zone: "", compliance_tier: "", enroll_in_federation: false, agreement_ref: "" });
              }, reload)}>Register operator</button>
          </div>
        </div>
      </div>

      <div className="card table-wrap">
        <h2>Sign-in and access events</h2>
        <p className="note" style={{ marginTop: -4 }}>Failed sign-ins, lockouts after 5 failures in 15 minutes, and attempts to open another operator's records.</p>
        {!events.data ? <Loading error={events.error} /> : (
          <table>
            <thead><tr><th>When</th><th>Event</th><th>Account</th><th>Detail</th></tr></thead>
            <tbody>
              {events.data.slice(0, 30).map((e) => (
                <tr key={e.event_id}>
                  <td className="mono">{fmtTime(e.created_at)}</td>
                  <td>{e.event_type.replace(/_/g, " ")}</td>
                  <td className="mono">{e.email || e.detail?.email || "—"}</td>
                  <td className="note mono">{e.detail?.table ? `${e.detail.table} ${String(e.detail.id).slice(0, 8)}` : ""}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        {events.data && !events.data.length && <div className="empty">No events yet.</div>}
      </div>
    </>
  );
}
