import React, { useCallback, useEffect, useState } from "react";
import { api } from "../services/api";
import { DataTable, ErrorNote, Panel } from "../components/ui";
import { money } from "../components/FormRow";

const pct = (v) => (v === null || v === undefined ? "—" : `${Math.round(v * 1000) / 10}%`);

// Profit: contribution margin per SKU and channel after channel fees, landed cost and refunds.
export default function ProfitPage() {
  const [days, setDays] = useState(30);
  const [groupBy, setGroupBy] = useState("sku");
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);

  const load = useCallback(async () => {
    try {
      setData(await api.profit(days, groupBy));
    } catch (e) {
      setError(e.message);
    }
  }, [days, groupBy]);
  useEffect(() => { load(); }, [load]);

  const t = data?.totals;
  const currency = data?.currencies?.length === 1 ? data.currencies[0] : undefined;
  const select = "bg-slate-950 border border-slate-700 rounded px-2 py-1 text-xs";
  return (
    <main className="flex-1 px-8 py-6 space-y-6" data-testid="profit-page">
      <ErrorNote error={error} />
      {data?.warnings?.map((w) => <div key={w} className="text-xs text-amber-300" data-testid="profit-warning">{w}</div>)}
      {t && (
        <div className="grid grid-cols-2 md:grid-cols-5 gap-3" data-testid="profit-totals">
          {[["Revenue", t.revenue], ["CM1 (after fees, goods)", t.cm1 ?? t.contribution], ["CM2 (after shipping, payment, refunds)", t.cm2 ?? t.contribution],
            ["Advertising", t.ads ?? 0], ["Contribution (CM3)", t.contribution]].map(([l, v]) => (
            <div key={l} className="bg-slate-900 border border-slate-800 rounded-lg p-3">
              <div className="text-[11px] text-slate-400">{l}</div>
              <div className="text-lg">{money(v, currency)}</div>
              {l === "Contribution (CM3)" && <div className="text-[11px] text-slate-400">{pct(t.margin_pct)} margin</div>}
              {l === "Advertising" && t.roas && <div className="text-[11px] text-slate-400">ROAS {t.roas} · break-even {t.break_even_roas ?? "—"}</div>}
            </div>
          ))}
        </div>
      )}
      <Panel title="Margins" subtitle="Lowest contribution first. Fees come from the Pricing fee table; costs from ERP items." testId="profit-margins"
        right={(
          <div className="flex gap-2">
            <select aria-label="Period" data-testid="profit-days" value={days} onChange={(e) => setDays(Number(e.target.value))} className={select}>
              {[7, 30, 90, 365].map((d) => <option key={d} value={d}>Last {d} days</option>)}
            </select>
            <select aria-label="Group by" data-testid="profit-group" value={groupBy} onChange={(e) => setGroupBy(e.target.value)} className={select}>
              <option value="sku">Per SKU</option><option value="channel">Per channel</option><option value="sku_channel">Per SKU and channel</option>
            </select>
          </div>
        )}>
        <DataTable testId="profit-table" csv="profit" rows={(data?.rows || []).map((r) => ({ ...r, id: r.key }))} empty="No sales in this period."
          columns={[
            ...(groupBy !== "channel" ? [{ key: "sku", label: "SKU" }] : []),
            ...(groupBy !== "sku" ? [{ key: "channel", label: "Channel" }] : []),
            { key: "units", label: "Units", right: true },
            { key: "revenue", label: "Revenue", right: true, render: (r) => money(r.revenue, currency) },
            { key: "fees", label: "Fees", right: true, render: (r) => money(r.fees, currency) },
            { key: "cogs", label: "COGS", right: true, render: (r) => (r.missing_cost_units ? <span className="text-amber-300" title="Some units have no cost">{money(r.cogs, currency)}*</span> : money(r.cogs, currency)) },
            { key: "cm1", label: "CM1", right: true, render: (r) => money(r.cm1 ?? r.contribution, currency) },
            { key: "shipping", label: "Ship + pack + pay", right: true, render: (r) => money((r.shipping || 0) + (r.packaging || 0) + (r.payment || 0), currency) },
            { key: "returns", label: "Refunds", right: true, render: (r) => money(r.returns, currency) },
            { key: "ads", label: "Ads", right: true, render: (r) => money(r.ads || 0, currency) },
            { key: "break_even_roas", label: "ROAS / break-even", right: true, render: (r) => `${r.roas ?? "—"} / ${r.break_even_roas ?? "—"}` },
            { key: "contribution", label: "CM3", right: true, render: (r) => <span className={r.contribution < 0 ? "text-rose-300" : ""}>{money(r.contribution, currency)}</span> },
            { key: "margin_pct", label: "Margin", right: true, render: (r) => pct(r.margin_pct) },
          ]} />
      </Panel>
    </main>
  );
}
