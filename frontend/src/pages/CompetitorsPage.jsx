import React, { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../services/api";
import { readText } from "../lib/files";
import { DataTable, ErrorNote, Panel } from "../components/ui";
import { Field, Input, buttonCls, ghostCls, money, when } from "../components/FormRow";

// Competitor prices: Amazon Buy Box via the SP-API (and demo channels), or prices you enter or import.
export default function CompetitorsPage({ role }) {
  const canWrite = role === "planner" || role === "admin";
  const [prices, setPrices] = useState([]);
  const [form, setForm] = useState({ sku: "", competitor: "", price: "" });
  const [error, setError] = useState(null);
  const [notice, setNotice] = useState(null);
  const file = useRef(null);

  const load = useCallback(() => api.competitorPrices().then((r) => setPrices(r.prices)).catch((e) => setError(e.message)), []);
  useEffect(() => { load(); }, [load]);

  const act = async (fn, msg) => {
    setError(null);
    try {
      const r = await fn();
      setNotice(typeof msg === "function" ? msg(r) : msg);
      load();
    } catch (e) {
      setError(e.message);
    }
  };
  const importFile = async (e) => {
    const f = e.target.files && e.target.files[0];
    e.target.value = "";
    if (f) act(async () => api.importCompetitorPrices(await readText(f)), (r) => `${r.saved} prices imported${r.errors.length ? `, ${r.errors.length} rows failed` : ""}.`);
  };

  return (
    <main className="flex-1 px-8 py-6 space-y-6" data-testid="competitors-page">
      <ErrorNote error={error} />
      {notice && <div className="text-xs text-emerald-200" data-testid="competitors-notice">{notice}</div>}
      <Panel title="Competitor prices" testId="competitors"
        subtitle="Used by price rules with the competitor strategy. Fetch the Amazon Buy Box from your seller account, or import a CSV (sku, competitor, price)."
        right={canWrite && (
          <div className="flex gap-2">
            <button className={buttonCls} data-testid="competitors-refresh" onClick={() => act(() => api.refreshCompetitorPrices(),
              (r) => `${r.fetched} prices fetched from channels${r.errors.length ? `, ${r.errors.length} channels failed` : ""}.`)}>Fetch from channels</button>
            <button className={ghostCls} data-testid="competitors-import" onClick={() => file.current && file.current.click()}>Import CSV</button>
            <input ref={file} type="file" accept=".csv,text/csv" className="hidden" data-testid="competitors-file" onChange={importFile} />
          </div>
        )}>
        {canWrite && (
          <div className="grid grid-cols-4 gap-2 mb-3 items-end">
            <Field label="SKU"><Input testId="competitor-sku" value={form.sku} onChange={(v) => setForm((f) => ({ ...f, sku: v }))} /></Field>
            <Field label="Competitor"><Input testId="competitor-name" value={form.competitor} onChange={(v) => setForm((f) => ({ ...f, competitor: v }))} /></Field>
            <Field label="Price"><Input testId="competitor-price" value={form.price} onChange={(v) => setForm((f) => ({ ...f, price: v }))} /></Field>
            <button className={ghostCls} data-testid="competitor-save" onClick={() => act(async () => {
              await api.saveCompetitorPrice({ sku: form.sku.trim(), competitor: form.competitor.trim(), price: Number(form.price) });
              setForm({ sku: "", competitor: "", price: "" });
            }, "Competitor price saved.")}>Add</button>
          </div>
        )}
        <DataTable testId="competitors-table" csv="competitor-prices" rows={prices} empty="No competitor prices yet."
          columns={[{ key: "sku", label: "SKU" }, { key: "competitor", label: "Competitor" },
            { key: "price", label: "Price", right: true, render: (p) => money(p.price, p.currency || "EUR") },
            { key: "source", label: "Source" }, { key: "seen_at", label: "Seen", render: (p) => when(p.seen_at) }]} />
      </Panel>
    </main>
  );
}
