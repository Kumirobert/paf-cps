import type { Me } from "../main";
import { api, fmtNum, fmtTime } from "../api";
import { Bars } from "../components/charts";
import { CLASS_LABEL, Head, Kpi, Loading, STATUS_LABEL, Sev, Tag, useLoad } from "../components/ui";

const SEV_COLOR: Record<string, string> = { critical: "#d4a93a", high: "#000000", medium: "#7a5b12", low: "#9a9a9a" };

export default function Overview({ me }: { me: Me }) {
  const { data, error } = useLoad<any>("/dashboard");
  const { data: cases } = useLoad<any[]>("/cases");
  if (!data) return <Loading error={error} />;
  const urgent = (cases || []).find((c) => c.status !== "closed" && (c.priority === "critical" || c.priority === "high"));
  const open = Object.fromEntries((data.open_cases || []).map((r: any) => [r.priority, Number(r.n)]));
  const sev = Object.fromEntries((data.anomalies_by_severity || []).map((r: any) => [r.severity, r]));
  const pendingHigh = ["critical", "high"].reduce((s, k) => s + Number(sev[k]?.pending || 0), 0);
  const m = data.active_model;
  return (
    <>
      <Head title="Overview" sub={`${me.operators.map((o) => o.company_name.replace(" (synthetic)", "")).join(" · ")}`}>
        <button onClick={() => api.download("/reports/cases", "paf-cps-cases.csv")}>Cases report</button>
        <button onClick={() => api.download("/reports/anomalies", "paf-cps-anomalies.csv")}>Alerts report</button>
        <button onClick={() => api.download("/reports/monitoring-gaps", "paf-cps-monitoring-gaps.csv")}>Monitoring gaps</button>
      </Head>
      {urgent && (
        <section className="attention" aria-label="Needs attention now">
          <div style={{ flex: "1 1 420px" }}>
            <div className="row">
              <Sev s={urgent.priority} />
              <span className="meta">{urgent.company_name.replace(" (synthetic)", "")}, opened {fmtTime(urgent.created_at)}</span>
            </div>
            <h2>{urgent.title}</h2>
            <p>
              {STATUS_LABEL[urgent.status]}
              {urgent.assignee ? `, owner ${urgent.assignee}` : ", no owner yet"}
              {Number(urgent.open_tasks) ? `, ${urgent.open_tasks} open task${Number(urgent.open_tasks) === 1 ? "" : "s"}` : ""}.
            </p>
          </div>
          <a className="go" href={`#/cases/${urgent.case_id}`}>Open the case</a>
        </section>
      )}
      <div className="grid g4">
        <Kpi label="Open cases" value={Object.values(open).reduce((a: number, b) => a + Number(b), 0)}
          sub={`${open.critical || 0} critical · ${open.high || 0} high`} />
        <Kpi label="High and critical alerts awaiting review" value={pendingHigh}
          sub={`${data.alerts_with_rule_trace_pct ?? "—"}% carry a safety-rule trace`} />
        <Kpi label="Active detection model" value={m?.model_version ?? "—"}
          sub={m ? `benchmark F1 ${fmtNum(m.metrics?.benchmark?.f1)} · ${fmtNum(m.metrics?.benchmark?.false_positives_per_hour)} false positives/h` : ""} />
        <Kpi label="Audit chain" value={data.audit_chain.intact ? <Tag kind="ok">intact</Tag> : <Tag kind="bad">broken</Tag>}
          sub={`${data.audit_chain.entries} hash-linked entries`} />
      </div>
      <div className="grid g3" style={{ marginTop: 14 }}>
        <div className="card">
          <h2>Alerts by severity</h2>
          <Bars items={["critical", "high", "medium", "low"].map((k) => ({ label: k, value: Number(sev[k]?.n || 0), color: SEV_COLOR[k] }))} />
        </div>
        <div className="card">
          <h2>Alerts by class</h2>
          <Bars items={(data.anomalies_by_class || []).map((r: any) => ({ label: CLASS_LABEL[r.anomaly_class] || r.anomaly_class, value: Number(r.n), color: '#000000' }))} />
        </div>
        <div className="card">
          <h2>Case pipeline</h2>
          <Bars items={["open", "investigating", "awaiting_decision", "decided", "action_recorded", "closed"].map((s) => ({
            label: s.replace("_", " "),
            value: Number((data.cases_by_status || []).find((r: any) => r.status === s)?.n || 0),
          }))} />
        </div>
      </div>
      <div className="grid g2" style={{ marginTop: 14 }}>
        <div className="card">
          <h2>Recurring concerns</h2>
          <p className="note" style={{ marginTop: -4 }}>Safety rules broken most often, by asset.</p>
          <table>
            <thead><tr><th>Asset</th><th>Operator</th><th>Rule</th><th style={{ textAlign: "right" }}>Alerts</th></tr></thead>
            <tbody>
              {(data.recurring || []).map((r: any, i: number) => (
                <tr key={i}><td>{r.asset_name}</td><td className="muted">{r.company_name.replace(" (synthetic)", "")}</td>
                  <td className="mono">{r.rule_name}</td><td className="num" style={{ textAlign: "right" }}>{r.n}</td></tr>
              ))}
            </tbody>
          </table>
          {!data.recurring?.length && <div className="empty">No rule violations yet.</div>}
        </div>
        <div className="card">
          <h2>Monitoring gaps</h2>
          <p className="note" style={{ marginTop: -4 }}>Assets with no telemetry, or with data-quality issues.</p>
          <table>
            <thead><tr><th>Asset</th><th>Type</th><th>Operator</th><th style={{ textAlign: "right" }}>Issues</th></tr></thead>
            <tbody>
              {(data.monitoring_gaps || []).map((r: any, i: number) => (
                <tr key={i}>
                  <td>{r.asset_name}</td>
                  <td className="muted">{r.asset_type.replace("_", " ").toLowerCase()}</td>
                  <td className="muted">{r.company_name.replace(" (synthetic)", "")}</td>
                  <td style={{ textAlign: "right" }}>{r.last_reading ? <span className="mono">{r.dq_issues}</span> : <Tag kind="warn">no telemetry</Tag>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </>
  );
}
