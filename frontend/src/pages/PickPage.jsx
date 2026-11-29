import React, { useCallback, useEffect, useState } from "react";
import { api } from "../services/api";
import { DataTable, ErrorNote, Panel } from "../components/ui";
import { buttonCls, ghostCls, when } from "../components/FormRow";
import { openPrint, picklistHtml, slipsHtml } from "../lib/print";

// Pick & pack: everything routed to one warehouse, totals per SKU in bin order, printable pick list and packing slips.
export default function PickPage({ role }) {
  const canWrite = role === "planner" || role === "admin";
  const [warehouses, setWarehouses] = useState([]);
  const [wid, setWid] = useState("");
  const [pick, setPick] = useState(null);
  const [error, setError] = useState(null);
  const [notice, setNotice] = useState(null);

  useEffect(() => {
    api.warehouses().then((w) => {
      setWarehouses(w.warehouses);
      if (w.warehouses.length) setWid((x) => x || w.warehouses[0].id);
    }).catch((e) => setError(e.message));
  }, []);

  const load = useCallback(async () => {
    if (!wid) return;
    try {
      setPick(await api.picklist(wid));
    } catch (e) {
      setError(e.message);
    }
  }, [wid]);
  useEffect(() => { load(); }, [load]);

  const print = (html) => {
    if (!openPrint(html)) setError("The browser blocked the print window; allow pop-ups for this site.");
  };
  const slips = async () => {
    try {
      const r = await api.packingSlips(pick.orders.map((o) => o.key));
      print(slipsHtml(r.slips));
    } catch (e) {
      setError(e.message);
    }
  };
  const shipAll = async () => {
    try {
      const r = await api.batchOrders(pick.orders.map((o) => o.key), "ship");
      setNotice(`${r.done.length} orders marked shipped${r.errors.length ? `, ${r.errors.length} failed` : ""}.`);
      await load();
    } catch (e) {
      setError(e.message);
    }
  };

  return (
    <main className="flex-1 px-8 py-6 space-y-6" data-testid="pick-page">
      <ErrorNote error={error} />
      {notice && <div className="text-xs text-emerald-200" data-testid="pick-notice">{notice}</div>}
      <Panel title="Pick list" subtitle="Routed orders not shipped yet. Kits are picked as their components; lines are sorted by bin so one walk picks everything."
        testId="pick-list" right={(
          <div className="flex gap-2 items-center">
            <select aria-label="Warehouse" data-testid="pick-wh" value={wid} onChange={(e) => setWid(e.target.value)}
              className="bg-slate-950 border border-slate-700 rounded px-2 py-1 text-xs">
              {warehouses.map((w) => <option key={w.id} value={w.id}>{w.name}</option>)}
            </select>
            {pick && pick.orders.length > 0 && (
              <>
                <button className={ghostCls} data-testid="pick-print" onClick={() => print(picklistHtml(pick))}>Print pick list</button>
                <button className={ghostCls} data-testid="pick-slips" onClick={slips}>Print packing slips</button>
                {canWrite && <button className={buttonCls} data-testid="pick-ship-all" onClick={shipAll}>Mark all shipped</button>}
              </>
            )}
          </div>
        )}>
        {!warehouses.length && <p className="text-xs text-slate-400">Add a warehouse under Warehouses &amp; routing first.</p>}
        {pick && <div className="text-xs text-slate-400 mb-2" data-testid="pick-summary">{pick.orders.length} orders · {pick.units} units</div>}
        <DataTable testId="pick-table" csv="pick-list" rows={(pick?.lines || []).map((l) => ({ ...l, id: l.sku }))} empty="Nothing to pick."
          columns={[{ key: "bin", label: "Bin", render: (l) => l.bin || "—" }, { key: "sku", label: "SKU" }, { key: "name", label: "Product" },
            { key: "quantity", label: "Qty", right: true }, { key: "orders", label: "Orders", right: true }]} />
      </Panel>
      {pick && pick.orders.length > 0 && (
        <Panel title="Orders to pack" testId="pick-orders">
          <DataTable testId="pick-orders-table" rows={pick.orders.map((o) => ({ ...o, id: o.key }))}
            columns={[{ key: "created_at", label: "Ordered", render: (o) => when(o.created_at) }, { key: "external_id", label: "Order" },
              { key: "customer_name", label: "Customer" }, { key: "country", label: "Country" },
              { key: "lines", label: "Lines", render: (o) => o.lines.map((l) => `${l.sku} ×${l.quantity}`).join(", ") },
              { key: "tags", label: "Tags", render: (o) => o.tags.join(", ") }]} />
        </Panel>
      )}
    </main>
  );
}
