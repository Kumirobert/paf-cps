import trace from "./gulf_trace.json";

type Pt = { t: string; temp: number | null; power: number; soc: number; unauth: number; cmd: number };
const rows = trace as Pt[];

export const EVENTS = [
  { t: "04:55", label: "Access attempts" },
  { t: "05:10", label: "Charge forced" },
  { t: "05:21", label: "Above 45 °C" },
  { t: "05:36", label: "Safe mode" },
  { t: "07:06", label: "Verified" },
];

const W = 1200;
const L = 64;
const R = 28;
const START = 4 * 60 + 30;
const END = 7 * 60 + 15;
const mins = (t: string) => Number(t.slice(0, 2)) * 60 + Number(t.slice(3, 5));
const X = (t: string) => L + ((mins(t) - START) / (END - START)) * (W - L - R);

// Temperature panel
const T_TOP = 52;
const T_H = 230;
const T_MIN = 20;
const T_MAX = 100;
const YT = (v: number) => T_TOP + T_H - ((v - T_MIN) / (T_MAX - T_MIN)) * T_H;
const LIMIT = 45;

// Power panel (kW; negative = charging)
const P_TOP = T_TOP + T_H + 34;
const P_H = 64;
const P_MIN = -2800;
const P_MAX = 600;
const YP = (v: number) => P_TOP + P_H - ((v - P_MIN) / (P_MAX - P_MIN)) * P_H;

// Cyber event lane
const C_TOP = P_TOP + P_H + 30;
const C_H = 40;
const H = C_TOP + C_H + 34;

function path(get: (p: Pt) => number | null, y: (v: number) => number) {
  let d = "";
  let pen = false;
  for (const p of rows) {
    const v = get(p);
    if (v === null) {
      pen = false;
      continue;
    }
    d += `${pen ? "L" : "M"}${X(p.t).toFixed(1)} ${y(v).toFixed(1)}`;
    pen = true;
  }
  return d;
}

const tempPath = path((p) => p.temp, YT);
const temps = rows.filter((p) => p.temp !== null) as (Pt & { temp: number })[];
const yLim = YT(LIMIT);
const overPath =
  `M${X(temps[0].t).toFixed(1)} ${yLim}` +
  temps.map((p) => `L${X(p.t).toFixed(1)} ${Math.min(YT(p.temp), yLim).toFixed(1)}`).join("") +
  `L${X(temps[temps.length - 1].t).toFixed(1)} ${yLim}Z`;
const peak = temps.reduce((a, b) => (b.temp > a.temp ? b : a));
const powerPath = path((p) => p.power, YP);
const ticks = ["04:30", "05:00", "05:30", "06:00", "06:30", "07:00"];

export default function TrendRecorder() {
  return (
    <svg
      className="recorder"
      viewBox={`0 0 ${W} ${H}`}
      role="img"
      aria-label="Replay of the synthetic Gulf Coast incident on battery BESS-G2. Unauthorized access attempts start at 04:55, a forced charge at 05:10 drives rack temperature above the 45 degree limit at 05:21 to a peak near 95 degrees, local safe mode at 05:36 stops the charge, and readings are verified back inside every limit at 07:06."
    >
      <defs>
        <pattern id="paper" width="20" height="20" patternUnits="userSpaceOnUse">
          <path d="M20 0H0V20" fill="none" stroke="var(--grid)" strokeWidth="0.6" />
        </pattern>
      </defs>

      <rect x={L} y={T_TOP} width={W - L - R} height={C_TOP + C_H - T_TOP} fill="url(#paper)" />

      {/* temperature panel */}
      <rect x={L} y={YT(LIMIT)} width={W - L - R} height={T_TOP + T_H - YT(LIMIT)} className="envelope" />
      <line x1={L} x2={W - R} y1={YT(LIMIT)} y2={YT(LIMIT)} className="limit" />
      <text x={W - R - 6} y={YT(LIMIT) - 7} textAnchor="end" className="limit-label">45 °C rack limit</text>
      <text x={L + 8} y={YT(LIMIT) + 18} className="zone-label">Inside the safety envelope</text>
      {[20, 45, 70, 95].map((v) => (
        <text key={v} x={L - 10} y={YT(v) + 4} textAnchor="end" className="axis">{v}</text>
      ))}
      <text x={L} y={T_TOP - 14} className="panel-label">Rack temperature, °C</text>
      <clipPath id="over-limit">
        <rect x={L} y={0} width={W - L - R} height={yLim} />
      </clipPath>
      <path d={overPath} className="exceed" />
      <path d={tempPath} className="trace temp" pathLength={1} />
      <path d={tempPath} className="trace temp-over" pathLength={1} clipPath="url(#over-limit)" />
      <g className="peak">
        <circle cx={X(peak.t)} cy={YT(peak.temp)} r={5} />
        <text x={X(peak.t) - 12} y={YT(peak.temp) + 5} textAnchor="end">{peak.temp.toFixed(1)} °C peak</text>
      </g>

      {/* power panel */}
      <text x={L} y={P_TOP - 10} className="panel-label">Power, kW (below zero is charging)</text>
      <line x1={L} x2={W - R} y1={YP(0)} y2={YP(0)} className="zero" />
      <line x1={L} x2={W - R} y1={YP(-2100)} y2={YP(-2100)} className="limit thin" />
      <text x={W - R - 6} y={YP(-2100) + 13} textAnchor="end" className="limit-label">105 % of rating</text>
      <path d={powerPath} className="trace power" pathLength={1} />

      {/* cyber lane */}
      <text x={L} y={C_TOP - 10} className="panel-label">Unauthorized API attempts and control commands per minute</text>
      {rows.map((p) => (
        <g key={p.t}>
          {p.unauth > 0 && (
            <rect className="tick unauth" x={X(p.t) - 2.2} width={2.6} y={C_TOP + C_H - Math.min(C_H, p.unauth * 3)} height={Math.min(C_H, p.unauth * 3)}
              style={{ animationDelay: `${0.3 + ((mins(p.t) - START) / (END - START)) * 2.4}s` }} />
          )}
          {p.cmd > 1 && (
            <rect className="tick cmd" x={X(p.t) + 0.6} width={2.6} y={C_TOP + C_H - Math.min(C_H, p.cmd * 1.6)} height={Math.min(C_H, p.cmd * 1.6)}
              style={{ animationDelay: `${0.3 + ((mins(p.t) - START) / (END - START)) * 2.4}s` }} />
          )}
        </g>
      ))}
      <line x1={L} x2={W - R} y1={C_TOP + C_H} y2={C_TOP + C_H} className="zero" />

      {/* event markers keyed to the sequence below the chart */}
      {EVENTS.map((e) => {
        const x = X(e.t);
        const delay = 0.3 + ((mins(e.t) - START) / (END - START)) * 2.4;
        return (
          <g key={e.t} className="marker" style={{ animationDelay: `${delay + 0.15}s` }}>
            <line x1={x} x2={x} y1={T_TOP - 6} y2={C_TOP + C_H} />
            <text x={x} y={T_TOP - 12} textAnchor="middle" className="marker-time">{e.t}</text>
          </g>
        );
      })}

      {ticks.map((t) => (
        <text key={t} x={X(t)} y={H - 10} textAnchor="middle" className="axis">{t} UTC</text>
      ))}
    </svg>
  );
}
