import { useState } from "react";
import type { Me } from "../main";
import { api, fmtTime } from "../api";
import { Head, Loading, Tag, useAction, useLoad } from "../components/ui";

export default function Imports({ me }: { me: Me }) {
  const runs = useLoad<any[]>("/imports");
  const dq = useLoad<any[]>("/data-quality");
  const [op, setOp] = useState(me.operators[0]?.operator_id || "");
  const [kind, setKind] = useState("telemetry");
  const [file, setFile] = useState<File | null>(null);
  const [result, setResult] = useState<any>(null);
  const act = useAction();
  const can = me.permissions.includes("import");

  const upload = () =>
    act.run(async () => {
      const form = new FormData();
      form.append("file", file!);
      const r = await api.upload(`/operators/${op}/imports?kind=${kind}`, form);
      setResult(r);
      runs.reload();
      dq.reload();
    });

  return (
    <>
      <Head title="Data imports" sub="Telemetry and security events arrive by file import or manual entry. Each file is hashed; every row keeps its source." />
      {can && (
        <div className="card stack" style={{ marginBottom: 14, gap: 10 }}>
          <h2 style={{ margin: 0 }}>Import a file</h2>
          <div className="row">
            <select value={op} onChange={(e) => setOp(e.target.value)} aria-label="Operator">
              {me.operators.map((o) => <option key={o.operator_id} value={o.operator_id}>{o.company_name}</option>)}
            </select>
            <select value={kind} onChange={(e) => setKind(e.target.value)} aria-label="Kind">
              <option value="telemetry">Telemetry (CSV or JSON)</option>
              <option value="labels">Reviewed incident labels (CSV)</option>
            </select>
            <input type="file" accept=".csv,.json" onChange={(e) => setFile(e.target.files?.[0] || null)} />
            <button className="primary" disabled={!file || act.busy} onClick={upload}>{act.busy ? "Importing…" : "Import and run detection"}</button>
          </div>
          <p className="note" style={{ margin: 0 }}>
            Columns: asset_name, observed_at (ISO 8601 with zone), voltage_v, current_a, power_kw, temperature_c, state_of_charge_pct,
            network_packet_count, unauthorized_api_attempts, command_count, latency_ms, system_status_code. Sample files are in <span className="mono">data/</span>.
          </p>
          {act.error && <div className="err">{act.error}</div>}
          {result && (
            <div className="explain mono" style={{ whiteSpace: "pre-wrap" }}>{JSON.stringify(result, null, 2)}</div>
          )}
        </div>
      )}
      <div className="card table-wrap" style={{ marginBottom: 14 }}>
        <h2>Import history</h2>
        {!runs.data ? <Loading error={runs.error} /> : (
          <table>
            <thead><tr><th>When</th><th>Operator</th><th>Source</th><th>SHA-256</th><th style={{ textAlign: "right" }}>Accepted</th><th style={{ textAlign: "right" }}>Rejected</th><th style={{ textAlign: "right" }}>Data issues</th><th style={{ textAlign: "right" }}>Alerts</th></tr></thead>
            <tbody>
              {runs.data.map((r) => (
                <tr key={r.run_id}>
                  <td className="mono">{fmtTime(r.created_at)}</td>
                  <td className="muted">{r.company_name.replace(" (synthetic)", "")}</td>
                  <td>{r.source_name}</td>
                  <td className="mono">{r.source_sha256.slice(0, 12)}…</td>
                  <td className="num" style={{ textAlign: "right" }}>{r.accepted_count}</td>
                  <td className="num" style={{ textAlign: "right" }}>{r.rejected_count ? <Tag kind="warn">{r.rejected_count}</Tag> : 0}</td>
                  <td className="num" style={{ textAlign: "right" }}>{r.dq_issues}</td>
                  <td className="num" style={{ textAlign: "right" }}>{r.anomalies}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
      <div className="card table-wrap">
        <h2>Data-quality issues</h2>
        {!dq.data ? <Loading error={dq.error} /> : (
          <table>
            <thead><tr><th>Observed</th><th>Asset</th><th>Issue</th><th>Detail</th></tr></thead>
            <tbody>
              {dq.data.map((d) => (
                <tr key={d.issue_id}>
                  <td className="mono">{fmtTime(d.observed_at)}</td>
                  <td>{d.asset_name || "—"}<div className="note">{d.company_name.replace(" (synthetic)", "")}</div></td>
                  <td><Tag kind="warn">{d.issue_type.replace(/_/g, " ")}</Tag></td>
                  <td>{d.detail}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </>
  );
}
