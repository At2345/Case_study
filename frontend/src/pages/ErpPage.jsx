import React, { useCallback, useEffect, useState } from "react";
import { api } from "../services/api";
import { DataTable, ErrorNote, Panel } from "../components/ui";
import { Field, Input, buttonCls, ghostCls, money, num, when } from "../components/FormRow";

const EMPTY_ITEM = { sku: "", name: "", brand: "", category: "", gtin: "", cost: "", price: "", currency: "EUR", supplier_id: "", supplier_sku: "" };
const EMPTY_SUPPLIER = { name: "", email: "", edi_connection_id: "", lead_time_days: 14, currency: "EUR" };

const ITEM_FIELDS = [...Object.keys(EMPTY_ITEM), "description", "attributes", "images", "components"];
// "YM-6 x1, YB-CORK x2" <-> [{sku, quantity}]
export const parseKit = (text) => (text || "").split(",").map((p) => p.trim()).filter(Boolean).map((p) => {
  const m = p.match(/^(.+?)\s*[x×*]\s*([\d.]+)$/i);
  return m ? { sku: m[1].trim(), quantity: Number(m[2]) } : { sku: p, quantity: 1 };
});
export const formatKit = (comps) => (comps || []).map((c) => `${c.sku} x${c.quantity}`).join(", ");

function clean(obj) {
  return Object.fromEntries(Object.entries(obj).filter(([, v]) => v !== "" && v !== undefined && v !== null));
}

