import v from "./validation_summary.json";

/** Before and after one secure federated round, scored on the same held-out benchmark. Two measures, two charts. */
function Slope({ title, before, after, max, fmt, better }: { title: string; before: number; after: number; max: number; fmt: (n: number) => string; better: string }) {
  const W = 300, H = 220, L = 70, R = 70, T = 30, B = 40;
  const y = (n: number) => T + (1 - n / max) * (H - T - B);
  const x0 = L, x1 = W - R;
  return (
    <figure className="fs">
      <figcaption>{title} <span>{better}</span></figcaption>
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`${title}: ${fmt(before)} before, ${fmt(after)} after`}>
        <line className="fs-base" x1={x0 - 20} x2={x1 + 20} y1={y(0)} y2={y(0)} />
        <line className="fs-line" x1={x0} y1={y(before)} x2={x1} y2={y(after)} />
        <circle className="fs-dot before" cx={x0} cy={y(before)} r={6}><title>{`Before: ${fmt(before)}`}</title></circle>
        <circle className="fs-dot after" cx={x1} cy={y(after)} r={7}><title>{`After: ${fmt(after)}`}</title></circle>
        <text className="fs-val" x={x0 - 14} y={y(before) + 6} textAnchor="end">{fmt(before)}</text>
        <text className="fs-val strong" x={x1 + 14} y={y(after) + 6}>{fmt(after)}</text>
        <text className="fs-axis" x={x0} y={H - 12} textAnchor="middle">Before</text>
        <text className="fs-axis" x={x1} y={H - 12} textAnchor="middle">After</text>
      </svg>
    </figure>
  );
}

export default function FederationSlopes() {
  const f = v.fed;
  return (
    <div className="fed">
      <div className="fed-charts">
        <Slope title="False alarms per hour" better="lower is better" before={f.before.false_positives_per_hour} after={f.after.false_positives_per_hour} max={4.5} fmt={(n) => n.toFixed(2)} />
        <Slope title="F1 score" better="higher is better" before={f.before.f1} after={f.after.f1} max={1} fmt={(n) => n.toFixed(2)} />
      </div>
      <ul className="fed-notes">
        <li><b>{f.participants} operators</b> trained on their own readings. Only masked model updates left each site.</li>
        <li>Recall stayed at <b>{Math.round(f.after.recall * 100)} %</b>: the gain came from fewer false alarms, not fewer catches.</li>
        <li>A deliberately faulty participant was <b>quarantined</b> in screened mode, and its secure round was <b>discarded</b>.</li>
        <li>The new model went live only after an approver signed off, and rolling back to the previous one {f.rollback ? "worked" : "failed"} in the drill.</li>
      </ul>
    </div>
  );
}
