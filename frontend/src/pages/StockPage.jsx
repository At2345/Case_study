import React, { useCallback, useEffect, useState } from "react";
import { api } from "../services/api";
import { DataTable, ErrorNote, Panel } from "../components/ui";
import { Field, Input, buttonCls, ghostCls, money, when } from "../components/FormRow";

const select = "bg-slate-950 border border-slate-700 rounded px-2 py-1 text-xs";
const TYPES = ["opening", "receipt", "sale", "return", "adjustment", "transfer_in", "transfer_out"];

export function parseCount(text) {
  return (text || "").split("\n").map((l) => l.split(/[;,\t]/)).filter((p) => p[0] && p[0].trim())
    .map(([sku, n]) => ({ sku: sku.trim(), counted: Number(n) }));
}

// ERP inventory: stock per warehouse from the movement ledger; counts, transfers, adjustments, publish to channels.
export default function StockPage({ page, role }) {
  const canWrite = role === "planner" || role === "admin";
  const [warehouses, setWarehouses] = useState([]);
  const [wid, setWid] = useState("");
  const [levels, setLevels] = useState(null);
  const [moves, setMoves] = useState([]);
  const [filter, setFilter] = useState({ sku: "", type: "" });
  const [tool, setTool] = useState(null);
  const [error, setError] = useState(null);
  const [notice, setNotice] = useState(null);

  const load = useCallback(async () => {
    try {
      const w = await api.warehouses();
      setWarehouses(w.warehouses);
      if (page === "stock") setLevels(await api.stock(wid || undefined));
      if (page === "moves") {
        setMoves((await api.stockMoves({ sku: filter.sku || undefined, warehouse_id: wid || undefined, type: filter.type || undefined })).moves);
      }
    } catch (e) {
      setError(e.message);
    }
  }, [page, wid, filter]);
  useEffect(() => { load(); }, [load]);

  const act = async (fn, msg) => {
    setError(null);
    try {
      const r = await fn();
      setNotice(typeof msg === "function" ? msg(r) : msg);
      setTool(null);
      await load();
    } catch (e) {
      setError(e.message);
    }
  };

  const whSelect = (value, onChange, testId, all = true) => (
    <select data-testid={testId} value={value} onChange={(e) => onChange(e.target.value)} className={select}>
      <option value="">{all ? "All warehouses" : "Choose…"}</option>
      {warehouses.map((w) => <option key={w.id} value={w.id}>{w.name}</option>)}
    </select>
  );
  const setT = (k) => (v) => setTool((x) => ({ ...x, [k]: v }));

  const header = (
    <>
      <ErrorNote error={error} />
      {notice && <div className="text-xs text-emerald-200" data-testid="stock-notice">{notice}</div>}
    </>
  );

  if (page === "moves") {
    return (
      <main className="flex-1 px-8 py-6 space-y-6" data-testid="stock-page">
        {header}
        <Panel title="Stock movements" subtitle="Every receipt, sale, return, count, transfer and adjustment. On hand is the sum of these."
          testId="stock-moves" right={(
            <div className="flex gap-2">
              <Input testId="stock-moves-sku" placeholder="SKU" value={filter.sku} onChange={(v) => setFilter((f) => ({ ...f, sku: v }))} />
              <select aria-label="Type" data-testid="stock-moves-type" value={filter.type} onChange={(e) => setFilter((f) => ({ ...f, type: e.target.value }))} className={select}>
                <option value="">All types</option>{TYPES.map((t) => <option key={t} value={t}>{t.replace("_", " ")}</option>)}
              </select>
              {whSelect(wid, setWid, "stock-moves-wh")}
            </div>
          )}>
          <DataTable testId="stock-moves-table" csv="stock-movements" rows={moves} empty="No movements yet."
            columns={[
              { key: "at", label: "When", render: (m) => when(m.at) },
              { key: "sku", label: "SKU" },
              { key: "warehouse_id", label: "Warehouse", render: (m) => (warehouses.find((w) => w.id === m.warehouse_id) || {}).name || m.warehouse_id },
              { key: "type", label: "Type", render: (m) => m.type.replace("_", " ") },
              { key: "quantity", label: "Qty", right: true,
                render: (m) => <span className={m.quantity < 0 ? "text-rose-300" : "text-emerald-300"}>{m.quantity > 0 ? "+" : ""}{m.quantity}</span> },
              { key: "ref", label: "Reference" },
              { key: "by", label: "By" },
            ]} />
        </Panel>
      </main>
    );
  }

  const t = levels?.totals;
  const noLedger = levels && levels.rows.length === 0;
  const form = "grid grid-cols-2 md:grid-cols-5 gap-2 mb-4 bg-slate-950 border border-slate-800 rounded-lg p-3";
  const cancel = <button className="text-xs text-slate-400" onClick={() => setTool(null)}>Cancel</button>;
  return (
    <main className="flex-1 px-8 py-6 space-y-6" data-testid="stock-page">
      {header}
      {t && !noLedger && (
        <div className="grid grid-cols-2 md:grid-cols-4 gap-3" data-testid="stock-totals">
          {[["Units on hand", t.on_hand.toLocaleString("en-GB")], ["Value at landed cost", money(t.value)], ["Out of stock SKUs", t.out_of_stock],
            ["Below zero", t.negative]].map(([l, v]) => (
            <div key={l} className="bg-slate-900 border border-slate-800 rounded-lg p-3"><div className="text-[11px] text-slate-400">{l}</div><div className="text-lg">{v}</div></div>
          ))}
        </div>
      )}
      {noLedger && (
        <Panel title="Start the stock ledger" testId="stock-start"
          subtitle="Stock is not tracked per warehouse yet. Take your channels' current stock as the opening balance of one warehouse; from then on receipts, shipments, returns and counts keep it right.">
          {warehouses.length === 0 ? <p className="text-xs text-slate-400">Add a warehouse first under Orders → Warehouses &amp; routing.</p> : canWrite && (
            <div className="flex gap-2 items-center">
              {whSelect(tool?.opening || "", (v) => setTool({ opening: v }), "stock-opening-wh", false)}
              <button className={buttonCls} data-testid="stock-opening" disabled={!tool?.opening}
                onClick={() => act(() => api.stockOpening(tool.opening), (r) => `Opening balance booked: ${r.units} units of ${r.skus} SKUs.`)}>Book opening balance</button>
            </div>
          )}
        </Panel>
      )}
      <Panel title="Stock by warehouse" subtitle="Reserved = on open orders not yet shipped. Available = on hand − reserved." testId="stock-levels"
        right={(
          <div className="flex gap-2 items-center">
            {whSelect(wid, setWid, "stock-wh")}
            {canWrite && !noLedger && (
              <>
                <button className={ghostCls} data-testid="stock-tool-adjust" onClick={() => setTool({ kind: "adjust", sku: "", warehouse_id: wid, quantity: "", note: "" })}>Adjust</button>
                <button className={ghostCls} data-testid="stock-tool-transfer" onClick={() => setTool({ kind: "transfer", sku: "", from: wid, to: "", quantity: "" })}>Transfer</button>
                <button className={ghostCls} data-testid="stock-tool-count" onClick={() => setTool({ kind: "count", warehouse_id: wid, lines: "" })}>Stock count</button>
                <button className={buttonCls} data-testid="stock-publish" onClick={() => act(() => api.publishStock(),
                  (r) => `Published to channels: ${r.applied} updated, ${r.unchanged} unchanged${r.errors.length ? `, ${r.errors.length} failed` : ""}.`)}>
                  Publish to channels</button>
              </>
            )}
          </div>
        )}>
        {tool?.kind === "adjust" && (
          <div className={form} data-testid="stock-adjust-form">
            <Field label="SKU"><Input testId="stock-adjust-sku" value={tool.sku} onChange={setT("sku")} /></Field>
            <Field label="Warehouse">{whSelect(tool.warehouse_id, setT("warehouse_id"), "stock-adjust-wh", false)}</Field>
            <Field label="Quantity (+/−)"><Input testId="stock-adjust-qty" value={tool.quantity} onChange={setT("quantity")} /></Field>
            <Field label="Reason"><Input testId="stock-adjust-note" value={tool.note} onChange={setT("note")} placeholder="damaged, found…" /></Field>
            <div className="flex items-end gap-2">
              <button className={buttonCls} data-testid="stock-adjust-save" onClick={() => act(() => api.adjustStock({ sku: tool.sku.trim(),
                warehouse_id: tool.warehouse_id, quantity: Number(tool.quantity), note: tool.note || undefined }), "Adjustment booked.")}>Book</button>
              {cancel}
            </div>
          </div>
        )}
        {tool?.kind === "transfer" && (
          <div className={form} data-testid="stock-transfer-form">
            <Field label="SKU"><Input testId="stock-transfer-sku" value={tool.sku} onChange={setT("sku")} /></Field>
            <Field label="From">{whSelect(tool.from, setT("from"), "stock-transfer-from", false)}</Field>
            <Field label="To">{whSelect(tool.to, setT("to"), "stock-transfer-to", false)}</Field>
            <Field label="Quantity"><Input testId="stock-transfer-qty" value={tool.quantity} onChange={setT("quantity")} /></Field>
            <div className="flex items-end gap-2">
              <button className={buttonCls} data-testid="stock-transfer-save" onClick={() => act(() => api.transferStock({ sku: tool.sku.trim(),
                from_warehouse_id: tool.from, to_warehouse_id: tool.to, quantity: Number(tool.quantity) }), "Transfer booked.")}>Transfer</button>
              {cancel}
            </div>
          </div>
        )}
        {tool?.kind === "count" && (
          <div className="space-y-2 mb-4 bg-slate-950 border border-slate-800 rounded-lg p-3" data-testid="stock-count-form">
            <Field label="Warehouse">{whSelect(tool.warehouse_id, setT("warehouse_id"), "stock-count-wh", false)}</Field>
            <Field label="Counted quantities, one per line: SKU;quantity" hint="Differences to the system are booked as adjustments.">
              <textarea data-testid="stock-count-lines" rows={5} value={tool.lines} onChange={(e) => setT("lines")(e.target.value)}
                className="w-full bg-slate-950 border border-slate-700 rounded p-2 text-xs font-mono" placeholder={"YM-6;42\nYB-CORK;17"} />
            </Field>
            <div className="flex gap-2">
              <button className={buttonCls} data-testid="stock-count-save" onClick={() => act(() => api.countStock({ warehouse_id: tool.warehouse_id,
                counts: parseCount(tool.lines) }), (r) => `Count booked: ${r.differences} difference${r.differences === 1 ? "" : "s"}.`)}>Book count</button>
              {cancel}
            </div>
          </div>
        )}
        <DataTable testId="stock-table" csv="stock" rows={(levels?.rows || []).map((r) => ({ ...r, id: `${r.sku}|${r.warehouse_id}` }))} empty="No stock booked yet."
          columns={[
            { key: "sku", label: "SKU" },
            { key: "name", label: "Name" },
            { key: "warehouse", label: "Warehouse" },
            { key: "bin", label: "Bin" },
            { key: "on_hand", label: "On hand", right: true, render: (r) => <span className={r.on_hand < 0 ? "text-rose-300" : ""}>{r.on_hand}</span> },
            { key: "reserved", label: "Reserved", right: true },
            { key: "available", label: "Available", right: true, render: (r) => <b className={r.available <= 0 ? "text-rose-300" : ""}>{r.available}</b> },
            { key: "value", label: "Value", right: true, render: (r) => (r.value === null ? "—" : money(r.value)) },
          ]} />
      </Panel>
      {levels?.kits?.length > 0 && (
        <Panel title="Kits and bundles" subtitle="Availability follows the scarcest component." testId="stock-kits">
          <DataTable testId="stock-kits-table" rows={levels.kits.map((k) => ({ ...k, id: k.sku }))}
            columns={[{ key: "sku", label: "Kit" }, { key: "name", label: "Name" },
              { key: "components", label: "Components", render: (k) => k.components.map((c) => `${c.sku} ×${c.quantity}`).join(", ") },
              { key: "available", label: "Available", right: true }]} />
        </Panel>
      )}
    </main>
  );
}
