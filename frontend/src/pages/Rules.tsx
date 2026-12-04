import { useState } from "react";
import type { Me } from "../main";
import { api, fmtTime } from "../api";
import { Head, Loading, Sev, Tag, useAction, useLoad } from "../components/ui";

const EMPTY = { asset_type: "BESS_INVERTER", envelope_version: "1.1", rule_name: "", rule_expression: "", severity: "high", description: "", engineering_basis: "" };

export default function Rules({ me }: { me: Me }) {
  const { data, error, reload } = useLoad<any[]>("/rules");
  const mit = useLoad<any[]>("/mitigations");
  const act = useAction();
  const [form, setForm] = useState(EMPTY);
  const [rationale, setRationale] = useState("");
  const canApprove = me.permissions.includes("rules_approve");
  const canDraft = me.permissions.includes("rules_draft");
  if (!data) return <Loading error={error} />;
  const set = (k: string) => (e: any) => setForm({ ...form, [k]: e.target.value });

  return (
    <>
      <Head title="Safety rules" sub="Engineering safety envelopes evaluated on every reading. A rule takes effect only after the product owner approves it." />
      <div className="card table-wrap" style={{ marginBottom: 14 }}>
        <table>
          <thead><tr><th>Rule</th><th>Expression</th><th>Severity</th><th>Status</th><th>Engineering basis</th><th>Approved by</th><th></th></tr></thead>
          <tbody>
            {data.map((r) => (
              <tr key={r.envelope_id}>
                <td>{r.description}<div className="note mono">{r.rule_name} · {r.asset_type} v{r.envelope_version}</div></td>
                <td className="mono">{r.rule_expression}</td>
                <td><Sev s={r.severity} /></td>
                <td><Tag kind={r.status === "approved" ? "ok" : r.status === "draft" ? "warn" : "neutral"}>{r.status}</Tag></td>
                <td className="note" style={{ maxWidth: 280 }}>{r.engineering_basis}</td>
                <td className="note">
                  {r.approved_by ? <>{r.approved_by}{r.approver_is_person === false && <div><Tag kind="warn">needs product-owner approval</Tag></div>}<div className="mono">{fmtTime(r.approved_at)}</div></> : "—"}
                </td>
                <td>
                  {canApprove && r.status !== "retired" && (r.status === "draft" || r.approver_is_person === false) && (
                    <button disabled={act.busy || rationale.length < 3} onClick={() => act.run(() => api.post(`/rules/${r.envelope_id}/approve`, { rationale }), reload)}>Approve</button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {canApprove && <input style={{ width: "100%", marginTop: 10 }} placeholder="Approval rationale, e.g. datasheet reference (required)" value={rationale} onChange={(e) => setRationale(e.target.value)} />}
        {act.error && <div className="err" style={{ marginTop: 10 }}>{act.error}</div>}
      </div>

      <div className="grid g2">
        {canDraft && (
          <div className="card stack" style={{ gap: 8 }}>
            <h2 style={{ margin: 0 }}>Draft a rule</h2>
            <p className="note" style={{ margin: 0 }}>
              Expressions may use telemetry fields (temperature_c, power_kw, state_of_charge_pct, voltage_v, d_temperature_c_per_min, rated_power_kw…), comparisons, and/or, and abs/min/max.
            </p>
            <div className="grid g2">
              <input placeholder="rule_name" value={form.rule_name} onChange={set("rule_name")} />
              <input placeholder="version, e.g. 1.1" value={form.envelope_version} onChange={set("envelope_version")} />
            </div>
            <input className="mono" placeholder="temperature_c <= 42" value={form.rule_expression} onChange={set("rule_expression")} />
            <input placeholder="Plain-language description" value={form.description} onChange={set("description")} />
            <textarea placeholder="Engineering basis: datasheet, standard or site procedure reference" value={form.engineering_basis} onChange={set("engineering_basis")} />
            <div className="row">
              <select value={form.severity} onChange={set("severity")} aria-label="Severity">{["low", "medium", "high", "critical"].map((s) => <option key={s}>{s}</option>)}</select>
              <button className="primary" disabled={act.busy} onClick={() => act.run(async () => { await api.post("/rules", form); setForm(EMPTY); }, reload)}>Save draft</button>
            </div>
          </div>
        )}
        <div className="card table-wrap">
          <h2>Response catalog for the digital twin</h2>
          {!mit.data ? <Loading error={mit.error} /> : (
            <table>
              <tbody>
                {mit.data.map((m) => (
                  <tr key={m.mitigation_id}><td><b>{m.name}</b><div className="note">{m.description}</div></td><td className="mono note">{m.code}</td></tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      </div>
    </>
  );
}
