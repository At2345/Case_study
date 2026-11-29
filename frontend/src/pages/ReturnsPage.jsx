import React, { useCallback, useEffect, useState } from "react";
import { api } from "../services/api";
import { DataTable, ErrorNote, Panel } from "../components/ui";
import { Field, Input, buttonCls, ghostCls, num, when } from "../components/FormRow";

const REASONS = ["damaged", "defective", "wrong_item", "not_as_described", "too_small", "too_large", "changed_mind", "late", "other"];
const GRADES = { A: "as new", B: "good, opened", C: "used", D: "defective" };
const DISPOSITIONS = ["restock", "outlet", "refurbish", "return_to_supplier", "donate", "recycle"];
const label = (s) => (s || "").replaceAll("_", " ");
const select = "w-full bg-slate-950 border border-slate-700 rounded px-2 py-1 text-xs";

// Returns: register, grade, choose a disposition (no destruction) and optionally restock a channel.
export default function ReturnsPage({ role }) {
  const canWrite = role === "planner" || role === "admin";
  const [rows, setRows] = useState([]);
  const [summary, setSummary] = useState(null);
  const [connections, setConnections] = useState([]);
  const [form, setForm] = useState(null);
  const [choice, setChoice] = useState({});
  const [error, setError] = useState(null);
  const [notice, setNotice] = useState(null);

  const load = useCallback(async () => {
    try {
      const [r, s, c] = await Promise.all([api.returns(), api.returnsSummary(), api.channelConnections().catch(() => ({ connections: [] }))]);
      setRows(r.returns);
      setSummary(s);
      setConnections(c.connections);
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

  const register = () => act(async () => {
    const body = Object.fromEntries(Object.entries({ ...form, quantity: num(form.quantity), refund_amount: num(form.refund_amount) })
      .filter(([, v]) => v !== "" && v !== undefined));
    await api.registerReturn(body);
    setForm(null);
  }, "Return registered.");

  return (
    <main className="flex-1 px-8 py-6 space-y-6" data-testid="returns-page">
      <ErrorNote error={error} />
      {notice && <div className="text-xs text-emerald-200" data-testid="returns-notice">{notice}</div>}
      {summary && summary.skus.length > 0 && (
        <Panel title={`Return rates · last ${summary.days} days`} testId="returns-summary">
          <DataTable testId="returns-summary-table" rows={summary.skus.map((s) => ({ ...s, id: s.sku }))}
            columns={[
              { key: "sku", label: "SKU" },
              { key: "returned", label: "Returned", right: true },
              { key: "sold", label: "Sold", right: true },
              { key: "return_rate", label: "Rate", right: true, render: (s) => (s.return_rate === null ? "—" : `${Math.round(s.return_rate * 1000) / 10}%`) },
              { key: "top_reason", label: "Top reason", render: (s) => label(s.top_reason) },
            ]} />
        </Panel>
      )}
      <Panel title="Returns" subtitle="Grade decides the suggested disposition. Destruction is not offered (EU ESPR); restocked units can go straight back to a channel."
        testId="returns-list"
        right={canWrite && <button className={buttonCls} data-testid="returns-new" onClick={() => setForm({ sku: "", quantity: 1, reason: "changed_mind", order_key: "", refund_amount: "" })}>Register return</button>}>
        {form && (
          <div className="grid grid-cols-2 md:grid-cols-5 gap-2 mb-4 bg-slate-950 border border-slate-800 rounded-lg p-3" data-testid="returns-form">
            <Field label="SKU"><Input testId="returns-sku" value={form.sku} onChange={(v) => setForm((f) => ({ ...f, sku: v }))} /></Field>
            <Field label="Quantity"><Input testId="returns-qty" value={form.quantity} onChange={(v) => setForm((f) => ({ ...f, quantity: v }))} /></Field>
            <Field label="Reason">
              <select data-testid="returns-reason" value={form.reason} onChange={(e) => setForm((f) => ({ ...f, reason: e.target.value }))} className={select}>
                {REASONS.map((r) => <option key={r} value={r}>{label(r)}</option>)}
              </select>
            </Field>
            <Field label="Order (channel:id)"><Input testId="returns-order" value={form.order_key} onChange={(v) => setForm((f) => ({ ...f, order_key: v }))} /></Field>
            <Field label="Refund"><Input testId="returns-refund" value={form.refund_amount} onChange={(v) => setForm((f) => ({ ...f, refund_amount: v }))} /></Field>
            <div className="col-span-full flex gap-2">
              <button className={buttonCls} data-testid="returns-save" onClick={register}>Save</button>
              <button className="text-xs text-slate-400" onClick={() => setForm(null)}>Cancel</button>
            </div>
          </div>
        )}
        <DataTable testId="returns-table" csv="returns" rows={rows} empty="No returns yet."
          columns={[
            { key: "created_at", label: "Received", render: (r) => when(r.created_at) },
            { key: "sku", label: "SKU", render: (r) => `${r.sku} × ${r.quantity}` },
            { key: "rma", label: "RMA", render: (r) => (r.rma ? `${r.rma}${r.resolution ? ` · ${label(r.resolution)}${r.exchange_sku ? ` → ${r.exchange_sku}` : ""}` : ""}` : "") },
            { key: "reason", label: "Reason", render: (r) => label(r.reason) },
            { key: "grade", label: "Grade", render: (r) => (r.grade ? `${r.grade} · ${GRADES[r.grade]}` : "—") },
            { key: "status", label: "Status", render: (r) => (r.status === "closed" ? `${label(r.disposition)}${r.restocked_to ? " · back on sale" : ""}` : r.status) },
            { key: "x", label: "", render: (r) => {
              if (!canWrite || r.status === "closed") return null;
              if (r.status === "requested") {
                return <button className={ghostCls} data-testid={`returns-receive-${r.id}`}
                  onClick={() => act(() => api.receiveReturn(r.id), "Marked as received; grade it next.")}>Parcel arrived</button>;
              }
              if (r.status === "received") {
                return (
                  <div className="flex gap-1 justify-end">
                    {Object.keys(GRADES).map((g) => <button key={g} title={GRADES[g]} className={ghostCls} data-testid={`returns-grade-${r.id}-${g}`}
                      onClick={() => act(() => api.gradeReturn(r.id, g), `Graded ${g}.`)}>{g}</button>)}
                  </div>
                );
              }
              const c = choice[r.id] || { disposition: r.suggested_disposition, restock: "" };
              const set = (patch) => setChoice((x) => ({ ...x, [r.id]: { ...c, ...patch } }));
              return (
                <div className="flex gap-1 justify-end items-center">
                  <select aria-label="Disposition" data-testid={`returns-disposition-${r.id}`} value={c.disposition} onChange={(e) => set({ disposition: e.target.value, restock: "" })}
                    className="bg-slate-950 border border-slate-700 rounded px-1 py-1 text-xs">
                    {DISPOSITIONS.map((d) => <option key={d} value={d}>{label(d)}{d === r.suggested_disposition ? " (suggested)" : ""}</option>)}
                  </select>
                  {c.disposition === "restock" && (
                    <select aria-label="Restock channel" data-testid={`returns-restock-${r.id}`} value={c.restock} onChange={(e) => set({ restock: e.target.value })}
                      className="bg-slate-950 border border-slate-700 rounded px-1 py-1 text-xs">
                      <option value="">no channel update</option>
                      {connections.filter((x) => x.type !== "edi").map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}
                    </select>
                  )}
                  <button className={ghostCls} data-testid={`returns-close-${r.id}`}
                    onClick={() => act(() => api.closeReturn(r.id, { disposition: c.disposition, restock_connection: c.restock || undefined }), "Return closed.")}>Close</button>
                </div>
              );
            } },
          ]} />
      </Panel>
    </main>
  );
}
