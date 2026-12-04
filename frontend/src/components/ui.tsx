import { ReactNode, useCallback, useEffect, useState } from "react";
import { api } from "../api";

export function useLoad<T = any>(path: string | null, deps: unknown[] = []) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [tick, setTick] = useState(0);
  const reload = useCallback(() => setTick((t) => t + 1), []);
  useEffect(() => {
    if (!path) return;
    let live = true;
    api
      .get<T>(path)
      .then((d) => live && (setData(d), setError(null)))
      .catch((e) => live && setError(e.message));
    return () => {
      live = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [path, tick, ...deps]);
  return { data, error, reload };
}

export const Sev = ({ s }: { s: string }) => <span className={`badge sev-${s}`}>{s}</span>;
export const Result = ({ r }: { r: string }) => <span className={`badge res-${r}`}>{r}</span>;
export const Tag = ({ kind = "neutral", children }: { kind?: string; children: ReactNode }) => (
  <span className={`badge ${kind}`}>{children}</span>
);

export const Loading = ({ error }: { error?: string | null }) =>
  error ? <div className="err">{error}</div> : <div className="empty">Loading…</div>;

export function Head({ title, sub, children }: { title: ReactNode; sub?: ReactNode; children?: ReactNode }) {
  return (
    <div className="head">
      <div>
        <h1>{title}</h1>
        {sub && <p>{sub}</p>}
      </div>
      {children && <div className="row">{children}</div>}
    </div>
  );
}

export function Kpi({ label, value, sub }: { label: string; value: ReactNode; sub?: ReactNode }) {
  return (
    <div className="card kpi">
      <div className="l">{label}</div>
      <div className="v">{value}</div>
      {sub && <div className="s">{sub}</div>}
    </div>
  );
}

/** Runs an async action, shows its error, and reports success. */
export function useAction() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const run = async (fn: () => Promise<unknown>, after?: () => void) => {
    setBusy(true);
    setError(null);
    try {
      await fn();
      after?.();
    } catch (e: any) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  };
  return { busy, error, run, setError };
}

export const CLASS_LABEL: Record<string, string> = {
  CYBER_PHYSICAL: "Cyber-physical",
  PHYSICAL: "Physical",
  CYBER: "Cyber",
  DATA_QUALITY: "Data quality",
  BEHAVIORAL: "Behavioral",
};

export const STATUS_LABEL: Record<string, string> = {
  open: "Open",
  investigating: "Investigating",
  awaiting_decision: "Awaiting decision",
  decided: "Decided",
  action_recorded: "Action recorded",
  closed: "Closed",
};
