import { fmtTime } from "../api";
import { Head, Loading, STATUS_LABEL, Sev, Tag, useLoad } from "../components/ui";

export default function Cases({ notes, onRead }: { notes: any[]; onRead: () => void }) {
  const { data, error } = useLoad<any[]>("/cases");
  const unread = notes.filter((n) => !n.read_at);
  return (
    <>
      <Head title="Cases" sub="Investigations opened from high and critical alerts. Who owns each one, and what is still outstanding." />
      {unread.length > 0 && (
        <div className="card" style={{ marginBottom: 14 }}>
          <div className="spread">
            <h2 style={{ margin: 0 }}>Notifications ({unread.length})</h2>
            <button onClick={onRead}>Mark all read</button>
          </div>
          <ul className="timeline" style={{ marginTop: 8 }}>
            {unread.slice(0, 6).map((n) => (
              <li key={n.notification_id}>
                <div className="t">{fmtTime(n.created_at)}</div>
                {n.entity_type === "case" ? <a href={`#/cases/${n.entity_id}`}>{n.message}</a> : n.message}
              </li>
            ))}
          </ul>
        </div>
      )}
      <div className="card table-wrap">
        {!data ? <Loading error={error} /> : (
          <table>
            <thead><tr><th>Priority</th><th>Case</th><th>Operator</th><th>Status</th><th>Owner</th><th>Open tasks</th><th>Opened</th></tr></thead>
            <tbody>
              {data.map((c) => (
                <tr key={c.case_id} className="click" onClick={() => (window.location.hash = `#/cases/${c.case_id}`)}>
                  <td><Sev s={c.priority} /></td>
                  <td>{c.title}{c.reopen_count > 0 && <div className="note">reopened {c.reopen_count}×</div>}</td>
                  <td className="muted">{c.company_name.replace(" (synthetic)", "")}</td>
                  <td><Tag kind={c.status === "closed" ? "ok" : c.status === "awaiting_decision" ? "warn" : "neutral"}>{STATUS_LABEL[c.status]}</Tag></td>
                  <td>{c.assignee || <span className="muted">unassigned</span>}</td>
                  <td className="num">{c.open_tasks}</td>
                  <td className="mono">{fmtTime(c.created_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        {data && !data.length && <div className="empty">No cases.</div>}
      </div>
    </>
  );
}
