import React, { useCallback, useEffect, useState } from "react";
import { api } from "../services/api";
import { DataTable, ErrorNote, Panel } from "../components/ui";
import { Field, Input, buttonCls, ghostCls, money, num, when } from "../components/FormRow";

const pct = (v) => (v === null || v === undefined ? "—" : `${Math.round(v * 1000) / 10}%`);
const OPEN = ["sent", "acknowledged", "shipped", "partially_received"];

// Purchasing: reorder suggestions, purchase orders (draft → send by EDI or manually → receive), supplier scorecards.
export default function PurchasingPage({ page, role }) {
  const canWrite = role === "planner" || role === "admin";
  const [data, setData] = useState({ settings: null, suggestions: [] });
  const [pos, setPos] = useState([]);
  const [cards, setCards] = useState([]);
  const [suppliers, setSuppliers] = useState([]);
  const [status, setStatus] = useState("");
  const [draft, setDraft] = useState(null);
  const [error, setError] = useState(null);
  const [notice, setNotice] = useState(null);

  const load = useCallback(async () => {
    try {
      if (page === "reorder") setData(await api.reorder());
      if (page === "orders") {
        const [p, s] = await Promise.all([api.purchaseOrders(status || undefined), api.suppliers()]);
        setPos(p.purchase_orders);
        setSuppliers(s.suppliers);
      }
      if (page === "suppliers") setCards((await api.supplierScorecards()).suppliers);
    } catch (e) {
      setError(e.message);
    }
  }, [page, status]);
  useEffect(() => { load(); }, [load]);

  const act = async (fn, msg) => {
    setError(null);
    try {
      const r = await fn();
      setNotice(typeof msg === "function" ? msg(r) : msg);
      await load();
    } catch (e) {
      setError(e.message);
    }
  };

  const notes = (
    <>
      <ErrorNote error={error} />
      {notice && <div className="text-xs text-emerald-200" data-testid="purchasing-notice">{notice}</div>}
    </>
  );

  if (page === "suppliers") {
    return (
      <main className="flex-1 px-8 py-6 space-y-6" data-testid="purchasing-page">
        {notes}
        <Panel title="Supplier scorecards" subtitle="From sent and received purchase orders: on-time against the promised lead time, fill rate, EDI acknowledgements." testId="purchasing-scorecards">
          <DataTable testId="purchasing-scorecards-table" csv="supplier-scorecards" rows={cards.map((c) => ({ ...c, id: c.supplier_id }))} empty="No suppliers yet (add them in ERP)."
            columns={[
              { key: "name", label: "Supplier" },
              { key: "purchase_orders", label: "POs", right: true },
              { key: "on_time_rate", label: "On time", right: true, render: (c) => pct(c.on_time_rate) },
              { key: "avg_lead_days", label: "Lead (actual / promised)", right: true, render: (c) => `${c.avg_lead_days ?? "—"} / ${c.promised_lead_days} d` },
              { key: "fill_rate", label: "Fill rate", right: true, render: (c) => pct(c.fill_rate) },
              { key: "ack_rate", label: "EDI acks", right: true, render: (c) => pct(c.ack_rate) },
              { key: "open_value", label: "Open value", right: true, render: (c) => money(c.open_value) },
            ]} />
        </Panel>
      </main>
    );
  }

  if (page === "orders") {
    const supplier = draft && suppliers.find((s) => s.id === draft.supplier_id);
    return (
      <main className="flex-1 px-8 py-6 space-y-6" data-testid="purchasing-page">
        {notes}
        <Panel title="Purchase orders" subtitle="Suppliers with an EDI connection receive an 850; others are marked sent for e-mail or portal ordering."
          testId="purchasing-orders"
          right={(
            <div className="flex gap-2 items-center">
              <select data-testid="purchasing-status" value={status} onChange={(e) => setStatus(e.target.value)}
                className="bg-slate-950 border border-slate-700 rounded px-2 py-1 text-xs">
                <option value="">All</option>
                {["draft", ...OPEN, "received", "cancelled", "rejected"].map((s) => <option key={s} value={s}>{s.replace("_", " ")}</option>)}
              </select>
              {canWrite && <button className={buttonCls} data-testid="purchasing-new" onClick={() => setDraft({ supplier_id: suppliers[0]?.id || "", sku: "", quantity: "" })}>New PO</button>}
            </div>
          )}>
          {draft && (
            <div className="grid grid-cols-2 md:grid-cols-4 gap-2 mb-4 bg-slate-950 border border-slate-800 rounded-lg p-3" data-testid="purchasing-form">
              <Field label="Supplier">
                <select data-testid="purchasing-supplier" value={draft.supplier_id} onChange={(e) => setDraft((d) => ({ ...d, supplier_id: e.target.value }))}
                  className="w-full bg-slate-950 border border-slate-700 rounded px-2 py-1 text-xs">
                  {suppliers.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
                </select>
              </Field>
              <Field label="SKU"><Input testId="purchasing-sku" value={draft.sku} onChange={(v) => setDraft((d) => ({ ...d, sku: v }))} /></Field>
              <Field label="Quantity"><Input testId="purchasing-qty" value={draft.quantity} onChange={(v) => setDraft((d) => ({ ...d, quantity: v }))} /></Field>
              <div className="flex items-end gap-2">
                <button className={buttonCls} data-testid="purchasing-create" disabled={!draft.supplier_id}
                  onClick={() => act(async () => {
                    await api.createPurchaseOrder({ supplier_id: draft.supplier_id, lines: [{ sku: draft.sku.trim(), quantity: num(draft.quantity) }] });
                    setDraft(null);
                  }, "Draft purchase order created.")}>Create draft</button>
                <button className="text-xs text-slate-400" onClick={() => setDraft(null)}>Cancel</button>
              </div>
              {supplier && <div className="col-span-full text-[11px] text-slate-400">Lead time {supplier.lead_time_days} days · {supplier.edi_connection_id ? "sent by EDI" : "sent manually"}</div>}
            </div>
          )}
          <DataTable testId="purchasing-orders-table" csv="purchase-orders" rows={pos} empty="No purchase orders."
            columns={[
              { key: "number", label: "PO" },
              { key: "supplier_name", label: "Supplier" },
              { key: "lines", label: "Lines", render: (p) => p.lines.map((l) => `${l.sku} ${l.received || 0}/${l.quantity}`).join(", ") },
              { key: "total", label: "Total", right: true, render: (p) => money(p.total, p.currency) },
              { key: "status", label: "Status", render: (p) => `${p.status.replace("_", " ")}${p.source === "reorder" ? " · from reorder" : ""}` },
              { key: "created_at", label: "Created", render: (p) => when(p.created_at) },
              { key: "x", label: "", render: (p) => (!canWrite ? null : (
                <div className="flex gap-2 justify-end">
                  {p.status === "draft" && <button className={ghostCls} data-testid={`purchasing-send-${p.id}`} onClick={() => act(() => api.sendPurchaseOrder(p.id), `${p.number} sent.`)}>Send</button>}
                  {OPEN.includes(p.status) && <button className={ghostCls} data-testid={`purchasing-receive-${p.id}`}
                    onClick={() => act(() => api.receivePurchaseOrder(p.id, { lines: p.lines.filter((l) => l.quantity > (l.received || 0))
                      .map((l) => ({ sku: l.sku, quantity: l.quantity - (l.received || 0) })) }), `${p.number} received in full.`)}>Receive all</button>}
                  {["draft", "sent", "acknowledged"].includes(p.status) && <button className="text-rose-300 text-[11px]" data-testid={`purchasing-cancel-${p.id}`}
                    onClick={() => act(() => api.cancelPurchaseOrder(p.id), `${p.number} cancelled.`)}>Cancel</button>}
                </div>
              )) },
            ]} />
        </Panel>
      </main>
    );
  }

  const cfg = data.settings;
  const due = data.suggestions.filter((r) => r.suggested_quantity > 0);
  return (
    <main className="flex-1 px-8 py-6 space-y-6" data-testid="purchasing-page">
      {notes}
      <Panel title="Reorder suggestions"
        subtitle={cfg ? `Sales of the last ${cfg.window_days} days × (lead time + ${cfg.safety_days} safety + ${cfg.cover_days} cover days) − stock − open POs. Stock: ${cfg.stock_mode === "pooled" ? "one pool mirrored to channels" : "channels added up"}.` : ""}
        testId="purchasing-reorder"
        right={canWrite && due.length > 0 && (
          <button className={buttonCls} data-testid="purchasing-draft-all" onClick={() => act(() => api.reorderPurchaseOrders(),
            (r) => `${r.purchase_orders.length} draft purchase order${r.purchase_orders.length === 1 ? "" : "s"} created. Review and send them under Purchase orders.`)}>
            Draft POs for {due.length} SKU{due.length === 1 ? "" : "s"}</button>
        )}>
        {cfg && canWrite && (
          <div className="flex flex-wrap gap-3 items-end mb-4 text-xs" data-testid="purchasing-settings">
            {[["safety_days", "Safety days"], ["cover_days", "Cover days"], ["window_days", "Sales window"]].map(([k, l]) => (
              <Field key={k} label={l}>
                <input aria-label={l} data-testid={`purchasing-${k}`} defaultValue={cfg[k]} className="w-20 bg-slate-950 border border-slate-700 rounded px-1 text-right"
                  onBlur={(e) => Number(e.target.value) !== cfg[k] && act(() => api.saveReorderSettings({ [k]: Number(e.target.value) }), "Settings saved.")} />
              </Field>
            ))}
            <Field label="Demand">
              <select data-testid="purchasing-demand-source" value={cfg.demand_source || "forecast"}
                onChange={(e) => act(() => api.saveReorderSettings({ demand_source: e.target.value }), "Settings saved.")}
                className="bg-slate-950 border border-slate-700 rounded px-2 py-1 text-xs">
                <option value="forecast">Shop demand forecast</option><option value="history">Past sales (window)</option>
              </select>
            </Field>
            <Field label="Stock across channels">
              <select data-testid="purchasing-stock-mode" value={cfg.stock_mode} onChange={(e) => act(() => api.saveReorderSettings({ stock_mode: e.target.value }), "Settings saved.")}
                className="bg-slate-950 border border-slate-700 rounded px-2 py-1 text-xs">
                <option value="pooled">One pool (highest figure)</option><option value="separate">Separate stocks (sum)</option>
              </select>
            </Field>
          </div>
        )}
        <DataTable testId="purchasing-reorder-table" csv="reorder-suggestions" rows={data.suggestions.map((r) => ({ ...r, id: r.sku }))} empty="No items yet: add items in ERP."
          columns={[
            { key: "sku", label: "SKU", render: (r) => <span className={r.urgent ? "text-rose-300" : ""}>{r.sku}</span> },
            { key: "supplier_name", label: "Supplier", render: (r) => r.supplier_name || <span className="text-slate-500">{r.note}</span> },
            { key: "daily_velocity", label: "Sold / day", right: true },
            { key: "on_hand", label: "Stock", right: true },
            { key: "on_order", label: "On order", right: true },
            { key: "days_of_cover", label: "Cover (days)", right: true, render: (r) => (r.days_of_cover ?? "—") },
            { key: "lead_time_days", label: "Lead", right: true, render: (r) => (r.lead_time_days ?? "—") },
            { key: "demand", label: "Based on", render: (r) => (r.demand === "forecast" ? "forecast" : "past sales") },
            { key: "suggested_quantity", label: "Order", right: true, render: (r) => <b>{r.suggested_quantity}</b> },
          ]} />
      </Panel>
    </main>
  );
}
