import { useState } from "react";
import type { Me } from "../main";
import { api, fmtNum, fmtTime } from "../api";
import { Head, Loading, Tag, useAction, useLoad } from "../components/ui";

function DetectionTable({ ed }: { ed: any }) {
  const rows = [["Medium and above", ed.threshold_medium_plus], ["High and above (opens a case)", ed.threshold_high_plus]];
  return (
    <table>
      <thead><tr><th>Alert threshold</th><th style={{ textAlign: "right" }}>Caught</th><th style={{ textAlign: "right" }}>Missed</th><th style={{ textAlign: "right" }}>False alarms</th><th style={{ textAlign: "right" }}>Precision</th><th style={{ textAlign: "right" }}>Recall</th><th style={{ textAlign: "right" }}>F1</th></tr></thead>
      <tbody>{rows.map(([label, m]: any) => (
        <tr key={label}><td>{label}</td>
          <td className="num" style={{ textAlign: "right" }}>{m.true_positive_events}</td><td className="num" style={{ textAlign: "right" }}>{m.missed_events}</td>
          <td className="num" style={{ textAlign: "right" }}>{m.false_alarms}</td><td className="num" style={{ textAlign: "right" }}>{fmtNum(m.precision, 3)}</td>
          <td className="num" style={{ textAlign: "right" }}>{fmtNum(m.recall, 3)}</td><td className="num" style={{ textAlign: "right" }}>{fmtNum(m.f1, 3)}</td></tr>))}
      </tbody>
    </table>
  );
}

function ByKind({ ed }: { ed: any }) {
  const truth: Record<string, string> = { command_abuse: "attack", stealth: "attack", subtle_command: "attack", cooling_failure: "fault", network_spike: "benign", grid_response: "benign", maintenance: "benign" };
  return (
    <table>
      <thead><tr><th>Event kind</th><th>Truth</th><th style={{ textAlign: "right" }}>Events</th><th style={{ textAlign: "right" }}>Medium+</th><th style={{ textAlign: "right" }}>High+</th></tr></thead>
      <tbody>{Object.entries(ed.by_kind).map(([k, v]: any) => (
        <tr key={k}><td>{k.replace(/_/g, " ")}</td><td><Tag kind={truth[k] === "benign" ? "neutral" : "accent"}>{truth[k]}</Tag></td>
          <td className="num" style={{ textAlign: "right" }}>{v.events}</td><td className="num" style={{ textAlign: "right" }}>{v.detected_medium_plus}</td><td className="num" style={{ textAlign: "right" }}>{v.detected_high_plus}</td></tr>))}
      </tbody>
    </table>
  );
}

export default function Validation({ me }: { me: Me }) {
  const { data, error } = useLoad<any>("/validation");
  const act = useAction();
  const [lab, setLab] = useState<any>(null);
  if (!data) return <Loading error={error} />;
  const r = data.report;
  const canRun = me.permissions.includes("users");

  return (
    <>
      <Head title="Validation" sub="How well detection, the battery model and federated learning perform on held-out synthetic data, with the limits stated.">
        {canRun && <button className="primary" disabled={act.busy} onClick={() => act.run(async () => setLab(await api.post("/validation/lab-check")))}>{act.busy ? "Running lab check…" : "Run lab check now"}</button>}
      </Head>
      <div className="explain" style={{ marginBottom: 22 }}>
        Status: internal validation on synthetic data only, not yet independently reproduced. These numbers say how the design behaves on data it was not trained on. They say nothing about real equipment.
      </div>
      {act.error && <div className="err" style={{ marginBottom: 14 }}>{act.error}</div>}

      {lab && (
        <section className="card" style={{ marginBottom: 22 }}>
          <h2>Lab check, {fmtTime(lab.ran_at)}</h2>
          <p className="note" style={{ marginTop: -4 }}>
            The benchmark test split run through live detection with the {lab.approved_rules} currently approved rules and model {lab.active_model}. Nothing it created was kept.
            {lab.approved_rules === 0 && " No rules are approved, so no rule-based alert can fire."}
          </p>
          <DetectionTable ed={lab.event_detection} />
          <p className="note">Battery model: {lab.event_detection.twin.as_expected} of {lab.event_detection.twin.scenarios_checked} scenarios as expected. Active model on the benchmark: F1 {fmtNum(lab.model_benchmark.f1, 3)}, {fmtNum(lab.model_benchmark.false_positives_per_hour)} false positives per hour.</p>
        </section>
      )}

      {!r ? <div className="empty">No validation report yet. Run <span className="mono">make validate</span> to create one.</div> : (
        <>
          <p className="note">Committed report from {fmtTime(r.generated_at)}, system {r.system_version}. {r.acceptance_suite ? `Acceptance suite: ${r.acceptance_suite.summary}.` : ""} Full text: <span className="mono">docs/validation/validation-report.md</span>.</p>
          <div className="grid g2">
            <section className="card">
              <h2>Detection, scored per event</h2>
              <p className="note" style={{ marginTop: -4 }}>{r.event_detection.events} labeled events over {r.event_detection.operating_hours} operating hours on {r.event_detection.assets} batteries.</p>
              <DetectionTable ed={r.event_detection} />
            </section>
            <section className="card">
              <h2>By event kind</h2>
              <ByKind ed={r.event_detection} />
            </section>
            <section className="card">
              <h2>Physics, explanation and the battery model</h2>
              <ul style={{ margin: 0, paddingLeft: 18, lineHeight: 1.8 }}>
                <li>High and critical alerts with a safety-rule trace: {r.event_detection.physics.with_rule_trace_pct}%</li>
                <li>Complete explanation packages: {r.event_detection.explainability.complete_package_pct}%</li>
                <li>Battery model scenarios as expected: {r.event_detection.twin.as_expected} of {r.event_detection.twin.scenarios_checked}</li>
                <li>Median detection time: {r.event_detection.detection_latency_min.median} min from process deviation (negative: cyber activity flagged first)</li>
              </ul>
            </section>
            <section className="card">
              <h2>Federated learning and governance</h2>
              <ul style={{ margin: 0, paddingLeft: 18, lineHeight: 1.8 }}>
                <li>Secure round: benchmark F1 {fmtNum(r.federation.secure_round.benchmark_base?.f1, 3)} → {fmtNum(r.federation.secure_round.benchmark_candidate?.f1, 3)}</li>
                <li>Faulty participant, screened: {r.federation.screened_round_with_faulty_participant.quarantined} quarantined</li>
                <li>Faulty participant, secure: round {r.federation.secure_round_with_faulty_participant.status}</li>
                <li>Rollback drill: {r.federation.promotion_and_rollback.rollback_success ? "succeeded" : "failed"}</li>
                <li>Audit chain intact: {r.governance.audit_chain_intact ? "yes" : "no"}; evidence package verified: {r.governance.evidence_package_verified ? "yes" : "no"}</li>
              </ul>
            </section>
          </div>
          <p className="note" style={{ marginTop: 18 }}>Not measured: time to triage, MTTR, analyst effort and adoption. These need people working real cases.</p>
        </>
      )}
    </>
  );
}
