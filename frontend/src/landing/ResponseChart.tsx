import { useState } from "react";
import twin from "./twin_g2.json";

/** The four candidate responses the battery model tested for the BESS-G2 alert: rack temperature over 30 minutes. */
const W = 960, H = 400, L = 56, R = 250, T = 24, B = 44;
const Y0 = 20, Y1 = 70, MIN = 30;
const x = (m: number) => L + (m / MIN) * (W - L - R);
const y = (c: number) => T + (1 - (Math.min(c, Y1) - Y0) / (Y1 - Y0)) * (H - T - B);

const STYLE: Record<string, { cls: string; dash?: string }> = {
  restrict: { cls: "unsafe" },
  discharge: { cls: "unsafe", dash: "7 6" },
  revert: { cls: "stable" },
  safemode: { cls: "stable", dash: "2 5" },
};
const SHORT: Record<string, string> = {
  restrict: "Restrict remote session",
  discharge: "Rapid discharge",
  revert: "Revert to schedule",
  safemode: "Local safe mode",
};

export default function ResponseChart() {
  const [hover, setHover] = useState<number | null>(null);
  const rs = twin.responses;
  const restrict = rs.find((r) => r.key === "restrict")!;
  const crossHard = restrict.temp.findIndex((t) => t > 60);
  const peak = restrict.temp[restrict.temp.length - 1];
  const discharge = rs.find((r) => r.key === "discharge")!;
  const dischargePct = Math.round((Math.max(...discharge.power) / 2000) * 100);

  const path = (temps: number[]) => {
    const pts: string[] = [];
    for (let m = 0; m < temps.length; m++) {
      pts.push(`${m ? "L" : "M"}${x(m).toFixed(1)},${y(temps[m]).toFixed(1)}`);
      if (temps[m] >= Y1) break;
    }
    return pts.join(" ");
  };
  const clipMinute = restrict.temp.findIndex((t) => t >= Y1);

  const onMove = (e: React.PointerEvent<SVGRectElement>) => {
    const box = e.currentTarget.getBoundingClientRect();
    const m = Math.round(((e.clientX - box.left) / box.width) * MIN);
    setHover(Math.max(0, Math.min(MIN, m)));
  };

  return (
    <div className="rc-wrap">
      <svg className="rc" viewBox={`0 0 ${W} ${H}`} role="img"
        aria-label={`Rack temperature over 30 minutes for four responses. Restrict remote session passes the 60 degree hard limit at minute ${crossHard} and reaches ${Math.round(peak)} degrees. Rapid discharge stays cool but runs at ${dischargePct} percent of rated power. Revert to schedule and local safe mode both settle near 28 degrees.`}>
        {[20, 30, 40, 50, 60, 70].map((c) => (
          <g key={c}>
            <line className="rc-grid" x1={L} x2={W - R} y1={y(c)} y2={y(c)} />
            <text className="rc-axis" x={L - 10} y={y(c) + 4} textAnchor="end">{c}°</text>
          </g>
        ))}
        {[0, 5, 10, 15, 20, 25, 30].map((m) => (
          <text key={m} className="rc-axis" x={x(m)} y={H - B + 22} textAnchor="middle">{m === 0 ? "Alert" : `+${m} min`}</text>
        ))}
        <rect className="rc-danger" x={L} y={y(Y1)} width={W - L - R} height={y(60) - y(Y1)} />
        <line className="rc-limit" x1={L} x2={W - R} y1={y(45)} y2={y(45)} />
        <line className="rc-limit hard" x1={L} x2={W - R} y1={y(60)} y2={y(60)} />
        <text className="rc-limit-label" x={L + 8} y={y(45) - 7}>Rack limit 45 °C</text>
        <text className="rc-limit-label" x={L + 8} y={y(60) - 7}>Hard limit 60 °C</text>

        {rs.map((r) => (
          <path key={r.key} className={`rc-line ${STYLE[r.key].cls}`} d={path(r.temp)} strokeDasharray={STYLE[r.key].dash} />
        ))}
        <g className="rc-off">
          <path d={`M${x(clipMinute)},${y(Y1) + 2} l-6,9 h12 z`} />
          <text x={x(clipMinute) + 12} y={y(Y1) + 12}>{Math.round(peak)} °C by +30 min</text>
        </g>

        {/* Direct labels at line ends */}
        <g className="rc-end">
          <text x={x(clipMinute) + 12} y={y(Y1) + 32} className="unsafe">{SHORT.restrict}</text>
          <text x={x(clipMinute) + 12} y={y(Y1) + 50} className="sub">Unsafe: breaks every limit</text>
          <text x={W - R + 14} y={y(discharge.temp[MIN]) - 4} className="unsafe">{SHORT.discharge}</text>
          <text x={W - R + 14} y={y(discharge.temp[MIN]) + 14} className="sub">Unsafe: {dischargePct} % of rated power</text>
          <text x={W - R + 14} y={y(28.5) - 4} className="stable">{SHORT.revert} and</text>
          <text x={W - R + 14} y={y(28.5) + 14} className="stable">{SHORT.safemode.toLowerCase()}</text>
          <text x={W - R + 14} y={y(28.5) + 32} className="sub">Stable: back inside limits</text>
        </g>

        {hover !== null && (
          <g className="rc-hover" pointerEvents="none">
            <line x1={x(hover)} x2={x(hover)} y1={T} y2={H - B} />
            {rs.map((r) => r.temp[hover] < Y1 && (
              <circle key={r.key} cx={x(hover)} cy={y(r.temp[hover])} r={4.5} className={STYLE[r.key].cls} />
            ))}
          </g>
        )}
        <rect x={L} y={T} width={W - L - R} height={H - T - B} fill="transparent"
          onPointerMove={onMove} onPointerDown={onMove} onPointerLeave={() => setHover(null)} />
      </svg>
      {hover !== null && (
        <div className="rc-tip" role="status"
          style={{ left: `${(x(hover) / W) * 100}%`, transform: hover > 18 ? "translateX(calc(-100% - 12px))" : undefined }}>
          <b>{hover === 0 ? "At the alert" : `+${hover} min`}</b>
          {[...rs].sort((a, b) => b.temp[hover] - a.temp[hover]).map((r) => (
            <span key={r.key}><i className={STYLE[r.key].cls} />{SHORT[r.key]} <em>{r.temp[hover].toFixed(1)} °C</em></span>
          ))}
        </div>
      )}
    </div>
  );
}
