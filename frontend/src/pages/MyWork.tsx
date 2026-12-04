import type { ReactNode } from "react";
import type { Me } from "../main";
import { fmtTime } from "../api";
import { Head, Loading, STATUS_LABEL, Sev, useLoad } from "../components/ui";

function Queue({ title, hint, empty, children, count }: { title: string; hint: string; empty: string; children: ReactNode; count: number }) {
  return (
    <section className="card">
      <div className="spread"><h2 style={{ margin: 0 }}>{title}</h2><span className="mono">{count}</span></div>
      <p className="note" style={{ margin: "2px 0 8px" }}>{hint}</p>
      {count ? children : <div className="empty" style={{ textAlign: "left", padding: "8px 0" }}>{empty}</div>}
    </section>
  );
}

const op = (s: string) => s.replace(" (synthetic)", "");

export default function MyWork({ me }: { me: Me }) {
  const { data: w, error } = useLoad<any>("/my-work");
  if (!w) return <Loading error={error} />;
  const can = (p: string) => me.permissions.includes(p);
  const first = w.decisions_waiting[0] || w.my_cases[0] || w.unassigned_cases[0];

  return (
    <>
      <Head title="My work" sub={w.total ? `${w.total} item${w.total === 1 ? "" : "s"} for you, most urgent first in each list.` : "Nothing is waiting on you."} />
      {first && (
        <section className="attention" aria-label="Start here">
          <div style={{ flex: "1 1 420px" }}>
            <div className="row"><Sev s={first.priority} /><span className="meta">{op(first.company_name)}</span></div>
            <h2>{first.title}</h2>
            <p>{w.decisions_waiting[0] === first ? "Waiting for your decision." : w.my_cases[0] === first ? `Assigned to you, ${STATUS_LABEL[first.status].toLowerCase()}.` : "No owner yet."}</p>
          </div>
          <a className="go" href={`#/cases/${first.case_id}`}>Open the case</a>
        </section>
      )}
      <div className="grid g2">
        {can("decide") && (
          <Queue title="Decisions waiting on you" hint="Cases submitted for an approver. Only STABLE simulated responses can be approved." empty="No decisions waiting." count={w.decisions_waiting.length}>
            <table><tbody>{w.decisions_waiting.map((c: any) => (
              <tr key={c.case_id} className="click" onClick={() => (window.location.hash = `#/cases/${c.case_id}`)}>
                <td><Sev s={c.priority} /></td><td>{c.title}<div className="note">{op(c.company_name)}, submitted by {c.assignee || "unassigned"}</div></td>
              </tr>))}</tbody></table>
          </Queue>
        )}
        <Queue title="Cases assigned to you" hint="Open cases you own." empty="No cases assigned to you." count={w.my_cases.length}>
          <table><tbody>{w.my_cases.map((c: any) => (
            <tr key={c.case_id} className="click" onClick={() => (window.location.hash = `#/cases/${c.case_id}`)}>
              <td><Sev s={c.priority} /></td><td>{c.title}<div className="note">{op(c.company_name)}, {STATUS_LABEL[c.status].toLowerCase()}{Number(c.open_tasks) ? `, ${c.open_tasks} open task${Number(c.open_tasks) === 1 ? "" : "s"}` : ""}</div></td>
            </tr>))}</tbody></table>
        </Queue>
        <Queue title="Your tasks" hint="Tasks assigned to you inside cases." empty="No open tasks." count={w.my_tasks.length}>
          <table><tbody>{w.my_tasks.map((t: any) => (
            <tr key={t.task_id} className="click" onClick={() => (window.location.hash = `#/cases/${t.case_id}`)}>
              <td>{t.title}<div className="note">{t.case_title}</div></td>
            </tr>))}</tbody></table>
        </Queue>
        {can("case_work") && (
          <Queue title="Actions to verify" hint="Recorded actions without a passed verification yet." empty="Nothing to verify." count={w.actions_to_verify.length}>
            <table><tbody>{w.actions_to_verify.map((c: any) => (
              <tr key={c.case_id} className="click" onClick={() => (window.location.hash = `#/cases/${c.case_id}`)}>
                <td><Sev s={c.priority} /></td><td>{c.title}<div className="note">action at {fmtTime(c.performed_at)}</div></td>
              </tr>))}</tbody></table>
          </Queue>
        )}
        {can("case_work") && (
          <Queue title="Cases with no owner" hint="Pick one up by assigning it to yourself on the case page." empty="Every open case has an owner." count={w.unassigned_cases.length}>
            <table><tbody>{w.unassigned_cases.map((c: any) => (
              <tr key={c.case_id} className="click" onClick={() => (window.location.hash = `#/cases/${c.case_id}`)}>
                <td><Sev s={c.priority} /></td><td>{c.title}<div className="note">{op(c.company_name)}, opened {fmtTime(c.created_at)}</div></td>
              </tr>))}</tbody></table>
          </Queue>
        )}
        {can("review") && (
          <Queue title="Alerts waiting for review" hint="Medium and above, not yet confirmed or dismissed. Reviews train your operator's model." empty="No alerts waiting." count={w.alerts_to_review.length}>
            <table><tbody>{w.alerts_to_review.map((a: any) => (
              <tr key={a.anomaly_id} className="click" onClick={() => (window.location.hash = `#/alerts/${a.anomaly_id}`)}>
                <td><Sev s={a.severity} /></td><td>{a.asset_name}: {a.anomaly_type}<div className="note">{op(a.company_name)}, {fmtTime(a.window_start)}</div></td>
              </tr>))}</tbody></table>
          </Queue>
        )}
      </div>
    </>
  );
}
