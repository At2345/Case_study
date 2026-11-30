import React, { useCallback, useEffect, useState } from "react";
import { api } from "../services/api";
import { DataTable, ErrorNote, Panel } from "../components/ui";
import { Field, Input, buttonCls, ghostCls } from "../components/FormRow";

const pct = (v) => (v === null || v === undefined ? "—" : `${Math.round(v * 100)}%`);
const METHOD = { moving_average: "moving average", ses: "exp. smoothing", holt: "trend (Holt)", seasonal_naive: "seasonal" };
const methodLabel = (m) => (m ? METHOD[m] || m : "—");

// History bars (grey) and forecast bars (indigo; amber in promotion weeks).
export function Spark({ history, forecast, promotions = [], width = 160, height = 28 }) {
  const all = [...history, ...forecast];
  const max = Math.max(1, ...all);
  const w = width / Math.max(all.length, 1);
  return (
    <svg width={width} height={height} role="img" aria-label="history and forecast">
      {all.map((v, i) => {
        const h = Math.max(1, (v / max) * (height - 2));
        const future = i >= history.length;
        const promo = future && (promotions[i - history.length] || []).length > 0;
        return <rect key={i} x={i * w} y={height - h} width={Math.max(w - 1, 1)} height={h}
          className={promo ? "fill-amber-400" : future ? "fill-indigo-400" : "fill-slate-600"} />;
      })}
    </svg>
  );
}

const EMPTY_PROMO = { name: "", start: "", end: "", uplift_pct: "0.2", price_discount_pct: "", skus: "", category: "" };

