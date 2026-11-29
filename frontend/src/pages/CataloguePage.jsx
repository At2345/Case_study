import React, { useCallback, useEffect, useState } from "react";
import { api } from "../services/api";
import { DataTable, ErrorNote, Panel } from "../components/ui";
import { Input, buttonCls, ghostCls } from "../components/FormRow";

// Catalogue: listing completeness per channel, GTIN checks and description drafts (local AI or template).
export default function CataloguePage({ role }) {
  const canWrite = role === "planner" || role === "admin";
  const [q, setQ] = useState("");
  const [rows, setRows] = useState([]);
  const [draft, setDraft] = useState(null);
  const [busy, setBusy] = useState(null);
  const [error, setError] = useState(null);
  const [notice, setNotice] = useState(null);

  const load = useCallback(() => api.catalogue(q || undefined).then((r) => setRows(r.products)).catch((e) => setError(e.message)), [q]);
  useEffect(() => { load(); }, [load]);

  const makeDraft = async (sku) => {
    setBusy(sku);
    setError(null);
    try {
      setDraft(await api.draftDescription(sku));
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(null);
    }
  };

  const save = async () => {
    try {
      await api.saveDescription(draft.sku, draft.text);
      setNotice(`Description saved for ${draft.sku}.`);
      setDraft(null);
      load();
    } catch (e) {
      setError(e.message);
    }
  };

  return (
    <main className="flex-1 px-8 py-6 space-y-6" data-testid="catalogue-page">
      <ErrorNote error={error} />
      {notice && <div className="text-xs text-emerald-200" data-testid="catalogue-notice">{notice}</div>}
      {draft && (
        <Panel title={`Description draft · ${draft.sku}`} testId="catalogue-draft"
          subtitle={draft.source === "local_ai" ? "Written by the local AI model from the item's facts. Check it before saving." : "Filled from the item's fields (no local AI model configured)."}>
          <textarea data-testid="catalogue-draft-text" value={draft.text} onChange={(e) => setDraft((d) => ({ ...d, text: e.target.value }))}
            rows={6} className="w-full bg-slate-950 border border-slate-700 rounded p-2 text-xs" />
          <div className="flex gap-2 mt-2">
            <button className={buttonCls} data-testid="catalogue-save" onClick={save}>Save description</button>
            <button className="text-xs text-slate-400" onClick={() => setDraft(null)}>Discard</button>
          </div>
        </Panel>
      )}
      <Panel title="Products" subtitle="Ready means the listing has what the channel usually requires (marketplaces also need GTIN and brand)."
        testId="catalogue-products" right={<div className="w-56"><Input testId="catalogue-search" placeholder="Search SKU or name" value={q} onChange={setQ} /></div>}>
        <DataTable testId="catalogue-table" csv="catalogue" rows={rows.map((r) => ({ ...r, id: r.sku }))} empty="No items yet: add or import them in ERP."
          columns={[
            { key: "sku", label: "SKU" },
            { key: "name", label: "Name" },
            { key: "completeness", label: "Complete", right: true, render: (r) => (
              <span className={r.completeness === 1 ? "text-emerald-300" : r.completeness < 0.6 ? "text-rose-300" : "text-amber-300"}>{Math.round(r.completeness * 100)}%</span>) },
            { key: "issues", label: "Missing", render: (r) => r.issues.join(", ") || "—" },
            { key: "channels", label: "Channels", render: (r) => r.channels.map((c) => `${c.name} ${c.ready ? "✓" : "✗"}`).join(" · ") || "not listed" },
            { key: "x", label: "", render: (r) => (canWrite ? (
              <button className={ghostCls} data-testid={`catalogue-draft-${r.sku}`} disabled={busy === r.sku} onClick={() => makeDraft(r.sku)}>
                {busy === r.sku ? "Drafting…" : "Draft description"}</button>) : null) },
          ]} />
      </Panel>
    </main>
  );
}
