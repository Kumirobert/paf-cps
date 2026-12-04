import { useState } from "react";
import v from "./validation_summary.json";

/** One square per labeled event in the held-out test data, grouped by kind. */
const ROWS: { key: keyof typeof v.by_kind; label: string; truth: "Attack" | "Fault" | "Benign" }[] = [
  { key: "command_abuse", label: "Command abuse", truth: "Attack" },
  { key: "stealth", label: "Stealthy manipulation", truth: "Attack" },
  { key: "subtle_command", label: "Subtle command", truth: "Attack" },
  { key: "cooling_failure", label: "Cooling failure", truth: "Fault" },
  { key: "grid_response", label: "Grid response", truth: "Benign" },
  { key: "maintenance", label: "Maintenance", truth: "Benign" },
  { key: "network_spike", label: "Network spike", truth: "Benign" },
];

export default function DetectionUnits() {
  const [active, setActive] = useState<string | null>(null);
  const caught = v.high.true_positive_events;
  const harmful = v.high.true_positive_events + v.high.missed_events;

  return (
    <div className="du">
      <ul className="du-legend" aria-label="Key">
        <li><i className="u case" />Case opened</li>
        <li><i className="u alert" />Alert only</li>
        <li><i className="u none" />Nothing raised</li>
      </ul>
      <div className="du-rows" role="table" aria-label="Detection results per event kind">
        {ROWS.map((r) => {
          const k = v.by_kind[r.key];
          const units = [
            ...Array(k.high).fill("case"),
            ...Array(k.medium - k.high).fill("alert"),
            ...Array(k.events - k.medium).fill("none"),
          ];
          const summary = `${k.events} events: ${k.high} opened a case, ${k.medium - k.high} alert only, ${k.events - k.medium} nothing raised`;
          return (
            <div key={r.key} role="row" tabIndex={0} className={`du-row${active === r.key ? " on" : ""}`}
              onMouseEnter={() => setActive(r.key)} onMouseLeave={() => setActive(null)}
              onFocus={() => setActive(r.key)} onBlur={() => setActive(null)}>
              <span role="rowheader" className="du-label">{r.label}</span>
              <span role="cell" className={`du-truth ${r.truth.toLowerCase()}`}>{r.truth}</span>
              <span role="cell" className="du-units" aria-label={summary}>
                {units.map((u, i) => <i key={i} className={`u ${u}`} />)}
              </span>
              <span role="cell" className="du-tip" aria-hidden={active !== r.key}>{summary}</span>
            </div>
          );
        })}
      </div>
      <p className="du-foot">
        At the threshold that opens a case, <b>{caught} of {harmful}</b> attacks and faults were caught, with{" "}
        <b>{v.high.false_alarms} false alarm</b> in {v.hours} operating hours. Grid responses and maintenance raise
        lower-severity alerts for a person to look at, but never open a case.
      </p>
    </div>
  );
}
