import { useState } from "react";
import type { Me } from "../main";
import { api, fmtNum, fmtTime } from "../api";
import { SimSpark, TimePanels } from "../components/charts";
import { CLASS_LABEL, Head, Loading, Result, Sev, Tag, useAction, useLoad } from "../components/ui";

export default function AlertDetail({ id, me }: { id: string; me: Me }) {
  const { data: a, error, reload } = useLoad<any>(`/anomalies/${id}`);
  const [rationale, setRationale] = useState("");
  const act = useAction();
  if (!a) return <Loading error={error} />;
  const cy = a.cyber_indicators || {};
  const canReview = me.permissions.includes("review");

  return (
    <>
      <Head
        title={<span className="row"><Sev s={a.severity} /> {a.anomaly_type}</span>}
        sub={`${a.asset_name} · ${a.company_name} · ${fmtTime(a.window_start)} to ${fmtTime(a.window_end)}`}
      >
        <a href="#/alerts">← All alerts</a>
        {a.case_id && <a className="btn" href={`#/cases/${a.case_id}`}>Open case</a>}
      </Head>

      <div className="grid g-side">
        <div className="stack">
          <div className="card">
            <div className="spread" style={{ marginBottom: 10 }}>
              <h2 style={{ margin: 0 }}>Why this was flagged</h2>
              <div className="row">
                <Tag kind="accent">{CLASS_LABEL[a.anomaly_class]}</Tag>
                <Tag>confidence {fmtNum(a.confidence_score)}</Tag>
                <Tag>uncertainty {fmtNum(a.uncertainty)}</Tag>
              </div>
            </div>
            <div className="explain">{a.xai_explanation_text}</div>
          </div>

          <div className="card">
            <h2>Telemetry around the alert</h2>
            <TimePanels
              rows={a.telemetry}
              window={[a.window_start, a.window_end]}
              panels={[
                { key: "temperature_c", label: "Temperature", color: "#000000", unit: "°C" },
                { key: "power_kw", label: "Power (+ discharge / − charge)", color: "#555555", unit: "kW" },
                { key: "state_of_charge_pct", label: "State of charge", color: "#7a5b12", unit: "%" },
                { key: "unauthorized_api_attempts", label: "Unauthorized API attempts", color: "#d4a93a", unit: "/min" },
                { key: "command_count", label: "Control commands", color: "#111111", unit: "/min" },
              ]}
            />
            <p className="note">Shaded band: the alert window. Gaps in a line are missing readings.</p>
          </div>

          {a.rule_trace?.length > 0 && (
            <div className="card table-wrap">
              <h2>Safety-envelope rule trace</h2>
              <table>
                <thead><tr><th>Rule</th><th>Expression and worst reading</th><th>Severity</th><th>First violation</th><th style={{ textAlign: "right" }}>Readings</th></tr></thead>
                <tbody>
                  {a.rule_trace.map((r: any) => (
                    <tr key={r.rule_name}>
                      <td>{r.description}<div className="note mono">{r.rule_name} · v{r.envelope_version}</div></td>
                      <td className="mono">{r.expression}
                        <div style={{ color: "var(--gold-deep)", fontWeight: 600, marginTop: 3 }}>{Object.entries(r.worst_observed).filter(([k]) => k !== "rated_power_kw").map(([k, v]) => `${k} = ${fmtNum(v)}`).join(", ")}</div></td>
                      <td><Sev s={r.severity} /></td>
                      <td className="mono">{fmtTime(r.first_violation)}</td>
                      <td className="num" style={{ textAlign: "right" }}>{r.violating_readings}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>

        <div className="stack">
          <div className="card">
            <h2>Human review</h2>
            <p className="note" style={{ marginTop: -4 }}>
              Status <b>{a.human_review_status.toLowerCase()}</b>. Confirmed and dismissed alerts become local training labels for this operator; they never leave its tenant.
            </p>
            {canReview && a.human_review_status === "PENDING" && (
              <div className="stack" style={{ gap: 8 }}>
                <textarea placeholder="Rationale (required)" value={rationale} onChange={(e) => setRationale(e.target.value)} />
                <div className="row">
                  <button className="primary" disabled={act.busy || rationale.length < 3}
                    onClick={() => act.run(() => api.post(`/anomalies/${id}/review`, { decision: "CONFIRMED", rationale }), reload)}>Confirm</button>
                  <button disabled={act.busy || rationale.length < 3}
                    onClick={() => act.run(() => api.post(`/anomalies/${id}/review`, { decision: "DISMISSED", rationale }), reload)}>Dismiss as benign</button>
                </div>
                {act.error && <div className="err">{act.error}</div>}
              </div>
            )}
          </div>

          <div className="card">
            <h2>Cyber indicators</h2>
            <table>
              <tbody>
                {cy.missing_fields ? (
                  <tr><td>Missing fields</td><td className="mono">{cy.missing_fields.join(", ")}</td></tr>
                ) : (
                  <>
                    <tr><td>Unauthorized API attempts, peak per 15 min</td><td className="num">{cy.max_unauthorized_attempts_15m}</td></tr>
                    <tr><td>Control commands, peak per 15 min</td><td className="num">{cy.max_commands_15m}</td></tr>
                    <tr><td>Packets vs asset median</td><td className="num">{fmtNum(cy.max_packet_ratio)}×</td></tr>
                    <tr><td>Peak latency</td><td className="num">{cy.max_latency_ms} ms</td></tr>
                    <tr><td>First cyber indicator</td><td className="mono">{fmtTime(cy.first_cyber_indicator)}</td></tr>
                  </>
                )}
              </tbody>
            </table>
            <p className="note">Model {a.model_version || "—"} score {fmtNum(a.model_score)}; rules envelope v{a.envelope_version || "—"}.</p>
          </div>

          {a.simulations?.length > 0 && (
            <div className="card stack" style={{ gap: 10 }}>
              <div>
                <h2 style={{ marginBottom: 2 }}>Digital-twin screening</h2>
                <p className="note" style={{ margin: 0 }}>
                  {a.simulations[0].simulator_version}, 30-minute horizon. Only STABLE options can be recommended to an approver.
                  {Number(a.simulations[0].initial_state?.unexplained_heat_c_per_min) > 0.2 &&
                    ` The twin attributes ${fmtNum(a.simulations[0].initial_state.unexplained_heat_c_per_min)} °C/min of heating to a source it does not model, such as a cooling fault, and carries it forward in every option.`}
                </p>
              </div>
              {a.simulations.map((s: any) => (
                <div key={s.simulation_id} className={`sim ${s.is_safe_to_recommend ? "safe" : ""}`}>
                  <div className="spread"><b>{s.mitigation_action}</b><Result r={s.simulation_result} /></div>
                  <div className="note">{s.description}</div>
                  <SimSpark traj={s.trajectory} />
                  <div className="note mono">
                    peak {fmtNum(s.assumptions_json?.summary?.peak_temperature_c, 1)} °C · end {fmtNum(s.assumptions_json?.summary?.end_temperature_c, 1)} °C · SOC {fmtNum(s.assumptions_json?.summary?.end_soc_pct, 1)}%
                  </div>
                  {s.violated_constraints?.length > 0 && <div className="note">Violates: {s.violated_constraints.join(", ").replace(/_/g, " ")}</div>}
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </>
  );
}
