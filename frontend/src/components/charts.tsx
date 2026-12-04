type Pt = Record<string, any>;

export interface Series {
  key: string;
  label: string;
  color: string;
  unit?: string;
}

/** Small multiple time-series panels sharing one time axis, with an optional shaded window. */
export function TimePanels({
  rows,
  panels,
  window,
  height = 92,
}: {
  rows: Pt[];
  panels: Series[];
  window?: [string, string];
  height?: number;
}) {
  if (!rows.length) return <div className="empty">No telemetry in this window.</div>;
  const W = 720;
  const left = 54;
  const right = 12;
  const gap = 18;
  const t = rows.map((r) => Date.parse(r.observed_at));
  const t0 = Math.min(...t);
  const t1 = Math.max(...t);
  const X = (v: number) => left + ((v - t0) / Math.max(1, t1 - t0)) * (W - left - right);
  const H = panels.length * (height + gap) + 22;
  const hours: number[] = [];
  const step = (t1 - t0) / 3600e3 > 8 ? 2 * 3600e3 : 3600e3 / 2;
  for (let h = Math.ceil(t0 / step) * step; h <= t1; h += step) hours.push(h);

  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="chart" width="100%" role="img" aria-label="Telemetry around the anomaly">
      {window && (
        <rect
          x={X(Date.parse(window[0]))}
          y={0}
          width={Math.max(2, X(Date.parse(window[1])) - X(Date.parse(window[0])))}
          height={H - 22}
          fill="#b42318"
          opacity={0.07}
        />
      )}
      {panels.map((p, i) => {
        const y0 = i * (height + gap);
        const vals = rows.map((r) => (r[p.key] === null || r[p.key] === undefined ? null : Number(r[p.key])));
        const finite = vals.filter((v): v is number => v !== null);
        const lo = finite.length ? Math.min(...finite) : 0;
        const hi = finite.length ? Math.max(...finite) : 1;
        const pad = (hi - lo) * 0.1 || 1;
        const Y = (v: number) => y0 + height - ((v - (lo - pad)) / (hi - lo + 2 * pad)) * height;
        let d = "";
        let pen = false;
        vals.forEach((v, j) => {
          if (v === null) {
            pen = false;
            return;
          }
          d += `${pen ? "L" : "M"}${X(t[j]).toFixed(1)} ${Y(v).toFixed(1)}`;
          pen = true;
        });
        return (
          <g key={p.key}>
            <line x1={left} x2={W - right} y1={y0 + height} y2={y0 + height} stroke="#e2e4e1" />
            <text x={left - 6} y={y0 + 10} textAnchor="end">{hi.toFixed(hi > 100 ? 0 : 1)}</text>
            <text x={left - 6} y={y0 + height} textAnchor="end">{lo.toFixed(lo > 100 ? 0 : 1)}</text>
            <text x={left + 4} y={y0 + 11} style={{ fill: p.color, fontWeight: 600 }}>
              {p.label}
              {p.unit ? ` (${p.unit})` : ""}
            </text>
            <path d={d} fill="none" stroke={p.color} strokeWidth={1.4} />
          </g>
        );
      })}
      {hours.map((h) => (
        <text key={h} x={X(h)} y={H - 6} textAnchor="middle">
          {new Date(h).toISOString().slice(11, 16)}
        </text>
      ))}
    </svg>
  );
}

/** Temperature trajectory for one simulated response, with the 45 C limit. */
export function SimSpark({ traj, limit = 45 }: { traj: { minute: number; temperature_c: number }[]; limit?: number }) {
  if (!traj?.length) return <div className="note">No trajectory (missing initial state).</div>;
  const W = 240;
  const H = 58;
  const vals = traj.map((p) => p.temperature_c);
  const lo = Math.min(...vals, limit) - 2;
  const hi = Math.max(...vals, limit) + 2;
  const X = (m: number) => 4 + ((m - 1) / (traj.length - 1)) * (W - 8);
  const Y = (v: number) => H - 4 - ((v - lo) / (hi - lo)) * (H - 8);
  const d = traj.map((p, i) => `${i ? "L" : "M"}${X(p.minute).toFixed(1)} ${Y(p.temperature_c).toFixed(1)}`).join("");
  const over = vals.some((v) => v > limit);
  return (
    <svg viewBox={`0 0 ${W} ${H}`} width="100%" height={H} className="chart" role="img" aria-label="Simulated temperature">
      <line x1={0} x2={W} y1={Y(limit)} y2={Y(limit)} stroke="#b42318" strokeDasharray="3 3" strokeWidth={1} />
      <text x={4} y={Math.max(10, Y(limit) - 3)} style={{ fill: "#b42318" }}>limit 45 °C</text>
      <path d={d} fill="none" stroke={over ? "#b42318" : "#1a7f4b"} strokeWidth={1.6} />
    </svg>
  );
}

export function Bars({ items }: { items: { label: string; value: number; color?: string }[] }) {
  const max = Math.max(1, ...items.map((i) => i.value));
  return (
    <div className="stack" style={{ gap: 6 }}>
      {items.map((i) => (
        <div key={i.label} style={{ display: "grid", gridTemplateColumns: "120px 1fr 36px", gap: 8, alignItems: "center" }}>
          <span className="note">{i.label}</span>
          <div style={{ background: "#eef0ee", borderRadius: 4, height: 10 }}>
            <div style={{ width: `${(i.value / max) * 100}%`, background: i.color || "#0f5e63", height: 10, borderRadius: 4 }} />
          </div>
          <span className="mono" style={{ textAlign: "right" }}>{i.value}</span>
        </div>
      ))}
    </div>
  );
}
