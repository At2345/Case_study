import React, { useCallback, useEffect, useState } from "react";
import { CheckCircle2, Circle } from "lucide-react";
import { api } from "../services/api";
import { ErrorNote, Panel } from "../components/ui";
import DemoPanel from "../components/DemoPanel";
import { when } from "../components/FormRow";

const TONES = { rose: "text-rose-300 border-rose-800", amber: "text-amber-200 border-amber-800", sky: "text-sky-200 border-sky-800" };

// Overview of one product: key figures, what needs attention, getting started, recent activity.
export default function OverviewPage({ product, role, onNavigate }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);

  const load = useCallback(() => api.productOverview(product).then(setData).catch((e) => setError(e.message)), [product]);
  useEffect(() => { setData(null); load(); }, [load]);

  if (!data) {
    return <main className="flex-1 px-8 py-6 text-xs text-slate-400" data-testid="overview-page"><ErrorNote error={error} />{!error && "Loading…"}</main>;
  }
  const open = (link) => onNavigate && onNavigate(link);
  const steps = data.steps || [];
  const done = steps.filter((s) => s.done).length;
  return (
    <main className="flex-1 px-8 py-6 space-y-6" data-testid="overview-page">
      <ErrorNote error={error} />
      {data.empty && (
        <Panel title="No data yet" subtitle="Connect a channel and import items, or explore with the demo company." testId="overview-empty">
          <DemoPanel role={role} compact onChanged={load} />
        </Panel>
      )}
      <div className="grid grid-cols-2 md:grid-cols-4 gap-3" data-testid="overview-kpis">
        {data.kpis.map((k) => (
          <div key={k.label} className="bg-slate-900 border border-slate-800 rounded-lg p-3" title={k.hint || undefined}>
            <div className="text-[11px] text-slate-400">{k.label}</div>
            <div className={`text-xl ${k.tone === "rose" ? "text-rose-300" : k.tone === "amber" ? "text-amber-200" : "text-white"}`}>{k.value}</div>
          </div>
        ))}
      </div>
      <div className="grid grid-cols-1 xl:grid-cols-12 gap-6">
        <Panel title="Needs attention" className="xl:col-span-7" testId="overview-todos">
          {data.todos.length ? (
            <ul className="space-y-2">
              {data.todos.map((t) => (
                <li key={t.label}>
                  <button onClick={() => open(t.link)} data-testid="overview-todo"
                    className={`w-full flex items-center justify-between gap-3 text-left text-xs bg-slate-950 border rounded-lg px-3 py-2 hover:bg-slate-800 ${TONES[t.tone] || TONES.amber}`}>
                    <span>{t.label}</span><b className="font-mono">{t.count}</b>
                  </button>
                </li>
              ))}
            </ul>
          ) : <p className="text-xs text-emerald-300" data-testid="overview-clear">Nothing needs attention right now.</p>}
        </Panel>
        {steps.length > 0 && (
          <Panel title="Getting started" subtitle={`${done} of ${steps.length} done`} className="xl:col-span-5" testId="overview-steps">
            <ul className="space-y-1">
              {steps.map((s) => (
                <li key={s.label}>
                  <button onClick={() => open(s.link)} className="flex items-center gap-2 text-xs text-left hover:underline" data-testid="overview-step">
                    {s.done ? <CheckCircle2 className="h-4 w-4 text-emerald-400 shrink-0" /> : <Circle className="h-4 w-4 text-slate-500 shrink-0" />}
                    <span className={s.done ? "text-slate-400 line-through" : "text-slate-200"}>{s.label}</span>
                  </button>
                </li>
              ))}
            </ul>
          </Panel>
        )}
      </div>
      {data.activity.length > 0 && (
        <Panel title="Recent activity" testId="overview-activity">
          <ul className="divide-y divide-slate-800 text-xs">
            {data.activity.map((a, i) => (
              <li key={i} className="py-1.5 flex gap-3">
                <span className="text-slate-500 w-32 shrink-0">{when(a.at)}</span>
                <button className="text-left text-slate-300 hover:underline" onClick={() => open(a.link)}>{a.text}</button>
              </li>
            ))}
          </ul>
        </Panel>
      )}
    </main>
  );
}