// Demand Planning for the shop: weekly forecast per SKU from channel orders, adjustments, promotions.
export default function DemandPage({ page, role }) {
  const canWrite = role === "planner" || role === "admin";
  const [data, setData] = useState(null);
  const [promos, setPromos] = useState([]);
  const [q, setQ] = useState("");
  const [selected, setSelected] = useState(null);
  const [adjust, setAdjust] = useState({ pct: "", note: "" });
  const [promo, setPromo] = useState(null);
  const [error, setError] = useState(null);
  const [notice, setNotice] = useState(null);

  const load = useCallback(async () => {
    try {
      if (page === "demand") {
        const d = await api.forecast();
        setData(d);
        setSelected((s) => (s ? d.rows.find((r) => r.sku === s.sku) || null : null));
      }
      if (page === "promotions") setPromos((await api.promotions()).promotions);
    } catch (e) {
      setError(e.message);
    }
  }, [page]);
  useEffect(() => { load(); }, [load]);

  const act = async (fn, msg) => {
    setError(null);
    try {
      await fn();
      setNotice(msg);
      await load();
    } catch (e) {
      setError(e.message);
    }
  };

  if (page === "promotions") {
    const save = () => act(async () => {
      await api.savePromotion({ name: promo.name, start: promo.start, end: promo.end, uplift_pct: Number(promo.uplift_pct),
        ...(promo.price_discount_pct ? { price_discount_pct: Number(promo.price_discount_pct) } : {}),
        skus: promo.skus.split(",").map((s) => s.trim()).filter(Boolean), ...(promo.category ? { category: promo.category } : {}) });
      setPromo(null);
    }, "Promotion saved; the forecast includes it.");
    return (
      <main className="flex-1 px-8 py-6 space-y-6" data-testid="demand-page">
        <ErrorNote error={error} />
        {notice && <div className="text-xs text-emerald-200" data-testid="demand-notice">{notice}</div>}
        <Panel title="Promotions and events" subtitle="Expected extra units while a promotion runs (0.3 = +30%). The forecast and reorder suggestions include them."
          testId="demand-promotions" right={canWrite && <button className={buttonCls} data-testid="promo-new" onClick={() => setPromo({ ...EMPTY_PROMO })}>New promotion</button>}>
          {promo && (
            <div className="grid grid-cols-2 md:grid-cols-6 gap-2 mb-4 bg-slate-950 border border-slate-800 rounded-lg p-3" data-testid="promo-form">
              <Field label="Name"><Input testId="promo-name" value={promo.name} onChange={(v) => setPromo((p) => ({ ...p, name: v }))} /></Field>
              <Field label="Start"><Input testId="promo-start" type="date" value={promo.start} onChange={(v) => setPromo((p) => ({ ...p, start: v }))} /></Field>
              <Field label="End"><Input testId="promo-end" type="date" value={promo.end} onChange={(v) => setPromo((p) => ({ ...p, end: v }))} /></Field>
              <Field label="Uplift (0.3 = +30%)"><Input testId="promo-uplift" value={promo.uplift_pct} onChange={(v) => setPromo((p) => ({ ...p, uplift_pct: v }))} /></Field>
              <Field label="Price discount (0.15 = −15%)"><Input testId="promo-discount" value={promo.price_discount_pct} onChange={(v) => setPromo((p) => ({ ...p, price_discount_pct: v }))} /></Field>
              <Field label="SKUs (comma)"><Input testId="promo-skus" value={promo.skus} onChange={(v) => setPromo((p) => ({ ...p, skus: v }))} /></Field>
              <Field label="or category"><Input testId="promo-category" value={promo.category} onChange={(v) => setPromo((p) => ({ ...p, category: v }))} /></Field>
              <div className="col-span-full flex gap-2">
                <button className={buttonCls} data-testid="promo-save" onClick={save}>Save</button>
                <button className="text-xs text-slate-400" onClick={() => setPromo(null)}>Cancel</button>
              </div>
            </div>
          )}
          <DataTable testId="promo-table" rows={promos} empty="No promotions planned."
            columns={[
              { key: "name", label: "Promotion" },
              { key: "start", label: "From" }, { key: "end", label: "To" },
              { key: "uplift_pct", label: "Uplift", right: true, render: (p) => `${p.uplift_pct > 0 ? "+" : ""}${Math.round(p.uplift_pct * 100)}%` },
              { key: "price_discount_pct", label: "Price", right: true, render: (p) => (p.price_discount_pct ? `−${Math.round(p.price_discount_pct * 100)}%` : "—") },
              { key: "scope", label: "Applies to", render: (p) => p.category || p.skus.join(", ") },
              { key: "channels", label: "Channels", render: (p) => (p.connection_ids.length ? `${p.connection_ids.length} channel(s)` : "all") },
              { key: "x", label: "", render: (p) => (canWrite ? <button className="text-rose-300 text-[11px]" data-testid={`promo-delete-${p.id}`}
                onClick={() => act(() => api.deletePromotion(p.id), "Promotion deleted.")}>Delete</button> : null) },
            ]} />
        </Panel>
      </main>
    );
  }

  const rows = (data?.rows || []).filter((r) => !q || r.sku.toLowerCase().includes(q.toLowerCase()) || r.name.toLowerCase().includes(q.toLowerCase()));
  return (
    <main className="flex-1 px-8 py-6 space-y-6" data-testid="demand-page">
      <ErrorNote error={error} />
      {notice && <div className="text-xs text-emerald-200" data-testid="demand-notice">{notice}</div>}
      {data && (
        <div className="grid grid-cols-2 md:grid-cols-4 gap-3" data-testid="demand-kpis">
          {[["SKUs forecast", data.rows.filter((r) => r.method).length], ["Forecast error (WAPE, 6-week backtest)", pct(data.accuracy)],
            ["Units next 4 weeks", Math.round(data.rows.reduce((a, r) => a + r.next_4w, 0)).toLocaleString("en-GB")],
            ["Units last 4 weeks", Math.round(data.rows.reduce((a, r) => a + r.last_4w, 0)).toLocaleString("en-GB")]].map(([l, v]) => (
            <div key={l} className="bg-slate-900 border border-slate-800 rounded-lg p-3"><div className="text-[11px] text-slate-400">{l}</div><div className="text-lg">{v}</div></div>
          ))}
        </div>
      )}
      {selected && (
        <Panel title={`${selected.sku} · ${selected.name}`} testId="demand-detail"
          subtitle={`${methodLabel(selected.method)} · backtest error ${pct(selected.wape)} · ${selected.history_weeks} weeks of history${selected.note ? ` · ${selected.note}` : ""}`}
          right={<button className="text-xs text-slate-400" onClick={() => setSelected(null)}>Close</button>}>
          <Spark history={selected.history} forecast={selected.forecast} promotions={selected.promotions} width={640} height={90} />
          <div className="text-[11px] text-slate-400 mt-1">Grey: last 26 weeks sold · indigo: next 13 weeks forecast · amber: weeks with a promotion</div>
          {Object.keys(selected.scores || {}).length > 0 && (
            <div className="text-[11px] text-slate-400 mt-2" data-testid="demand-scores">
              Methods tried: {Object.entries(selected.scores).map(([m, s]) => `${methodLabel(m)} ${pct(s)}`).join(" · ")}
            </div>
          )}
          {canWrite && (
            <div className="flex gap-2 items-end mt-3">
              <Field label="Adjustment (0.1 = +10%)"><Input testId="demand-adjust-pct" value={adjust.pct} onChange={(v) => setAdjust((a) => ({ ...a, pct: v }))}
                placeholder={selected.adjustment ? String(selected.adjustment.pct) : "0"} /></Field>
              <Field label="Why"><Input testId="demand-adjust-note" value={adjust.note} onChange={(v) => setAdjust((a) => ({ ...a, note: v }))} placeholder="listing in a magazine…" /></Field>
              <button className={ghostCls} data-testid="demand-adjust-save" onClick={() => act(async () => {
                await api.adjustForecast({ sku: selected.sku, pct: Number(adjust.pct || 0), note: adjust.note || undefined });
                setAdjust({ pct: "", note: "" });
              }, "Adjustment saved.")}>Save adjustment</button>
            </div>
          )}
        </Panel>
      )}
      <Panel title="Shop demand forecast" subtitle="Weekly units per SKU from all channels. Each SKU uses the method with the lowest error on the last 6 weeks."
        testId="demand-forecast" right={<div className="w-56"><Input testId="demand-search" placeholder="Search SKU or name" value={q} onChange={setQ} /></div>}>
        <DataTable testId="demand-table" csv="demand-forecast" rows={rows.map((r) => ({ ...r, id: r.sku }))} empty="No items yet."
          columns={[
            { key: "sku", label: "SKU", render: (r) => <button className="font-mono text-indigo-300 hover:underline" data-testid={`demand-open-${r.sku}`}
              onClick={() => { setSelected(r); setAdjust({ pct: "", note: "" }); }}>{r.sku}</button> },
            { key: "name", label: "Name" },
            { key: "chart", label: "26 weeks + 13 forecast", render: (r) => <Spark history={r.history} forecast={r.forecast} promotions={r.promotions} /> },
            { key: "method", label: "Method", render: (r) => <span title={r.note || ""}>{methodLabel(r.method)}</span> },
            { key: "wape", label: "Error", right: true, render: (r) => pct(r.wape) },
            { key: "last_4w", label: "Last 4 wk", right: true },
            { key: "next_4w", label: "Next 4 wk", right: true },
            { key: "next_13w", label: "Next 13 wk", right: true },
            { key: "adjustment", label: "Adj.", right: true, render: (r) => (r.adjustment ? `${r.adjustment.pct > 0 ? "+" : ""}${Math.round(r.adjustment.pct * 100)}%` : "") },
          ]} />
      </Panel>
    </main>
  );
}