// ERP: item master, suppliers and goods receipts.
export default function ErpPage({ page, role }) {
  const canWrite = role === "planner" || role === "admin";
  const [items, setItems] = useState([]);
  const [suppliers, setSuppliers] = useState([]);
  const [receipts, setReceipts] = useState([]);
  const [ediConnections, setEdiConnections] = useState([]);
  const [q, setQ] = useState("");
  const [item, setItem] = useState(null);
  const [supplier, setSupplier] = useState(null);
  const [error, setError] = useState(null);
  const [notice, setNotice] = useState(null);

  const load = useCallback(async () => {
    try {
      const [i, s] = await Promise.all([api.items(q || undefined), api.suppliers()]);
      setItems(i.items);
      setSuppliers(s.suppliers);
      if (page === "receipts") setReceipts((await api.receipts()).receipts);
      if (page === "suppliers") {
        const c = await api.channelConnections().catch(() => ({ connections: [] }));
        setEdiConnections(c.connections.filter((x) => x.type === "edi"));
      }
    } catch (e) {
      setError(e.message);
    }
  }, [q, page]);
  useEffect(() => { load(); }, [load]);

  const act = async (fn, msg) => {
    setError(null);
    try {
      const r = await fn();
      setNotice(typeof msg === "function" ? msg(r) : msg);
      await load();
      return r;
    } catch (e) {
      setError(e.message);
      return null;
    }
  };

  const saveItem = () => act(async () => {
    const picked = Object.fromEntries(ITEM_FIELDS.filter((k) => k in item).map((k) => [k, item[k]]));
    const body = clean({ ...picked, cost: num(item.cost), price: num(item.price), components: item.kit === undefined ? undefined : parseKit(item.kit) });
    await api.saveItem(body);
    setItem(null);
  }, "Item saved.");

  const saveSupplier = () => act(async () => {
    await api.saveSupplier(clean({ ...supplier, lead_time_days: num(supplier.lead_time_days) }));
    setSupplier(null);
  }, "Supplier saved.");

  const supplierName = (id) => (suppliers.find((s) => s.id === id) || {}).name || "—";

  return (
    <main className="flex-1 px-8 py-6 space-y-6" data-testid="erp-page">
      <ErrorNote error={error} />
      {notice && <div className="text-xs text-emerald-200" data-testid="erp-notice">{notice}</div>}

      {page === "items" && (
        <Panel title="Items" subtitle="One item master for every channel, supplier and report." testId="erp-items"
          right={canWrite && (
            <div className="flex gap-2">
              <button className={ghostCls} data-testid="erp-import" onClick={() => act(api.importItems, (r) => `${r.created} items created from channel SKUs.`)}>
                Import SKUs from channels</button>
              <button className={ghostCls} data-testid="erp-import-planning" onClick={() => act(api.itemsFromPlanning, (r) => `${r.created} items created from the S&OP planning data.`)}>
                Import from S&amp;OP planning</button>
              <button className={buttonCls} data-testid="erp-new-item" onClick={() => setItem({ ...EMPTY_ITEM })}>New item</button>
            </div>
          )}>
          <div className="mb-3 max-w-xs"><Input testId="erp-search" value={q} onChange={setQ} placeholder="Search SKU or name" /></div>
          {item && (
            <div className="grid grid-cols-2 md:grid-cols-5 gap-2 mb-4 bg-slate-950 border border-slate-800 rounded-lg p-3" data-testid="erp-item-form">
              {[["sku", "SKU"], ["name", "Name"], ["brand", "Brand"], ["category", "Category"], ["gtin", "GTIN / EAN"],
                ["cost", "Landed cost"], ["price", "List price"], ["currency", "Currency"], ["supplier_sku", "Supplier SKU"]].map(([k, l]) => (
                <Field key={k} label={l}><Input testId={`erp-item-${k}`} value={item[k]} onChange={(v) => setItem((x) => ({ ...x, [k]: v }))} /></Field>
              ))}
              <Field label="Supplier">
                <select data-testid="erp-item-supplier" value={item.supplier_id} onChange={(e) => setItem((x) => ({ ...x, supplier_id: e.target.value }))}
                  className="w-full bg-slate-950 border border-slate-700 rounded px-2 py-1 text-xs">
                  <option value="">—</option>
                  {suppliers.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
                </select>
              </Field>
              <Field label="Kit components (SKU x qty, …)" hint="Leave empty for a normal item">
                <Input testId="erp-item-kit" value={item.kit} onChange={(v) => setItem((x) => ({ ...x, kit: v }))} placeholder="YM-6 x1, YB-CORK x1" />
              </Field>
              <div className="col-span-full flex gap-2">
                <button className={buttonCls} data-testid="erp-item-save" onClick={saveItem}>Save item</button>
                <button className="text-xs text-slate-400" onClick={() => setItem(null)}>Cancel</button>
              </div>
            </div>
          )}
          <DataTable testId="erp-items-table" csv="items" rows={items.map((i) => ({ ...i, id: i.sku }))} empty="No items yet. Import them from your channels or add one."
            columns={[
              { key: "sku", label: "SKU", render: (i) => (canWrite
                ? <button className="font-mono text-indigo-300 hover:underline" onClick={() => setItem({ ...EMPTY_ITEM, ...i, cost: i.cost ?? "", price: i.price ?? "",
                  gtin: i.gtin || "", supplier_id: i.supplier_id || "", kit: formatKit(i.components) })}>{i.sku}</button> : <span className="font-mono">{i.sku}</span>) },
              { key: "name", label: "Name", render: (i) => (i.components && i.components.length
                ? <span>{i.name} <span className="text-[10px] text-sky-300" title={formatKit(i.components)}>kit</span></span> : i.name) },
              { key: "gtin", label: "GTIN" },
              { key: "cost", label: "Cost", right: true, render: (i) => (i.cost === null || i.cost === undefined ? "—" : money(i.cost, i.currency)) },
              { key: "price", label: "Price", right: true, render: (i) => (i.price === null || i.price === undefined ? "—" : money(i.price, i.currency)) },
              { key: "supplier_id", label: "Supplier", render: (i) => (i.supplier_id ? supplierName(i.supplier_id) : "—") },
            ]} />
        </Panel>
      )}

      {page === "suppliers" && (
        <Panel title="Suppliers" subtitle="Lead times drive reorder suggestions; EDI suppliers receive purchase orders automatically." testId="erp-suppliers"
          right={canWrite && <button className={buttonCls} data-testid="erp-new-supplier" onClick={() => setSupplier({ ...EMPTY_SUPPLIER })}>New supplier</button>}>
          {supplier && (
            <div className="grid grid-cols-2 md:grid-cols-5 gap-2 mb-4 bg-slate-950 border border-slate-800 rounded-lg p-3" data-testid="erp-supplier-form">
              {[["name", "Name"], ["email", "E-mail"], ["lead_time_days", "Lead time (days)"], ["currency", "Currency"]].map(([k, l]) => (
                <Field key={k} label={l}><Input testId={`erp-supplier-${k}`} value={supplier[k]} onChange={(v) => setSupplier((x) => ({ ...x, [k]: v }))} /></Field>
              ))}
              <Field label="EDI connection" hint="Add EDI partners in Channels">
                <select data-testid="erp-supplier-edi" value={supplier.edi_connection_id} onChange={(e) => setSupplier((x) => ({ ...x, edi_connection_id: e.target.value }))}
                  className="w-full bg-slate-950 border border-slate-700 rounded px-2 py-1 text-xs">
                  <option value="">None (send manually)</option>
                  {ediConnections.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
                </select>
              </Field>
              <div className="col-span-full flex gap-2">
                <button className={buttonCls} data-testid="erp-supplier-save" onClick={saveSupplier}>Save supplier</button>
                <button className="text-xs text-slate-400" onClick={() => setSupplier(null)}>Cancel</button>
              </div>
            </div>
          )}
          <DataTable testId="erp-suppliers-table" csv="suppliers" rows={suppliers} empty="No suppliers yet."
            columns={[
              { key: "name", label: "Name", render: (s) => (canWrite
                ? <button className="text-indigo-300 hover:underline" onClick={() => setSupplier({ ...EMPTY_SUPPLIER, ...s, email: s.email || "",
                  edi_connection_id: s.edi_connection_id || "" })}>{s.name}</button> : s.name) },
              { key: "lead_time_days", label: "Lead time", right: true, render: (s) => `${s.lead_time_days} d` },
              { key: "edi_connection_id", label: "Ordering", render: (s) => (s.edi_connection_id ? "EDI" : "manual") },
              { key: "email", label: "E-mail" },
            ]} />
        </Panel>
      )}

      {page === "receipts" && (
        <Panel title="Goods receipts" subtitle="Every unit received against a purchase order." testId="erp-receipts">
          <DataTable testId="erp-receipts-table" csv="goods-receipts" rows={receipts} empty="Nothing received yet."
            columns={[
              { key: "created_at", label: "When", render: (r) => when(r.created_at) },
              { key: "po_number", label: "Purchase order" },
              { key: "sku", label: "SKU" },
              { key: "quantity", label: "Units", right: true },
              { key: "by", label: "By" },
            ]} />
        </Panel>
      )}
    </main>
  );
}
