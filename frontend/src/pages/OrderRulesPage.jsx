import React, { useCallback, useEffect, useState } from "react";
import { api } from "../services/api";
import { DataTable, ErrorNote, Panel } from "../components/ui";
import { Field, Input, buttonCls } from "../components/FormRow";

const EMPTY = { name: "", priority: 100, countries: "", sku_prefix: "", min_total: "", max_total: "", min_units: "",
  hold_reason: "", tags: "", warehouse_id: "", stop: false };
const list = (v) => v.split(",").map((s) => s.trim()).filter(Boolean);
const numOrNull = (v) => (v === "" || v === null || v === undefined ? null : Number(v));

// Order rules: checked before routing. Conditions all must hold; actions hold, tag or route to a warehouse.
export default function OrderRulesPage({ role }) {
  const canWrite = role === "planner" || role === "admin";
  const [rules, setRules] = useState([]);
  const [warehouses, setWarehouses] = useState([]);
  const [rule, setRule] = useState(null);
  const [error, setError] = useState(null);
  const [notice, setNotice] = useState(null);

  const load = useCallback(async () => {
    try {
      const [r, w] = await Promise.all([api.orderRules(), api.warehouses()]);
      setRules(r.rules);
      setWarehouses(w.warehouses);
    } catch (e) {
      setError(e.message);
    }
  }, []);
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

  const save = () => act(async () => {
    await api.saveOrderRule({
      name: rule.name, priority: Number(rule.priority || 100), countries: list(rule.countries), sku_prefix: rule.sku_prefix || null,
      min_total: numOrNull(rule.min_total), max_total: numOrNull(rule.max_total), min_units: numOrNull(rule.min_units),
      hold_reason: rule.hold_reason || null, tags: list(rule.tags), warehouse_id: rule.warehouse_id || null, stop: rule.stop,
    });
    setRule(null);
  }, "Rule saved. It applies the next time orders are routed.");

  const set = (k) => (v) => setRule((r) => ({ ...r, [k]: v }));
  const whName = (id) => (warehouses.find((w) => w.id === id) || {}).name || id;
  const when = (r) => [r.countries.length && `country ${r.countries.join("/")}`, r.sku_prefix && `SKU ${r.sku_prefix}…`,
    r.min_total !== null && `total ≥ ${r.min_total}`, r.max_total !== null && `total ≤ ${r.max_total}`,
    r.min_units !== null && `≥ ${r.min_units} units`].filter(Boolean).join(", ") || "every order";
  const then = (r) => [r.hold_reason && `hold: ${r.hold_reason}`, r.tags.length && `tag ${r.tags.join(", ")}`,
    r.warehouse_id && `route to ${whName(r.warehouse_id)}`, r.stop && "stop"].filter(Boolean).join(" · ");

  return (
    <main className="flex-1 px-8 py-6 space-y-6" data-testid="order-rules-page">
      <ErrorNote error={error} />
      {notice && <div className="text-xs text-emerald-200" data-testid="order-rules-notice">{notice}</div>}
      <Panel title="Order rules" subtitle="Checked when an order is routed, lowest number first. Held orders wait in the inbox until someone releases them."
        testId="order-rules" right={canWrite && <button className={buttonCls} data-testid="order-rule-new" onClick={() => setRule({ ...EMPTY })}>New rule</button>}>
        {rule && (
          <div className="grid grid-cols-2 md:grid-cols-6 gap-2 mb-4 bg-slate-950 border border-slate-800 rounded-lg p-3" data-testid="order-rule-form">
            <div className="col-span-2"><Field label="Name"><Input testId="order-rule-name" value={rule.name} onChange={set("name")} /></Field></div>
            <Field label="Priority"><Input testId="order-rule-priority" value={rule.priority} onChange={set("priority")} /></Field>
            <Field label="Countries (comma)"><Input testId="order-rule-countries" value={rule.countries} onChange={set("countries")} placeholder="any" /></Field>
            <Field label="SKU starts with"><Input testId="order-rule-prefix" value={rule.sku_prefix} onChange={set("sku_prefix")} placeholder="any" /></Field>
            <Field label="Min. units"><Input testId="order-rule-units" value={rule.min_units} onChange={set("min_units")} /></Field>
            <Field label="Total from"><Input testId="order-rule-min" value={rule.min_total} onChange={set("min_total")} /></Field>
            <Field label="Total up to"><Input testId="order-rule-max" value={rule.max_total} onChange={set("max_total")} /></Field>
            <div className="col-span-2"><Field label="Hold with reason"><Input testId="order-rule-hold" value={rule.hold_reason} onChange={set("hold_reason")} placeholder="leave empty: no hold" /></Field></div>
            <Field label="Tags (comma)"><Input testId="order-rule-tags" value={rule.tags} onChange={set("tags")} /></Field>
            <Field label="Route to">
              <select data-testid="order-rule-wh" value={rule.warehouse_id} onChange={(e) => set("warehouse_id")(e.target.value)}
                className="w-full bg-slate-950 border border-slate-700 rounded px-2 py-1 text-xs">
                <option value="">— normal routing</option>{warehouses.map((w) => <option key={w.id} value={w.id}>{w.name}</option>)}
              </select>
            </Field>
            <label className="col-span-full flex items-center gap-2 text-xs text-slate-300">
              <input type="checkbox" checked={rule.stop} onChange={(e) => set("stop")(e.target.checked)} /> Stop checking further rules when this one matches
            </label>
            <div className="col-span-full flex gap-2">
              <button className={buttonCls} data-testid="order-rule-save" onClick={save}>Save rule</button>
              <button className="text-xs text-slate-400" onClick={() => setRule(null)}>Cancel</button>
            </div>
          </div>
        )}
        <DataTable testId="order-rules-table" rows={rules} empty="No rules yet: every order follows the warehouse routing."
          columns={[
            { key: "priority", label: "#", right: true },
            { key: "name", label: "Rule", render: (r) => <span className={r.enabled ? "" : "text-slate-500 line-through"}>{r.name}</span> },
            { key: "when", label: "When", render: when },
            { key: "then", label: "Then", render: then },
            { key: "x", label: "", render: (r) => (canWrite ? <button className="text-rose-300 text-[11px]" data-testid={`order-rule-delete-${r.id}`}
              onClick={() => act(() => api.deleteOrderRule(r.id), "Rule deleted.")}>Delete</button> : null) },
          ]} />
      </Panel>
    </main>
  );
}
