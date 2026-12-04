import { useState } from "react";
import { fmtNum, fmtTime } from "../api";
import { CLASS_LABEL, Head, Loading, Sev, Tag, useLoad } from "../components/ui";

export default function Alerts() {
  const [sev, setSev] = useState("");
  const [status, setStatus] = useState("");
  const q = new URLSearchParams();
  if (sev) q.set("severity", sev);
  if (status) q.set("status", status);
  const { data, error } = useLoad<any[]>(`/anomalies?${q}`);
  return (
    <>
      <Head title="Alerts" sub="Every detected anomaly, most severe first. Each carries its rule trace, cyber indicators and explanation.">
        <select value={sev} onChange={(e) => setSev(e.target.value)} aria-label="Severity">
          <option value="">All severities</option>
          {["critical", "high", "medium", "low"].map((s) => <option key={s}>{s}</option>)}
        </select>
        <select value={status} onChange={(e) => setStatus(e.target.value)} aria-label="Review status">
          <option value="">Any review status</option>
          {["PENDING", "CONFIRMED", "DISMISSED"].map((s) => <option key={s}>{s}</option>)}
        </select>
      </Head>
      <div className="card table-wrap">
        {!data ? <Loading error={error} /> : (
          <table>
            <thead>
              <tr><th>Severity</th><th>Class</th><th>What happened</th><th>Asset</th><th>Window</th>
                <th style={{ textAlign: "right" }}>Confidence</th><th style={{ textAlign: "right" }}>Uncertainty</th><th>Review</th><th>Case</th></tr>
            </thead>
            <tbody>
              {data.map((a) => (
                <tr key={a.anomaly_id} className="click" onClick={() => (window.location.hash = `#/alerts/${a.anomaly_id}`)}>
                  <td><Sev s={a.severity} /></td>
                  <td>{CLASS_LABEL[a.anomaly_class]}</td>
                  <td>{a.anomaly_type}</td>
                  <td>{a.asset_name}<div className="note">{a.company_name.replace(" (synthetic)", "")}</div></td>
                  <td className="mono">{fmtTime(a.window_start)}</td>
                  <td className="num" style={{ textAlign: "right" }}>{fmtNum(a.confidence_score)}</td>
                  <td className="num" style={{ textAlign: "right" }}>{fmtNum(a.uncertainty)}</td>
                  <td><Tag kind={a.human_review_status === "CONFIRMED" ? "accent" : "neutral"}>{a.human_review_status.toLowerCase()}</Tag></td>
                  <td>{a.case_id ? <a href={`#/cases/${a.case_id}`} onClick={(e) => e.stopPropagation()}>open</a> : <span className="muted">—</span>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        {data && !data.length && <div className="empty">No alerts match.</div>}
      </div>
    </>
  );
}
