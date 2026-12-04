import { fmtTime } from "../api";
import { Head, Loading, Tag, useLoad } from "../components/ui";

export default function Audit() {
  const chain = useLoad<any>("/audit/verify");
  const { data, error } = useLoad<any[]>("/audit?limit=200");
  return (
    <>
      <Head title="Evidence & audit" sub="Append-only log. Each entry includes the hash of the one before it, so any edit breaks the chain from that point on.">
        {chain.data && (chain.data.intact
          ? <Tag kind="ok">chain intact · {chain.data.entries_checked} entries verified</Tag>
          : <Tag kind="bad">chain broken at entry {chain.data.first_bad_entry}</Tag>)}
      </Head>
      <div className="card table-wrap">
        {!data ? <Loading error={error} /> : (
          <table>
            <thead><tr><th>#</th><th>When</th><th>Actor</th><th>Action</th><th>Entity</th><th>Detail</th><th>Entry hash</th></tr></thead>
            <tbody>
              {data.map((e) => (
                <tr key={e.audit_id}>
                  <td className="mono">{e.audit_id}</td>
                  <td className="mono">{fmtTime(e.created_at)}</td>
                  <td>{e.actor}</td>
                  <td className="mono">{e.action}</td>
                  <td className="note mono">{e.entity_type}<br />{String(e.entity_id).slice(0, 13)}</td>
                  <td className="note mono" style={{ maxWidth: 360, wordBreak: "break-word" }}>{JSON.stringify(e.payload).slice(0, 220)}</td>
                  <td className="mono note">{e.entry_hash.slice(0, 12)}…<br />prev {e.prev_hash.slice(0, 8)}…</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </>
  );
}
