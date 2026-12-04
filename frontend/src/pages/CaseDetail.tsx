import { useState } from "react";
import type { Me } from "../main";
import { api, fmtNum, fmtTime } from "../api";
import { Head, Loading, Result, STATUS_LABEL, Sev, Tag, useAction, useLoad } from "../components/ui";

const FLOW = ["open", "investigating", "awaiting_decision", "decided", "action_recorded", "closed"];

function describe(e: any): string {
  const d = e.detail || {};
  switch (e.event_type) {
    case "case.opened": return "Case opened by detection";
    case "case.assigned": return `Assigned to ${d.assignee}`;
    case "task.added": return `Task added: ${d.title}`;
    case "task.completed": return `Task done: ${d.title}`;
    case "case.submitted_for_decision": return `Submitted for decision${d.note ? `: ${d.note}` : ""}`;
    case "decision.approve": return `Approved option: ${d.option}. ${d.rationale}`;
    case "decision.reject": return `Rejected option: ${d.option}. ${d.rationale}`;
    case "action.recorded": return `Action recorded: ${d.description} (by ${d.performed_by}, ${fmtTime(d.performed_at)})`;
    case "verification.passed": return `Verification passed (${d.method}${d.readings ? `, ${d.readings} follow-up readings` : ""})`;
    case "verification.failed": return `Verification failed: ${d.result || (d.final_15_min_violations || []).join(", ") || "see detail"}`;
    case "case.closed": return `Closed: ${d.summary}`;
    case "case.reopened": return `Reopened: ${d.reason}`;
    default: return e.event_type.replace(/[._]/g, " ");
  }
}

