import React, { useCallback, useEffect, useState } from "react";
import { api } from "../services/api";
import { DataTable, ErrorNote, Panel } from "../components/ui";
import { Field, Input, buttonCls, ghostCls, money, when } from "../components/FormRow";
import { openPrint, slipsHtml } from "../lib/print";

const TONE = { new: "text-sky-300", on_hold: "text-rose-300", routed: "text-amber-300", shipped: "text-emerald-300", cancelled: "text-slate-500" };
const STATUSES = ["new", "on_hold", "routed", "shipped", "cancelled"];

// Orders & Fulfilment: one inbox for every channel, routing to warehouses and 3PLs.
export default function OrdersPage({ page, role }) {
  const canWrite = role === "planner" || role === "admin";
  const [status, setStatus] = useState("");
  const [orders, setOrders] = useState([]);
  const [warehouses, setWarehouses] = useState([]);
  const [routing, setRouting] = useState({ rules: [], default_warehouse_id: null, auto_route: false });
  const [names, setNames] = useState({});
  const [wh, setWh] = useState({ name: "", kind: "own", webhook_url: "" });
  const [ship, setShip] = useState({});
  const [picked, setPicked] = useState([]);
  const [error, setError] = useState(null);
  const [notice, setNotice] = useState(null);

  const load = useCallback(async () => {
    try {
      const [o, w, c] = await Promise.all([api.orderInbox(status || undefined), api.warehouses(),
        api.channelConnections().catch(() => ({ connections: [] }))]);
      setOrders(o.orders);
      setPicked((p) => p.filter((k) => o.orders.some((x) => x.key === k)));
      setWarehouses(w.warehouses);
      setRouting(w.routing);
      setNames(Object.fromEntries(c.connections.map((x) => [x.id, x.name])));
    } catch (e) {
      setError(e.message);
    }
  }, [status]);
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
  const whName = (id) => (warehouses.find((w) => w.id === id) || {}).name || "—";
  const toggle = (key) => setPicked((p) => (p.includes(key) ? p.filter((k) => k !== key) : [...p, key]));
  const batch = (action) => act(() => api.batchOrders(picked, action),
    (r) => `${r.done.length} orders ${action === "ship" ? "shipped" : action === "route" ? "routed" : action === "release" ? "released" : "cancelled"}`
      + `${r.errors.length ? `, ${r.errors.length} failed (${r.errors[0].error})` : ""}.`);
  const printSlips = async () => {
    try {
      const r = await api.packingSlips(picked);
      if (!openPrint(slipsHtml(r.slips))) setError("The browser blocked the print window; allow pop-ups for this site.");
    } catch (e) {
      setError(e.message);
    }
  };

  const setRule = (i, patch) => setRouting((r) => ({ ...r, rules: r.rules.map((x, j) => (j === i ? { ...x, ...patch } : x)) }));

  return (
    <main className="flex-1 px-8 py-6 space-y-6" data-testid="orders-page">
      <ErrorNote error={error} />
      {notice && <div className="text-xs text-emerald-200" data-testid="orders-notice">{notice}</div>}
      {page === "inbox" && (
        <Panel title="Order inbox" subtitle="Orders from every channel in one place." testId="orders-inbox"
          right={(
            <div className="flex gap-2 items-center">
              {canWrite && picked.length > 0 && (
                <span className="flex gap-1 items-center text-xs" data-testid="orders-batch">
                  <span className="text-slate-400">{picked.length} selected:</span>
                  <button className={ghostCls} data-testid="orders-batch-route" onClick={() => batch("route")}>Route</button>
                  <button className={ghostCls} data-testid="orders-batch-release" onClick={() => batch("release")}>Release</button>
                  <button className={ghostCls} data-testid="orders-batch-ship" onClick={() => batch("ship")}>Mark shipped</button>
                  <button className={ghostCls} data-testid="orders-batch-slips" onClick={printSlips}>Packing slips</button>
                </span>
              )}
              <select data-testid="orders-status" value={status} onChange={(e) => setStatus(e.target.value)}
                className="bg-slate-950 border border-slate-700 rounded px-2 py-1 text-xs">
                <option value="">All</option>{STATUSES.map((s) => <option key={s} value={s}>{s.replace("_", " ")}</option>)}
              </select>
            </div>
          )}>
          <DataTable testId="orders-table" csv="orders" rows={orders.map((o) => ({ ...o, id: o.key }))} empty="No orders. They appear when channels sync."
            columns={[
              ...(canWrite ? [{ key: "pick", label: "", render: (o) => (
                <input type="checkbox" aria-label={`Select order ${o.external_id}`} data-testid={`orders-select-${o.key}`}
                  checked={picked.includes(o.key)} onChange={() => toggle(o.key)} />) }] : []),
              { key: "created_at", label: "When", render: (o) => when(o.created_at) },
              { key: "external_id", label: "Order", render: (o) => `${names[o.connection_id] || "channel"} · ${o.external_id}` },
              { key: "customer_name", label: "Customer" },
              { key: "country", label: "Country" },
              { key: "total", label: "Total", right: true, render: (o) => money(o.total, o.currency || "EUR") },
              { key: "status", label: "Status", render: (o) => (
                <span className={TONE[o.status]} title={o.hold_reason || ""}>{o.status.replace("_", " ")}{o.warehouse_id ? ` · ${whName(o.warehouse_id)}` : ""}
                  {o.shipments > 1 ? ` (+${o.shipments - 1} more)` : ""}{o.tracking ? ` · ${o.carrier || ""} ${o.tracking}` : ""}
                  {o.hold_reason ? <span className="block text-[10px]">{o.hold_reason}</span> : null}</span>) },
              { key: "tags", label: "Tags", render: (o) => (o.tags || []).map((t) => <span key={t} className="mr-1 px-1 rounded bg-slate-800 text-[10px]">{t}</span>) },
              { key: "actions", label: "", render: (o) => (canWrite && o.status === "on_hold" ? (
                <button className={ghostCls} data-testid={`orders-release-${o.key}`}
                  onClick={() => act(() => api.releaseOrder(o.key), `Order ${o.external_id} released and routed.`)}>Release</button>
              ) : canWrite && (o.status === "new" || o.status === "routed") ? (
                <span className="flex gap-1 items-center">
                  {o.status === "new" && <button className={ghostCls} data-testid={`orders-route-${o.key}`}
                    onClick={() => act(() => api.routeOrder(o.key), (r) => (r.status === "on_hold" ? `Order ${o.external_id} held: ${r.hold_reason}.`
                      : `Order ${o.external_id} routed to ${whName(r.warehouse_id)}.`))}>Route</button>}
                  <input className="w-20 bg-slate-950 border border-slate-700 rounded px-1 text-[11px]" placeholder="tracking" aria-label="Tracking"
                    data-testid={`orders-tracking-${o.key}`} value={(ship[o.key] || {}).tracking || ""}
                    onChange={(e) => setShip((s) => ({ ...s, [o.key]: { ...(s[o.key] || {}), tracking: e.target.value } }))} />
                  <button className={ghostCls} data-testid={`orders-ship-${o.key}`}
                    onClick={() => act(() => api.shipOrder(o.key, { carrier: (ship[o.key] || {}).carrier || null, tracking: (ship[o.key] || {}).tracking || null }),
                      `Order ${o.external_id} shipped.`)}>Ship</button>
                  <button className="text-[11px] text-rose-300" data-testid={`orders-cancel-${o.key}`}
                    onClick={() => act(() => api.cancelOrder(o.key), `Order ${o.external_id} cancelled.`)}>Cancel</button>
                </span>) : null) },
            ]} />
        </Panel>
      )}

      {page === "routing" && (
        <div className="grid grid-cols-1 xl:grid-cols-12 gap-6">
          <Panel title="Warehouses & 3PLs" subtitle="A booking webhook (e.g. an n8n flow) books routed orders with a 3PL." className="xl:col-span-5" testId="orders-warehouses">
            <DataTable testId="orders-warehouses-table" rows={warehouses} empty="No warehouses yet."
              columns={[{ key: "name", label: "Name" }, { key: "kind", label: "Type" },
                { key: "webhook_url", label: "Booking", render: (w) => (w.webhook_url ? "webhook" : "manual") }]} />
            {canWrite && (
              <div className="grid grid-cols-2 gap-2 mt-3">
                <Field label="Name"><Input testId="orders-wh-name" value={wh.name} onChange={(v) => setWh((x) => ({ ...x, name: v }))} /></Field>
                <Field label="Type">
                  <select data-testid="orders-wh-kind" value={wh.kind} onChange={(e) => setWh((x) => ({ ...x, kind: e.target.value }))}
                    className="w-full bg-slate-950 border border-slate-700 rounded px-2 py-1 text-xs"><option value="own">own</option><option value="3pl">3PL</option></select>
                </Field>
                <div className="col-span-2"><Field label="Booking webhook (optional)">
                  <Input testId="orders-wh-webhook" value={wh.webhook_url} onChange={(v) => setWh((x) => ({ ...x, webhook_url: v }))} placeholder="https://…" /></Field></div>
                <button className={buttonCls} data-testid="orders-wh-save" onClick={() => act(async () => {
                  await api.saveWarehouse({ name: wh.name, kind: wh.kind, ...(wh.webhook_url ? { webhook_url: wh.webhook_url } : {}) });
                  setWh({ name: "", kind: "own", webhook_url: "" });
                }, "Warehouse saved.")}>Add warehouse</button>
              </div>
            )}
          </Panel>
          <Panel title="Routing rules" subtitle="Checked top to bottom; the first match wins." className="xl:col-span-7" testId="orders-routing">
            <div className="space-y-2 text-xs">
              {routing.rules.map((r, i) => (
                <div key={i} className="grid grid-cols-4 gap-2 items-end" data-testid={`orders-rule-${i}`}>
                  <Field label="Countries"><Input value={(r.countries || []).join(",")} disabled={role !== "admin"}
                    onChange={(v) => setRule(i, { countries: v.split(",").map((s) => s.trim()).filter(Boolean) })} placeholder="any" /></Field>
                  <Field label="SKU prefix"><Input value={r.sku_prefix || ""} disabled={role !== "admin"} onChange={(v) => setRule(i, { sku_prefix: v || null })} placeholder="any" /></Field>
                  <Field label="Warehouse">
                    <select value={r.warehouse_id} disabled={role !== "admin"} onChange={(e) => setRule(i, { warehouse_id: e.target.value })}
                      className="w-full bg-slate-950 border border-slate-700 rounded px-2 py-1 text-xs">
                      {warehouses.map((w) => <option key={w.id} value={w.id}>{w.name}</option>)}
                    </select>
                  </Field>
                  {role === "admin" && <button className="text-rose-300 text-left" onClick={() => setRouting((x) => ({ ...x, rules: x.rules.filter((_, j) => j !== i) }))}>Remove</button>}
                </div>
              ))}
              <div className="grid grid-cols-2 gap-2 items-end">
                <Field label="Otherwise send to">
                  <select data-testid="orders-default" value={routing.default_warehouse_id || ""} disabled={role !== "admin"}
                    onChange={(e) => setRouting((x) => ({ ...x, default_warehouse_id: e.target.value || null }))}
                    className="w-full bg-slate-950 border border-slate-700 rounded px-2 py-1 text-xs">
                    <option value="">— (leave new)</option>{warehouses.map((w) => <option key={w.id} value={w.id}>{w.name}</option>)}
                  </select>
                </Field>
                <label className="flex items-center gap-2 text-slate-300">
                  <input type="checkbox" data-testid="orders-auto" checked={routing.auto_route} disabled={role !== "admin"}
                    onChange={(e) => setRouting((x) => ({ ...x, auto_route: e.target.checked }))} /> Route new orders automatically
                </label>
                <label className="flex items-center gap-2 text-slate-300 col-span-2">
                  <input type="checkbox" data-testid="orders-split" checked={!!routing.split_by_stock} disabled={role !== "admin"}
                    onChange={(e) => setRouting((x) => ({ ...x, split_by_stock: e.target.checked }))} />
                  Use warehouse stock: send each line from a warehouse that has it (split orders when needed)
                </label>
              </div>
              {role === "admin" && (
                <div className="flex gap-2">
                  <button className={ghostCls} disabled={!warehouses.length}
                    onClick={() => setRouting((x) => ({ ...x, rules: [...x.rules, { warehouse_id: warehouses[0].id, countries: [], connection_ids: [], sku_prefix: null }] }))}>
                    Add rule</button>
                  <button className={buttonCls} data-testid="orders-routing-save" onClick={() => act(() => api.saveRouting(routing), "Routing saved.")}>Save routing</button>
                </div>
              )}
              {role !== "admin" && <div className="text-slate-500">Only admins change routing.</div>}
            </div>
          </Panel>
        </div>
      )}
    </main>
  );
}
