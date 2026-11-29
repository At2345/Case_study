import React, { useCallback, useEffect, useState } from "react";
import { api } from "../services/api";
import { DataTable, ErrorNote, Panel } from "../components/ui";
import { Input, money, when } from "../components/FormRow";

const RISK = { high: "text-rose-300", medium: "text-amber-300", low: "text-emerald-300" };
const pct = (v) => (v === null || v === undefined ? "—" : `${Math.round(v * 100)}%`);

// CRM segments: RFM grid (recency, frequency, monetary), expected 12-month value and churn risk per customer.
export default function SegmentsPage({ onOpenCustomer }) {
  const [summary, setSummary] = useState(null);
  const [segment, setSegment] = useState("");
  const [q, setQ] = useState("");
  const [rows, setRows] = useState([]);
  const [error, setError] = useState(null);

  useEffect(() => { api.customerSegments().then(setSummary).catch((e) => setError(e.message)); }, []);
  const load = useCallback(() => api.scoredCustomers({ segment: segment || undefined, q: q || undefined })
    .then((r) => setRows(r.customers)).catch((e) => setError(e.message)), [segment, q]);
  useEffect(() => { load(); }, [load]);

  return (
    <main className="flex-1 px-8 py-6 space-y-6" data-testid="segments-page">
      <ErrorNote error={error} />
      {summary && (
        <div className="grid grid-cols-2 md:grid-cols-3 gap-3" data-testid="segments-kpis">
          {[["Customers", summary.customers.toLocaleString("en-GB")], ["Repeat customers", pct(summary.repeat_rate)],
            ["Expected value, next 12 months", money(summary.clv_12m)]].map(([l, v]) => (
            <div key={l} className="bg-slate-900 border border-slate-800 rounded-lg p-3"><div className="text-[11px] text-slate-400">{l}</div><div className="text-lg">{v}</div></div>
          ))}
        </div>
      )}
      <Panel title="Segments" subtitle="RFM: customers ranked 1-5 on how recently, how often and how much they buy. Click a segment to list its customers."
        testId="segments-table-panel">
        <DataTable testId="segments-table" csv="segments" rows={(summary?.segments || []).map((s) => ({ ...s, id: s.segment }))} empty="No customers yet."
          columns={[
            { key: "segment", label: "Segment", render: (s) => (
              <button className={`hover:underline ${segment === s.segment ? "text-white font-semibold" : "text-indigo-300"}`} data-testid={`segment-${s.segment}`}
                onClick={() => setSegment(segment === s.segment ? "" : s.segment)}>{s.segment}</button>) },
            { key: "customers", label: "Customers", right: true },
            { key: "revenue_share", label: "Share of revenue", right: true, render: (s) => pct(s.revenue_share) },
            { key: "clv_12m", label: "Expected 12 m", right: true, render: (s) => money(s.clv_12m) },
            { key: "high_churn_risk", label: "High churn risk", right: true },
            { key: "advice", label: "What to do" },
          ]} />
      </Panel>
      <Panel title={segment ? `Customers · ${segment}` : "Customers by expected value"} testId="segments-customers"
        right={<div className="w-56"><Input testId="segments-search" value={q} onChange={setQ} placeholder="Search name or e-mail" /></div>}>
        <DataTable testId="segments-customers-table" csv={segment ? `customers-${segment}` : "customers-scored"} rows={rows.map((r) => ({ ...r, id: r.key }))}
          empty="No customers."
          columns={[
            { key: "name", label: "Customer", render: (r) => (onOpenCustomer
              ? <button className="text-indigo-300 hover:underline" onClick={() => onOpenCustomer(r.key)}>{r.name || r.key}</button> : r.name || r.key) },
            { key: "email", label: "E-mail" },
            { key: "segment", label: "Segment" },
            { key: "rfm", label: "R F M", render: (r) => r.rfm.code.split("").join(" ") },
            { key: "orders", label: "Orders", right: true },
            { key: "monetary", label: "Revenue", right: true, render: (r) => money(r.monetary) },
            { key: "clv_12m", label: "Expected 12 m", right: true, render: (r) => money(r.clv_12m) },
            { key: "churn_risk", label: "Churn risk", render: (r) => <span className={RISK[r.churn_risk]}>{r.churn_risk}</span> },
            { key: "last_order_at", label: "Last order", render: (r) => when(r.last_order_at) },
            { key: "tags", label: "Tags", render: (r) => (r.tags || []).join(", ") },
          ]} />
      </Panel>
    </main>
  );
}
