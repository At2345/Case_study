import React, { useCallback, useEffect, useState } from "react";
import { api } from "../services/api";
import { DataTable, ErrorNote, Panel } from "../components/ui";
import { Field, Input, buttonCls, money, num } from "../components/FormRow";

const EMPTY = { name: "", priority: 100, sku: "", category: "", strategy: "cost_plus", markup_pct: 0.5, price: "", min_margin_pct: 0.1, rounding: "99" };
const pct = (v) => (v === null || v === undefined ? "—" : `${Math.round(v * 1000) / 10}%`);

// Pricing: rules with fee-aware margin floors, proposals to publish, consistency across channels.
export default function PricingPage({ page, role }) {
  const canWrite = role === "planner" || role === "admin";
  const [rules, setRules] = useState([]);
  const [fees, setFees] = useState({});
  const [names, setNames] = useState({});
  const [proposals, setProposals] = useState([]);
  const [skus, setSkus] = useState([]);
  const [rule, setRule] = useState(null);
  const [error, setError] = useState(null);
  const [notice, setNotice] = useState(null);

  const load = useCallback(async () => {
    try {
      const [r, c] = await Promise.all([api.priceRules(), api.channelConnections().catch(() => ({ connections: [] }))]);
      setRules(r.rules);
      setFees(r.fees);
      setNames(Object.fromEntries(c.connections.map((x) => [x.id, x.name])));
      if (page === "rules") setProposals((await api.priceProposals()).proposals);
      if (page === "consistency") setSkus((await api.priceConsistency()).skus);
    } catch (e) {
      setError(e.message);
    }
  }, [page]);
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

  const saveRule = () => act(async () => {
    const body = Object.fromEntries(Object.entries({ ...rule, priority: num(rule.priority), markup_pct: num(rule.markup_pct),
      price: num(rule.price), min_margin_pct: num(rule.min_margin_pct) }).filter(([, v]) => v !== "" && v !== undefined));
    await api.savePriceRule(body);
    setRule(null);
  }, "Price rule saved.");

  const changes = proposals.filter((p) => p.status === "change");

  if (page === "consistency") {
    return (
      <main className="flex-1 px-8 py-6 space-y-6" data-testid="pricing-page">
        <ErrorNote error={error} />
        <Panel title="Price consistency" subtitle="Published prices per SKU; flagged when channels differ by more than 10%." testId="pricing-consistency">
          <DataTable testId="pricing-consistency-table" rows={skus.map((s) => ({ ...s, id: s.sku }))} empty="No prices published yet."
            columns={[
              { key: "sku", label: "SKU" },
              { key: "prices", label: "Per channel", render: (s) => Object.entries(s.prices).map(([cid, p]) => `${names[cid] || cid}: ${p}`).join(" · ") },
              { key: "spread_pct", label: "Spread", right: true, render: (s) => <span className={s.flag ? "text-rose-300" : ""}>{pct(s.spread_pct)}</span> },
            ]} />
        </Panel>
      </main>
    );
  }

  return (
    <main className="flex-1 px-8 py-6 space-y-6" data-testid="pricing-page">
      <ErrorNote error={error} />
      {notice && <div className="text-xs text-emerald-200" data-testid="pricing-notice">{notice}</div>}
      <div className="grid grid-cols-1 xl:grid-cols-12 gap-6">
        <Panel title="Price rules" subtitle="Lowest priority number wins. The floor (cost + minimum margin after the channel fee) is never undercut."
          className="xl:col-span-7" testId="pricing-rules"
          right={canWrite && <button className={buttonCls} data-testid="pricing-new" onClick={() => setRule({ ...EMPTY })}>New rule</button>}>
          {rule && (
            <div className="grid grid-cols-2 md:grid-cols-4 gap-2 mb-4 bg-slate-950 border border-slate-800 rounded-lg p-3" data-testid="pricing-form">
              {[["name", "Name"], ["priority", "Priority"], ["sku", "Only SKU"], ["category", "Only category"]].map(([k, l]) => (
                <Field key={k} label={l}><Input testId={`pricing-${k}`} value={rule[k]} onChange={(v) => setRule((x) => ({ ...x, [k]: v }))} /></Field>
              ))}
              <Field label="Strategy">
                <select data-testid="pricing-strategy" value={rule.strategy} onChange={(e) => setRule((x) => ({ ...x, strategy: e.target.value }))}
                  className="w-full bg-slate-950 border border-slate-700 rounded px-2 py-1 text-xs">
                  <option value="cost_plus">Cost plus markup</option><option value="fixed">Fixed price</option><option value="list">Item list price</option>
                </select>
              </Field>
              {rule.strategy === "cost_plus" && <Field label="Markup (0.5 = 50%)"><Input testId="pricing-markup" value={rule.markup_pct} onChange={(v) => setRule((x) => ({ ...x, markup_pct: v }))} /></Field>}
              {rule.strategy === "fixed" && <Field label="Price"><Input testId="pricing-price" value={rule.price} onChange={(v) => setRule((x) => ({ ...x, price: v }))} /></Field>}
              <Field label="Min margin (0.1 = 10%)"><Input testId="pricing-margin" value={rule.min_margin_pct} onChange={(v) => setRule((x) => ({ ...x, min_margin_pct: v }))} /></Field>
              <Field label="Price ending">
                <select value={rule.rounding} onChange={(e) => setRule((x) => ({ ...x, rounding: e.target.value }))}
                  className="w-full bg-slate-950 border border-slate-700 rounded px-2 py-1 text-xs">
                  {["99", "95", "50", "whole", "none"].map((r) => <option key={r} value={r}>{r === "none" ? "exact" : r === "whole" ? "whole euros" : `.${r}`}</option>)}
                </select>
              </Field>
              <div className="col-span-full flex gap-2">
                <button className={buttonCls} data-testid="pricing-save" onClick={saveRule}>Save rule</button>
                <button className="text-xs text-slate-400" onClick={() => setRule(null)}>Cancel</button>
              </div>
            </div>
          )}
          <DataTable testId="pricing-rules-table" rows={rules} empty="No price rules yet."
            columns={[
              { key: "priority", label: "#", right: true },
              { key: "name", label: "Rule" },
              { key: "strategy", label: "Strategy", render: (r) => (r.strategy === "cost_plus" ? `cost + ${pct(r.markup_pct)}` : r.strategy === "fixed" ? `fixed ${r.price}` : "list price") },
              { key: "min_margin_pct", label: "Min margin", right: true, render: (r) => pct(r.min_margin_pct) },
              { key: "scope", label: "Applies to", render: (r) => r.sku || r.category || "all" },
              { key: "x", label: "", render: (r) => (canWrite ? <button className="text-rose-300 text-[11px]" onClick={() => act(() => api.deletePriceRule(r.id), "Rule deleted.")}>Delete</button> : null) },
            ]} />
        </Panel>
        <Panel title="Channel fees" subtitle="Used for floors and profit. Admins can override the defaults." className="xl:col-span-5" testId="pricing-fees">
          <ul className="space-y-1 text-xs">
            {Object.entries(fees).map(([cid, f]) => (
              <li key={cid} className="flex items-center justify-between gap-2">
                <span className="text-slate-300">{names[cid] || cid}</span>
                {role === "admin" ? (
                  <input aria-label={`Fee for ${names[cid] || cid}`} defaultValue={f} data-testid={`pricing-fee-${cid}`}
                    onBlur={(e) => Number(e.target.value) !== f && act(() => api.saveFees({ [cid]: Number(e.target.value) }), "Fee saved.")}
                    className="w-20 bg-slate-950 border border-slate-700 rounded px-1 text-right" />
                ) : <span>{pct(f)}</span>}
              </li>
            ))}
            {!Object.keys(fees).length && <li className="text-slate-400">Connect channels first.</li>}
          </ul>
        </Panel>
      </div>
      <Panel title="Proposals" subtitle="What the rules would publish now. Nothing changes until you apply." testId="pricing-proposals"
        right={canWrite && changes.length > 0 && (
          <button className={buttonCls} data-testid="pricing-apply" onClick={() => act(() => api.applyPrices(),
            (r) => `${r.applied.length} prices published${r.errors.length ? `, ${r.errors.length} failed` : ""}.`)}>
            Apply {changes.length} change{changes.length === 1 ? "" : "s"}</button>
        )}>
        <DataTable testId="pricing-proposals-table" csv="price-proposals" rows={proposals.map((p) => ({ ...p, id: `${p.connection_id}:${p.sku}` }))}
          empty="No proposals: add items with costs, connect channels with stock, and create a rule."
          columns={[
            { key: "sku", label: "SKU" },
            { key: "channel", label: "Channel" },
            { key: "rule", label: "Rule" },
            { key: "floor", label: "Floor", right: true, render: (p) => (p.floor === undefined || p.floor === null ? "—" : money(p.floor, p.currency)) },
            { key: "current", label: "Current", right: true, render: (p) => (p.current === undefined || p.current === null ? "—" : money(p.current, p.currency)) },
            { key: "price", label: "Proposed", right: true, render: (p) => (p.price === undefined ? p.reason : <span className={p.raised_to_floor ? "text-amber-300" : ""}>{money(p.price, p.currency)}</span>) },
            { key: "status", label: "", render: (p) => p.status },
          ]} />
      </Panel>
    </main>
  );
}