export default function CaseDetail({ id, me }: { id: string; me: Me }) {
  const { data: c, error, reload } = useLoad<any>(`/cases/${id}`);
  const act = useAction();
  const [task, setTask] = useState("");
  const [rationale, setRationale] = useState("");
  const [actionText, setActionText] = useState("");
  const [performedBy, setPerformedBy] = useState("");
  const [performedAt, setPerformedAt] = useState("");
  const [summary, setSummary] = useState("");
  const [reason, setReason] = useState("");
  if (!c) return <Loading error={error} />;

  const can = (p: string) => me.permissions.includes(p);
  const idx = FLOW.indexOf(c.status);
  const go = (fn: () => Promise<unknown>) => act.run(fn, reload);
  const approved = c.events.filter((e: any) => e.event_type === "decision.approve").at(-1);
  const lastCheck = c.verifications.at(-1);
  const anomaly = c.anomalies[0];

  return (
    <>
      <Head title={<span className="row"><Sev s={c.priority} /> {c.title}</span>}
        sub={`${c.company_name} · opened ${fmtTime(c.created_at)}${c.reopen_count ? ` · reopened ${c.reopen_count}×` : ""}`}>
        <a href="#/cases">← All cases</a>
        {anomaly && <a className="btn" href={`#/alerts/${anomaly.anomaly_id}`}>View alert</a>}
      </Head>

      <div className="card" style={{ marginBottom: 14 }}>
        <div className="steps">
          {FLOW.map((s, i) => (
            <div key={s} className={`step ${i < idx || c.status === "closed" ? "done" : ""} ${i === idx && c.status !== "closed" ? "now" : ""}`}>{STATUS_LABEL[s]}</div>
          ))}
        </div>
      </div>
      {act.error && <div className="err" style={{ marginBottom: 14 }}>{act.error}</div>}

      <div className="grid g-side">
        <div className="stack">
          <div className="card stack" style={{ gap: 10 }}>
            <div className="spread">
              <h2 style={{ margin: 0 }}>Response options screened in the digital twin</h2>
              {c.status === "investigating" && can("case_work") && (
                <button className="primary" disabled={act.busy} onClick={() => go(() => api.post(`/cases/${id}/submit`, { note: "Simulations reviewed" }))}>Submit for decision</button>
              )}
            </div>
            {!c.simulations.length && <div className="note">No simulations for this case.</div>}
            {c.simulations.length > 0 && !c.simulations.some((s: any) => s.is_safe_to_recommend) && (
              <div className="err">No catalogued option is STABLE in the twin. Escalate under the site emergency procedure; PAF-CPS cannot recommend a response here.</div>
            )}
            {c.simulations.map((s: any) => (
              <div key={s.simulation_id} className={`sim ${s.is_safe_to_recommend ? "safe" : ""}`}>
                <div className="spread"><b>{s.mitigation_action}</b><Result r={s.simulation_result} /></div>
                <div className="note">{s.description}</div>
                {s.summary && <div className="note mono">peak {fmtNum(s.summary.peak_temperature_c, 1)} °C · end {fmtNum(s.summary.end_temperature_c, 1)} °C · SOC {fmtNum(s.summary.end_soc_pct, 1)}%</div>}
                {c.status === "awaiting_decision" && can("decide") && (
                  <div className="row">
                    <button className="primary" disabled={!s.is_safe_to_recommend || act.busy || rationale.length < 3}
                      title={s.is_safe_to_recommend ? "" : "Only STABLE options can be approved"}
                      onClick={() => go(() => api.post(`/cases/${id}/decision`, { simulation_id: s.simulation_id, decision: "approve", rationale }))}>Approve as recommendation</button>
                    <button disabled={act.busy || rationale.length < 3}
                      onClick={() => go(() => api.post(`/cases/${id}/decision`, { simulation_id: s.simulation_id, decision: "reject", rationale }))}>Reject</button>
                  </div>
                )}
              </div>
            ))}
            {c.status === "awaiting_decision" && can("decide") && (
              <textarea placeholder="Decision rationale (required)" value={rationale} onChange={(e) => setRationale(e.target.value)} />
            )}
            {c.status === "awaiting_decision" && !can("decide") && <p className="note">Waiting for an approver.</p>}
          </div>

          {(c.status === "decided" || c.status === "action_recorded") && can("case_work") && (
            <div className="card stack" style={{ gap: 8 }}>
              <h2 style={{ margin: 0 }}>Record the action taken on site</h2>
              <p className="note" style={{ margin: 0 }}>
                PAF-CPS does not perform actions. Record what site staff did under their procedures{approved ? `; approved option: ${approved.detail.option}` : ""}.
              </p>
              <input placeholder="What was done" value={actionText} onChange={(e) => setActionText(e.target.value)} />
              <div className="grid g2">
                <input placeholder="Performed by (name, role)" value={performedBy} onChange={(e) => setPerformedBy(e.target.value)} />
                <label className="f">Performed at (UTC)
                  <input type="datetime-local" value={performedAt} onChange={(e) => setPerformedAt(e.target.value)} />
                </label>
              </div>
              <div className="row">
                <button className="primary" disabled={act.busy || actionText.length < 3 || performedBy.length < 2 || !performedAt}
                  onClick={() => go(() => api.post(`/cases/${id}/actions`, {
                    description: actionText, performed_by: performedBy, performed_at: performedAt + ":00Z",
                    simulation_id: approved?.detail?.simulation_id ?? null,
                  }))}>Record action</button>
                {c.status === "action_recorded" && (
                  <button disabled={act.busy} onClick={() => go(() => api.post(`/cases/${id}/verify`, {}))}>Verify with follow-up telemetry</button>
                )}
              </div>
              {lastCheck && (
                <div className={lastCheck.passed ? "explain" : "err"}>
                  Last verification {lastCheck.passed ? "passed" : "did not pass"} ({fmtTime(lastCheck.checked_at)}):{" "}
                  {lastCheck.detail.result || (lastCheck.passed
                    ? `${lastCheck.detail.readings} follow-up readings, final 15 minutes inside the envelope (temperature ${fmtNum(lastCheck.detail.final_temperature_c, 1)} °C, SOC ${fmtNum(lastCheck.detail.final_soc_pct, 1)}%).`
                    : `final 15 minutes still violate ${(lastCheck.detail.final_15_min_violations || []).join(", ") || "the envelope"}.`)}
                </div>
              )}
            </div>
          )}

          {c.status === "action_recorded" && can("close") && (
            <div className="card stack" style={{ gap: 8 }}>
              <h2 style={{ margin: 0 }}>Close</h2>
              <input placeholder="Closure summary" value={summary} onChange={(e) => setSummary(e.target.value)} />
              <div><button className="primary" disabled={act.busy || summary.length < 3 || !lastCheck?.passed}
                title={lastCheck?.passed ? "" : "Needs a passed verification"}
                onClick={() => go(() => api.post(`/cases/${id}/close`, { summary }))}>Close case</button></div>
            </div>
          )}
          {c.status === "closed" && can("case_work") && (
            <div className="card stack" style={{ gap: 8 }}>
              <h2 style={{ margin: 0 }}>Reopen</h2>
              <input placeholder="Reason" value={reason} onChange={(e) => setReason(e.target.value)} />
              <div><button disabled={act.busy || reason.length < 3} onClick={() => go(() => api.post(`/cases/${id}/reopen`, { reason }))}>Reopen case</button></div>
            </div>
          )}

          <div className="card">
            <h2>History</h2>
            <ul className="timeline">
              {c.events.map((e: any) => (
                <li key={e.event_id}><div className="t">{fmtTime(e.created_at)}{e.actor ? ` · ${e.actor}` : ""}</div>{describe(e)}</li>
              ))}
            </ul>
          </div>
        </div>

        <div className="stack">
          <div className="card stack" style={{ gap: 8 }}>
            <h2 style={{ margin: 0 }}>Responsibility</h2>
            <div>Owner: <b>{c.assignee || "unassigned"}</b></div>
            {can("case_work") && c.status !== "closed" && (
              <select value="" onChange={(e) => e.target.value && go(() => api.post(`/cases/${id}/assign`, { user_id: e.target.value }))} aria-label="Assign">
                <option value="">Assign to…</option>
                {c.members.map((m: any) => <option key={m.user_id} value={m.user_id}>{m.full_name} ({m.role})</option>)}
              </select>
            )}
            <h3 style={{ marginTop: 8 }}>Tasks</h3>
            {c.tasks.map((t: any) => (
              <div key={t.task_id} className="spread">
                <span style={{ textDecoration: t.status === "done" ? "line-through" : "none", color: t.status === "done" ? "var(--faint)" : undefined }}>{t.title}</span>
                {t.status === "open" && can("case_work") && <button onClick={() => go(() => api.post(`/tasks/${t.task_id}/complete`))}>Done</button>}
              </div>
            ))}
            {!c.tasks.length && <div className="note">No tasks yet.</div>}
            {can("case_work") && c.status !== "closed" && (
              <div className="row">
                <input style={{ flex: 1 }} placeholder="New task" value={task} onChange={(e) => setTask(e.target.value)} />
                <button disabled={task.length < 3} onClick={() => go(async () => { await api.post(`/cases/${id}/tasks`, { title: task }); setTask(""); })}>Add</button>
              </div>
            )}
          </div>

          <div className="card">
            <h2>Linked alerts</h2>
            {c.anomalies.map((a: any) => (
              <div key={a.anomaly_id} className="spread" style={{ padding: "4px 0" }}>
                <a href={`#/alerts/${a.anomaly_id}`}>{a.asset_name}: {a.anomaly_type}</a>
                <Tag>{a.human_review_status.toLowerCase()}</Tag>
              </div>
            ))}
          </div>

          <div className="card stack" style={{ gap: 8 }}>
            <h2 style={{ margin: 0 }}>Evidence package</h2>
            <p className="note" style={{ margin: 0 }}>A zip of the case, alerts, rule trace, simulations, decisions, actions, verification, audit entries and telemetry, with a SHA-256 manifest.</p>
            {can("evidence") && <div><button disabled={act.busy} onClick={() => go(() => api.post(`/cases/${id}/evidence-package`))}>Export package</button></div>}
            {c.packages.map((p: any) => (
              <div key={p.package_id} className="spread">
                <span className="mono">{fmtTime(p.created_at)} · {p.manifest_sha256.slice(0, 12)}…</span>
                <button onClick={() => api.download(`/evidence-packages/${p.package_id}/download`, `paf-cps-evidence-${id.slice(0, 8)}.zip`)}>Download</button>
              </div>
            ))}
          </div>
        </div>
      </div>
    </>
  );
}
