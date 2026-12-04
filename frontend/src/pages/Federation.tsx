import { useState } from "react";
import type { Me } from "../main";
import { api, fmtNum, fmtTime } from "../api";
import { Head, Loading, Tag, useAction, useLoad } from "../components/ui";

const STATUS_KIND: Record<string, string> = { APPROVED: "ok", CANDIDATE: "warn", REJECTED: "bad", DRAFT: "neutral", RETIRED: "neutral" };

export default function Federation({ me }: { me: Me }) {
  const st = useLoad<any>("/federation");
  const models = useLoad<any[]>("/models");
  const [faulty, setFaulty] = useState(false);
  const [rationale, setRationale] = useState("");
  const [last, setLast] = useState<any>(null);
  const act = useAction();
  const canRun = me.permissions.includes("federation");
  const canPromote = me.permissions.includes("models_promote");
  const reload = () => { st.reload(); models.reload(); };

  if (!st.data || !models.data) return <Loading error={st.error || models.error} />;
  const active = models.data.find((m) => m.is_active);

  return (
    <>
      <Head title="Federated learning" sub="Each operator trains on its own data; only a clipped weight update reaches the coordinator. People decide what gets promoted.">
        {canRun && (
          <>
            <label className="row note"><input type="checkbox" checked={faulty} onChange={(e) => setFaulty(e.target.checked)} /> include a faulty participant (test harness)</label>
            <button className="primary" disabled={act.busy} onClick={() => act.run(async () => setLast(await api.post("/federation/rounds", { simulate_faulty_participant: faulty })), reload)}>
              {act.busy ? "Running round…" : "Run a round"}
            </button>
          </>
        )}
      </Head>
      <div className="explain" style={{ marginBottom: 14 }}>{st.data.privacy_note}</div>
      {act.error && <div className="err" style={{ marginBottom: 14 }}>{act.error}</div>}
      {last && (
        <div className="card" style={{ marginBottom: 14 }}>
          <h2>Round {last.round_id} result</h2>
          <p style={{ margin: 0 }}>
            {last.accepted} update{last.accepted === 1 ? "" : "s"} accepted, {last.quarantined} quarantined.
            {last.metrics.benchmark_candidate && <> Candidate F1 on the benchmark <b>{fmtNum(last.metrics.benchmark_candidate.f1)}</b> vs active <b>{fmtNum(last.metrics.benchmark_base.f1)}</b>. It stays a candidate until someone promotes it.</>}
          </p>
        </div>
      )}

      <div className="grid g-side">
        <div className="stack">
          <div className="card table-wrap">
            <h2>Model registry</h2>
            <table>
              <thead><tr><th>Version</th><th>Status</th><th style={{ textAlign: "right" }}>F1</th><th style={{ textAlign: "right" }}>Precision</th><th style={{ textAlign: "right" }}>Recall</th><th style={{ textAlign: "right" }}>FP / h</th><th>Artifact</th><th></th></tr></thead>
              <tbody>
                {models.data.map((m) => {
                  const b = m.metrics?.benchmark || {};
                  return (
                    <tr key={m.model_id}>
                      <td className="mono">{m.model_version}{m.is_active && <> <Tag kind="accent">active</Tag></>}</td>
                      <td><Tag kind={STATUS_KIND[m.validation_status]}>{m.validation_status.toLowerCase()}</Tag></td>
                      <td className="num" style={{ textAlign: "right" }}>{fmtNum(b.f1)}</td>
                      <td className="num" style={{ textAlign: "right" }}>{fmtNum(b.precision)}</td>
                      <td className="num" style={{ textAlign: "right" }}>{fmtNum(b.recall)}</td>
                      <td className="num" style={{ textAlign: "right" }}>{fmtNum(b.false_positives_per_hour)}</td>
                      <td className="mono">{m.artifact_sha256.slice(0, 10)}…</td>
                      <td>
                        {canPromote && m.validation_status === "CANDIDATE" && (
                          <div className="row">
                            <button className="primary" disabled={act.busy || rationale.length < 3} onClick={() => act.run(() => api.post(`/models/${m.model_id}/promote`, { rationale }), reload)}>Promote</button>
                            <button disabled={act.busy || rationale.length < 3} onClick={() => act.run(() => api.post(`/models/${m.model_id}/reject`, { rationale }), reload)}>Reject</button>
                          </div>
                        )}
                        {canPromote && m.validation_status === "APPROVED" && !m.is_active && (
                          <button disabled={act.busy || rationale.length < 3} onClick={() => act.run(() => api.post(`/models/${m.model_id}/rollback`, { rationale }), reload)}>Roll back to this</button>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
            {canPromote && (
              <input style={{ width: "100%", marginTop: 10 }} placeholder="Rationale for promote, reject or rollback (required)" value={rationale} onChange={(e) => setRationale(e.target.value)} />
            )}
            <p className="note">Benchmark: held-out synthetic test split. A candidate can be promoted only if its F1 is within 0.02 of the active model ({active?.model_version}) or better.</p>
          </div>

          <div className="card table-wrap">
            <h2>Rounds</h2>
            <table>
              <thead><tr><th>#</th><th>Started</th><th>Base → candidate</th><th style={{ textAlign: "right" }}>Accepted</th><th style={{ textAlign: "right" }}>Quarantined</th><th style={{ textAlign: "right" }}>F1 change</th></tr></thead>
              <tbody>
                {st.data.rounds.map((r: any) => (
                  <tr key={r.round_id}>
                    <td className="mono">{r.round_id}</td>
                    <td className="mono">{fmtTime(r.started_at)}</td>
                    <td className="mono">{r.base_version} → {r.candidate_version || "—"}</td>
                    <td className="num" style={{ textAlign: "right" }}>{r.accepted_updates}</td>
                    <td className="num" style={{ textAlign: "right" }}>{r.rejected_updates ? <Tag kind="bad">{r.rejected_updates}</Tag> : 0}</td>
                    <td className="num" style={{ textAlign: "right" }}>{r.metrics?.f1_change !== undefined ? (r.metrics.f1_change >= 0 ? "+" : "") + fmtNum(r.metrics.f1_change) : "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            {!st.data.rounds.length && <div className="empty">No rounds yet.</div>}
          </div>

          <div className="card table-wrap">
            <h2>Participant updates</h2>
            <table>
              <thead><tr><th>Round</th><th>Operator</th><th style={{ textAlign: "right" }}>Samples</th><th style={{ textAlign: "right" }}>Update norm</th><th>Status</th><th>Reason</th></tr></thead>
              <tbody>
                {st.data.updates.map((u: any, i: number) => (
                  <tr key={i}>
                    <td className="mono">{u.round_id}</td>
                    <td>{u.company_name.replace(" (synthetic)", "")}</td>
                    <td className="num" style={{ textAlign: "right" }}>{u.n_samples}</td>
                    <td className="num" style={{ textAlign: "right" }}>{fmtNum(u.update_norm, 3)}{u.clipped && <span className="note"> clipped</span>}</td>
                    <td><Tag kind={u.status === "ACCEPTED" ? "ok" : "bad"}>{u.status.toLowerCase()}</Tag></td>
                    <td className="note">{u.reason || ""}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>

        <div className="stack">
          <div className="card">
            <h2>Participants</h2>
            {st.data.participants.map((p: any) => (
              <div key={p.participant_id} style={{ padding: "6px 0", borderBottom: "1px solid var(--line)" }}>
                <div className="spread"><b>{p.company_name.replace(" (synthetic)", "")}</b><Tag kind="ok">{p.status}</Tag></div>
                <div className="note mono">credential {p.credential_fingerprint}… · {p.agreement_ref}</div>
              </div>
            ))}
          </div>
          <div className="card">
            <h2>Promotion history</h2>
            <ul className="timeline">
              {st.data.promotions.map((p: any) => (
                <li key={p.promotion_id}>
                  <div className="t">{fmtTime(p.created_at)} · {p.approved_by_name}</div>
                  <b>{p.action === "ROLLBACK" ? "Rolled back to" : "Promoted"} {p.model_version}</b>{p.previous_version && <> (was {p.previous_version})</>}
                  <div className="note">{p.rationale}</div>
                </li>
              ))}
            </ul>
          </div>
          <div className="card">
            <h2>Update screening</h2>
            <ul className="note" style={{ paddingLeft: 18, margin: 0, lineHeight: 1.7 }}>
              <li>Non-finite values are rejected.</li>
              <li>Updates over 5× the median norm are quarantined.</li>
              <li>Updates pointing against the participant median are quarantined.</li>
              <li>Accepted updates are clipped to norm 1.0 and averaged by sample count.</li>
              <li>Not yet implemented: secure aggregation, differential privacy.</li>
            </ul>
          </div>
        </div>
      </div>
    </>
  );
}
