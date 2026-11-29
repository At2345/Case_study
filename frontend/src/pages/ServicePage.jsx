import React, { useCallback, useEffect, useState } from "react";
import { api } from "../services/api";
import { DataTable, ErrorNote, Panel } from "../components/ui";
import { Field, Input, buttonCls, ghostCls, when } from "../components/FormRow";

const label = (s) => (s || "").replaceAll("_", " ");

// Service inbox: customer cases with order context; replies are drafted (local AI or template) and only
// recorded/sent when the user approves them.
export default function ServicePage({ role }) {
  const canWrite = role === "planner" || role === "admin";
  const [status, setStatus] = useState("open");
  const [cases, setCases] = useState([]);
  const [selected, setSelected] = useState(null);
  const [reply, setReply] = useState("");
  const [source, setSource] = useState(null);
  const [form, setForm] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);

  const load = useCallback(async () => {
    try {
      const r = await api.cases(status || undefined);
      setCases(r.cases);
      setSelected((s) => (s ? r.cases.find((c) => c.id === s.id) || null : null));
    } catch (e) {
      setError(e.message);
    }
  }, [status]);
  useEffect(() => { load(); }, [load]);

  const run = async (fn) => {
    setError(null);
    try {
      await fn();
      await load();
    } catch (e) {
      setError(e.message);
    }
  };

  const draft = async () => {
    setBusy(true);
    setError(null);
    try {
      const d = await api.draftCaseReply(selected.id);
      setReply(d.text);
      setSource(d.source);
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <main className="flex-1 px-8 py-6 space-y-6" data-testid="service-page">
      <ErrorNote error={error} />
      <div className="grid grid-cols-1 xl:grid-cols-12 gap-6">
        <Panel title="Cases" className="xl:col-span-5" testId="service-cases"
          right={(
            <div className="flex gap-2">
              <select aria-label="Status" data-testid="service-status" value={status} onChange={(e) => setStatus(e.target.value)}
                className="bg-slate-950 border border-slate-700 rounded px-2 py-1 text-xs">
                <option value="open">Open</option><option value="waiting">Waiting for customer</option><option value="closed">Closed</option><option value="">All</option>
              </select>
              {canWrite && <button className={buttonCls} data-testid="service-new" onClick={() => setForm({ subject: "", message: "", customer_name: "", customer_email: "", order_key: "" })}>New case</button>}
            </div>
          )}>
          {form && (
            <div className="space-y-2 mb-4 bg-slate-950 border border-slate-800 rounded-lg p-3" data-testid="service-form">
              {[["subject", "Subject"], ["customer_name", "Customer name"], ["customer_email", "Customer e-mail"], ["order_key", "Order (channel:id)"]].map(([k, l]) => (
                <Field key={k} label={l}><Input testId={`service-${k}`} value={form[k]} onChange={(v) => setForm((f) => ({ ...f, [k]: v }))} /></Field>
              ))}
              <Field label="Message">
                <textarea data-testid="service-message" rows={3} value={form.message} onChange={(e) => setForm((f) => ({ ...f, message: e.target.value }))}
                  className="w-full bg-slate-950 border border-slate-700 rounded p-2 text-xs" />
              </Field>
              <div className="flex gap-2">
                <button className={buttonCls} data-testid="service-open" onClick={() => run(async () => {
                  await api.openCase(Object.fromEntries(Object.entries(form).filter(([, v]) => v.trim() !== "")));
                  setForm(null);
                })}>Open case</button>
                <button className="text-xs text-slate-400" onClick={() => setForm(null)}>Cancel</button>
              </div>
            </div>
          )}
          <DataTable testId="service-table" rows={cases} empty="No cases."
            columns={[
              { key: "updated_at", label: "Updated", render: (c) => when(c.updated_at) },
              { key: "subject", label: "Subject", render: (c) => (
                <button className="text-left text-indigo-300 hover:underline" data-testid={`service-case-${c.id}`}
                  onClick={() => { setSelected(c); setReply(""); setSource(null); }}>{c.subject}</button>) },
              { key: "topic", label: "Topic", render: (c) => label(c.topic) },
              { key: "customer_name", label: "Customer", render: (c) => c.customer_name || c.customer_email || "—" },
            ]} />
        </Panel>
        <Panel title={selected ? selected.subject : "Select a case"} className="xl:col-span-7" testId="service-detail"
          subtitle={selected ? `${selected.customer_name || ""} ${selected.customer_email || ""}${selected.order_key ? ` · order ${selected.order_key}` : ""}` : ""}
          right={selected && canWrite && selected.status !== "closed" && (
            <button className={ghostCls} data-testid="service-close" onClick={() => run(() => api.closeCase(selected.id))}>Close case</button>
          )}>
          {selected && (
            <div className="space-y-3">
              <ul className="space-y-2" data-testid="service-thread">
                {selected.messages.map((m, i) => (
                  <li key={i} className={`text-xs rounded-lg p-2 whitespace-pre-wrap ${m.direction === "in" ? "bg-slate-800" : "bg-indigo-950 border border-indigo-800 ml-8"}`}>
                    <div className="text-[10px] text-slate-400 mb-1">{m.direction === "in" ? "Customer" : m.by} · {when(m.at)}
                      {m.direction === "out" && (m.delivered ? " · sent" : m.delivery_error ? ` · not sent: ${m.delivery_error}` : " · recorded, send it in the channel")}</div>
                    {m.text}
                  </li>
                ))}
              </ul>
              {canWrite && selected.status !== "closed" && (
                <div className="space-y-2">
                  <textarea data-testid="service-reply" rows={5} value={reply} onChange={(e) => setReply(e.target.value)} placeholder="Reply…"
                    className="w-full bg-slate-950 border border-slate-700 rounded p-2 text-xs" />
                  {source && <div className="text-[10px] text-slate-400" data-testid="service-draft-source">{source === "local_ai" ? "Drafted by the local AI model; check it before sending." : "Drafted from a template."}</div>}
                  <div className="flex gap-2">
                    <button className={ghostCls} data-testid="service-draft" disabled={busy} onClick={draft}>{busy ? "Drafting…" : "✦ Draft reply"}</button>
                    <button className={buttonCls} data-testid="service-send" disabled={!reply.trim()}
                      onClick={() => run(async () => { await api.replyCase(selected.id, reply); setReply(""); setSource(null); })}>Approve reply</button>
                  </div>
                </div>
              )}
            </div>
          )}
        </Panel>
      </div>
    </main>
  );
}
