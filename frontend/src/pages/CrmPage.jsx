import React, { useCallback, useEffect, useState } from "react";
import { api } from "../services/api";
import { DataTable, ErrorNote, Panel } from "../components/ui";
import { Input, money, when } from "../components/FormRow";

const revenue = (r) => Object.entries(r || {}).map(([cur, v]) => money(v, cur)).join(" + ") || "—";

// CRM: one customer view across channels (built from channel orders).
export default function CrmPage({ role, page, extra }) {
  const [q, setQ] = useState("");
  const [rows, setRows] = useState([]);
  const [detail, setDetail] = useState(null);
  const [error, setError] = useState(null);

  const load = useCallback(() => api.customers(q || undefined).then((r) => setRows(r.customers)).catch((e) => setError(e.message)), [q]);
  useEffect(() => { if (page === "customers") load(); }, [load, page]);

  const [tags, setTags] = useState("");
  const saveTags = async () => {
    try {
      await api.saveCustomerProfile(detail.key, { tags: tags.split(",").map((t) => t.trim()).filter(Boolean), note: detail.note || null });
      setDetail(await api.customer(detail.key));
    } catch (e) {
      setError(e.message);
    }
  };

  const open = async (key) => {
    try {
      const d = await api.customer(key);
      setTags((d.tags || []).join(", "));
      setDetail(d);
    } catch (e) {
      setError(e.message);
    }
  };

  const erase = async () => {
    if (!window.confirm(`Erase ${detail.name || detail.key} everywhere? This cannot be undone.`)) return;
    try {
      await api.eraseCustomer(detail.key);
      setDetail(null);
      load();
    } catch (e) {
      setError(e.message);
    }
  };

  if (page !== "customers") return extra || null;
  return (
    <main className="flex-1 px-8 py-6 space-y-6" data-testid="crm-page">
      <ErrorNote error={error} />
      <div className="grid grid-cols-1 xl:grid-cols-12 gap-6">
        <Panel title="Customers" subtitle="Matched across channels by e-mail, otherwise by the channel's customer id. Amazon buyers stay private."
          className="xl:col-span-7" testId="crm-customers">
          <div className="mb-3 max-w-xs"><Input testId="crm-search" value={q} onChange={setQ} placeholder="Search name or e-mail" /></div>
          <DataTable testId="crm-table" csv="customers" rows={rows.map((r) => ({ ...r, id: r.key }))} empty="No customers yet. They appear when channels sync orders."
            columns={[
              { key: "name", label: "Customer", render: (r) => (role === "auditor" ? (r.name || r.key)
                : <button className="text-indigo-300 hover:underline" data-testid={`crm-open-${r.key}`} onClick={() => open(r.key)}>{r.name || r.key}</button>) },
              { key: "email", label: "E-mail" },
              { key: "orders", label: "Orders", right: true },
              { key: "revenue", label: "Revenue", right: true, render: (r) => revenue(r.revenue) },
              { key: "channels", label: "Channels", right: true, render: (r) => r.channels.length },
              { key: "last_order_at", label: "Last order", render: (r) => when(r.last_order_at) },
            ]} />
        </Panel>
        <Panel title={detail ? (detail.name || detail.key) : "Customer"} className="xl:col-span-5" testId="crm-detail">
          {!detail && <div className="text-xs text-slate-400">Pick a customer to see orders and service cases.</div>}
          {detail && (
            <div className="space-y-3 text-xs">
              <div className="text-slate-300">{detail.email || "no e-mail"} · {detail.countries.join(", ") || "—"} · {detail.orders} orders · {revenue(detail.revenue)}</div>
              {detail.segment && (
                <div className="grid grid-cols-2 gap-2" data-testid="crm-insights">
                  <div className="bg-slate-950 rounded p-2"><div className="text-[10px] text-slate-400">Segment · RFM</div>{detail.segment} · {detail.rfm?.code}</div>
                  <div className="bg-slate-950 rounded p-2"><div className="text-[10px] text-slate-400">Churn risk</div>{detail.churn_risk}
                    {detail.next_order_expected ? ` · next order ~${detail.next_order_expected}` : ""}</div>
                  <div className="bg-slate-950 rounded p-2"><div className="text-[10px] text-slate-400">Expected value, 12 months</div>{money(detail.clv_12m)}</div>
                  <div className="bg-slate-950 rounded p-2"><div className="text-[10px] text-slate-400">Average order</div>{money(detail.average_order_value)}</div>
                  <div className="col-span-2 text-slate-400">{detail.advice}</div>
                </div>
              )}
              {role !== "auditor" && (
                <div className="flex gap-2 items-end">
                  <div className="flex-1"><Input testId="crm-tags" value={tags} onChange={setTags} placeholder="tags, comma separated" /></div>
                  <button className="text-indigo-300" data-testid="crm-tags-save" onClick={saveTags}>Save tags</button>
                </div>
              )}
              {detail.timeline && (
                <ul className="space-y-1 border-t border-slate-800 pt-2" data-testid="crm-timeline">
                  {detail.timeline.slice(0, 30).map((e, i) => (
                    <li key={i} className="text-slate-300"><span className="text-slate-500">{when(e.at)}</span> · <span className="text-slate-400">{e.type}</span> · {e.text}</li>
                  ))}
                </ul>
              )}
              {!detail.timeline && (
                <ul className="space-y-1">
                  {detail.orders_list.map((o) => (
                    <li key={`${o.connection_id}:${o.external_id}`} className="text-slate-300">
                      {when(o.created_at)} · order {o.external_id} · {o.status} · {money(o.total, o.currency || "EUR")}
                    </li>
                  ))}
                </ul>
              )}
              {role === "admin" && (
                <button data-testid="crm-erase" onClick={erase} className="text-rose-300 hover:text-rose-200">Erase this customer (GDPR)</button>
              )}
            </div>
          )}
        </Panel>
      </div>
    </main>
  );
}
