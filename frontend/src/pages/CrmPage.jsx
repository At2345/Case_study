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

  const open = async (key) => {
    try {
      setDetail(await api.customer(key));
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
              <ul className="space-y-1">
                {detail.orders_list.map((o) => (
                  <li key={`${o.connection_id}:${o.external_id}`} className="text-slate-300">
                    {when(o.created_at)} · order {o.external_id} · {o.status} · {money(o.total, o.currency || "EUR")}
                  </li>
                ))}
              </ul>
              {detail.cases && detail.cases.length > 0 && <div className="text-slate-400">{detail.cases.length} service case(s)</div>}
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
