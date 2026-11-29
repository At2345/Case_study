import React, { useCallback, useEffect, useState } from "react";
import { api } from "../services/api";
import { DataTable, ErrorNote, Panel } from "../components/ui";
import { Field, Input, buttonCls } from "../components/FormRow";

const TOPICS = ["where_is_my_order", "return", "damaged", "invoice", "cancel", "product_question", "other"];
const label = (s) => (s || "").replaceAll("_", " ");

// Service setup: saved replies with order placeholders, response targets and topic rules.
export default function ServiceSetupPage({ role }) {
  const canWrite = role === "planner" || role === "admin";
  const [macros, setMacros] = useState([]);
  const [placeholders, setPlaceholders] = useState([]);
  const [settings, setSettings] = useState(null);
  const [macro, setMacro] = useState(null);
  const [error, setError] = useState(null);
  const [notice, setNotice] = useState(null);

  const load = useCallback(async () => {
    try {
      const [m, s] = await Promise.all([api.caseMacros(), api.caseSettings()]);
      setMacros(m.macros);
      setPlaceholders(m.placeholders);
      setSettings(s);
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
  const setRule = (i, patch) => setSettings((s) => ({ ...s, rules: s.rules.map((r, j) => (j === i ? { ...r, ...patch } : r)) }));

  return (
    <main className="flex-1 px-8 py-6 space-y-6" data-testid="service-setup">
      <ErrorNote error={error} />
      {notice && <div className="text-xs text-emerald-200" data-testid="service-setup-notice">{notice}</div>}
      <Panel title="Saved replies" testId="macros"
        subtitle={`Placeholders are filled from the case's order: ${placeholders.map((p) => `{{${p}}}`).join(" ")}`}
        right={canWrite && <button className={buttonCls} data-testid="macro-new" onClick={() => setMacro({ name: "", topic: "", text: "", close_after: false })}>New saved reply</button>}>
        {macro && (
          <div className="space-y-2 mb-4 bg-slate-950 border border-slate-800 rounded-lg p-3" data-testid="macro-form">
            <div className="grid grid-cols-2 gap-2">
              <Field label="Name"><Input testId="macro-name" value={macro.name} onChange={(v) => setMacro((m) => ({ ...m, name: v }))} /></Field>
              <Field label="Topic (optional)">
                <select data-testid="macro-topic" value={macro.topic} onChange={(e) => setMacro((m) => ({ ...m, topic: e.target.value }))}
                  className="w-full bg-slate-950 border border-slate-700 rounded px-2 py-1 text-xs">
                  <option value="">any</option>{TOPICS.map((t) => <option key={t} value={t}>{label(t)}</option>)}
                </select>
              </Field>
            </div>
            <textarea data-testid="macro-text" rows={5} value={macro.text} onChange={(e) => setMacro((m) => ({ ...m, text: e.target.value }))}
              className="w-full bg-slate-950 border border-slate-700 rounded p-2 text-xs" placeholder="Hello {{customer_first_name}}, ..." />
            <div className="flex gap-2">
              <button className={buttonCls} data-testid="macro-save" onClick={() => act(async () => {
                await api.saveCaseMacro({ name: macro.name, text: macro.text, ...(macro.topic ? { topic: macro.topic } : {}), close_after: macro.close_after });
                setMacro(null);
              }, "Saved reply stored.")}>Save</button>
              <button className="text-xs text-slate-400" onClick={() => setMacro(null)}>Cancel</button>
            </div>
          </div>
        )}
        <DataTable testId="macros-table" rows={macros} empty="No saved replies yet."
          columns={[{ key: "name", label: "Name" }, { key: "topic", label: "Topic", render: (m) => label(m.topic) || "any" },
            { key: "text", label: "Text", render: (m) => <span className="text-slate-400">{m.text.slice(0, 90)}{m.text.length > 90 ? "…" : ""}</span> },
            { key: "x", label: "", render: (m) => (canWrite ? <button className="text-rose-300 text-[11px]" data-testid={`macro-delete-${m.id}`}
              onClick={() => act(() => api.deleteCaseMacro(m.id), "Saved reply deleted.")}>Delete</button> : null) }]} />
      </Panel>
      {settings && (
        <Panel title="Response targets and topic rules" testId="service-targets"
          subtitle="Cases past the first-response target are flagged and listed first. Rules set priority, tags and a suggested reply by topic.">
          <div className="grid grid-cols-2 md:grid-cols-4 gap-2 text-xs">
            <Field label="First response within (hours)"><Input testId="sla-first" value={settings.first_response_hours} disabled={role !== "admin"}
              onChange={(v) => setSettings((s) => ({ ...s, first_response_hours: v }))} /></Field>
            <Field label="Resolved within (hours)"><Input testId="sla-resolution" value={settings.resolution_hours} disabled={role !== "admin"}
              onChange={(v) => setSettings((s) => ({ ...s, resolution_hours: v }))} /></Field>
            <Field label="Shop name in replies"><Input value={settings.shop_name || ""} disabled={role !== "admin"}
              onChange={(v) => setSettings((s) => ({ ...s, shop_name: v }))} /></Field>
          </div>
          <div className="space-y-2 mt-3 text-xs">
            {settings.rules.map((r, i) => (
              <div key={i} className="grid grid-cols-5 gap-2 items-end" data-testid={`service-rule-${i}`}>
                <Field label="Topic"><select value={r.topic} disabled={role !== "admin"} onChange={(e) => setRule(i, { topic: e.target.value })}
                  className="w-full bg-slate-950 border border-slate-700 rounded px-2 py-1">{TOPICS.map((t) => <option key={t} value={t}>{label(t)}</option>)}</select></Field>
                <Field label="Priority"><select value={r.priority} disabled={role !== "admin"} onChange={(e) => setRule(i, { priority: e.target.value })}
                  className="w-full bg-slate-950 border border-slate-700 rounded px-2 py-1"><option value="high">high</option><option value="normal">normal</option><option value="low">low</option></select></Field>
                <Field label="Tags"><Input value={(r.tags || []).join(", ")} disabled={role !== "admin"}
                  onChange={(v) => setRule(i, { tags: v.split(",").map((t) => t.trim()).filter(Boolean) })} /></Field>
                <Field label="Suggested reply"><select value={r.macro_id || ""} disabled={role !== "admin"} onChange={(e) => setRule(i, { macro_id: e.target.value || null })}
                  className="w-full bg-slate-950 border border-slate-700 rounded px-2 py-1"><option value="">—</option>{macros.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}</select></Field>
                {role === "admin" && <button className="text-rose-300 text-left" onClick={() => setSettings((s) => ({ ...s, rules: s.rules.filter((_, j) => j !== i) }))}>Remove</button>}
              </div>
            ))}
          </div>
          {role === "admin" ? (
            <div className="flex gap-2 mt-3">
              <button className="text-xs text-indigo-300" data-testid="service-rule-add"
                onClick={() => setSettings((s) => ({ ...s, rules: [...s.rules, { topic: "damaged", priority: "high", tags: [], macro_id: null }] }))}>Add rule</button>
              <button className={buttonCls} data-testid="service-targets-save" onClick={() => act(() => api.saveCaseSettings({
                first_response_hours: Number(settings.first_response_hours), resolution_hours: Number(settings.resolution_hours),
                shop_name: settings.shop_name || null, rules: settings.rules }), "Targets and rules saved.")}>Save</button>
            </div>
          ) : <p className="text-xs text-slate-500 mt-2">Only admins change targets and rules.</p>}
        </Panel>
      )}
    </main>
  );
}
