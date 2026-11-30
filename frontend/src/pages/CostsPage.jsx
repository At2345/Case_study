import React, { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../services/api";
import { readText } from "../lib/files";
import { DataTable, ErrorNote, Panel } from "../components/ui";
import { Field, Input, buttonCls, ghostCls, money } from "../components/FormRow";

const parseTable = (text) => Object.fromEntries(text.split(",").map((p) => p.split("=").map((s) => s.trim())).filter((p) => p[0] && p[1] !== undefined)
  .map(([k, v]) => [k, Number(v)]));
const showTable = (t) => Object.entries(t || {}).map(([k, v]) => `${k}=${v}`).join(", ");

// Profit costs: shipping, packaging and payment fees (admin) and ad spend (CSV import).
export default function CostsPage({ role }) {
  const isAdmin = role === "admin";
  const canWrite = role === "planner" || isAdmin;
  const [m, setM] = useState(null);
  const [ads, setAds] = useState([]);
  const [warehouses, setWarehouses] = useState([]);
  const [error, setError] = useState(null);
  const [notice, setNotice] = useState(null);
  const file = useRef(null);

  const load = useCallback(async () => {
    try {
      const [c, w] = await Promise.all([api.profitCosts(), api.warehouses().catch(() => ({ warehouses: [] }))]);
      setM({ ...c.cost_model, countries: showTable(c.cost_model.shipping_by_country) });
      setAds(c.ad_spend);
      setWarehouses(w.warehouses);
    } catch (e) {
      setError(e.message);
    }
  }, []);
  useEffect(() => { load(); }, [load]);

  const save = async () => {
    setError(null);
    try {
      await api.saveProfitCosts({ shipping_per_order: Number(m.shipping_per_order), shipping_by_country: parseTable(m.countries),
        shipping_by_warehouse: m.shipping_by_warehouse, packaging_per_order: Number(m.packaging_per_order),
        payment_fee_pct: Number(m.payment_fee_pct), payment_fee_fixed: Number(m.payment_fee_fixed) });
      setNotice("Costs saved; margins now include them.");
      load();
    } catch (e) {
      setError(e.message);
    }
  };
  const importFile = async (e) => {
    const f = e.target.files && e.target.files[0];
    e.target.value = "";
    if (!f) return;
    try {
      const r = await api.importAdSpend(await readText(f));
      setNotice(`${r.imported} ad spend rows imported (${money(r.total)})${r.errors.length ? `, ${r.errors.length} rows failed (row ${r.errors[0].row}: ${r.errors[0].error})` : ""}.`);
      load();
    } catch (err) {
      setError(err.message);
    }
  };

  if (!m) return <main className="flex-1 px-8 py-6"><ErrorNote error={error} /></main>;
  const set = (k) => (v) => setM((x) => ({ ...x, [k]: v }));
  return (
    <main className="flex-1 px-8 py-6 space-y-6" data-testid="costs-page">
      <ErrorNote error={error} />
      {notice && <div className="text-xs text-emerald-200" data-testid="costs-notice">{notice}</div>}
      <Panel title="Fulfilment and payment costs" testId="costs-model"
        subtitle="Per order, split over its lines by revenue. Warehouse rates win over country rates, country over the default. Payment fees apply to own shops; marketplaces include them in their commission.">
        <div className="grid grid-cols-2 md:grid-cols-5 gap-2 text-xs">
          <Field label="Shipping per order"><Input testId="cost-shipping" value={m.shipping_per_order} onChange={set("shipping_per_order")} disabled={!isAdmin} /></Field>
          <div className="col-span-2"><Field label="Shipping by country (FR=7.5, CH=12)"><Input testId="cost-countries" value={m.countries} onChange={set("countries")} disabled={!isAdmin} /></Field></div>
          <Field label="Packaging per order"><Input testId="cost-packaging" value={m.packaging_per_order} onChange={set("packaging_per_order")} disabled={!isAdmin} /></Field>
          <Field label="Payment fee (0.015 = 1.5%)"><Input testId="cost-payment" value={m.payment_fee_pct} onChange={set("payment_fee_pct")} disabled={!isAdmin} /></Field>
          <Field label="Payment fee per order"><Input testId="cost-payment-fixed" value={m.payment_fee_fixed} onChange={set("payment_fee_fixed")} disabled={!isAdmin} /></Field>
          {warehouses.map((w) => (
            <Field key={w.id} label={`Shipping from ${w.name}`}>
              <Input value={m.shipping_by_warehouse[w.id] ?? ""} disabled={!isAdmin} placeholder="default"
                onChange={(v) => setM((x) => ({ ...x, shipping_by_warehouse: Object.fromEntries(Object.entries({ ...x.shipping_by_warehouse, [w.id]: v })
                  .filter(([, val]) => val !== "").map(([k, val]) => [k, Number(val)])) }))} />
            </Field>
          ))}
        </div>
        {isAdmin ? <button className={`${buttonCls} mt-3`} data-testid="costs-save" onClick={save}>Save costs</button>
          : <p className="text-xs text-slate-500 mt-2">Only admins change costs.</p>}
      </Panel>
      <Panel title="Advertising spend" testId="costs-ads"
        subtitle="Import a CSV with date, amount and optionally channel, sku, campaign. Spend with a SKU goes to that SKU; channel spend is split by revenue within the channel."
        right={canWrite && (
          <>
            <button className={ghostCls} data-testid="ads-import" onClick={() => file.current && file.current.click()}>Import CSV</button>
            <input ref={file} type="file" accept=".csv,text/csv" className="hidden" data-testid="ads-file" onChange={importFile} />
          </>
        )}>
        <DataTable testId="ads-table" csv="ad-spend" rows={ads} empty="No ad spend imported (last 90 days)."
          columns={[{ key: "date", label: "Date" }, { key: "campaign", label: "Campaign" }, { key: "sku", label: "SKU" },
            { key: "amount", label: "Amount", right: true, render: (a) => money(a.amount) },
            { key: "x", label: "", render: (a) => (canWrite ? <button className="text-rose-300 text-[11px]" onClick={async () => {
              try { await api.deleteAdSpend(a.id); load(); } catch (e) { setError(e.message); }
            }}>Delete</button> : null) }]} />
      </Panel>
    </main>
  );
}
