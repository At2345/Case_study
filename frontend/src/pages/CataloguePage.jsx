import React, { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../services/api";
import { readText } from "../lib/files";
import { DataTable, ErrorNote, Panel } from "../components/ui";
import { Field, Input, buttonCls, ghostCls } from "../components/FormRow";

const select = "bg-slate-950 border border-slate-700 rounded px-2 py-1 text-xs";

// Catalogue: completeness per channel (incl. family attributes), variants, bulk edit, CSV import/export, descriptions.
export default function CataloguePage({ role }) {
  const canWrite = role === "planner" || role === "admin";
  const [q, setQ] = useState("");
  const [family, setFamily] = useState("");
  const [openOnly, setOpenOnly] = useState(false);
  const [rows, setRows] = useState([]);
  const [families, setFamilies] = useState([]);
  const [picked, setPicked] = useState([]);
  const [bulk, setBulk] = useState(null);
  const [draft, setDraft] = useState(null);
  const [busy, setBusy] = useState(null);
  const [error, setError] = useState(null);
  const [notice, setNotice] = useState(null);
  const file = useRef(null);

  const load = useCallback(() => api.catalogue(q || undefined, { family: family || undefined, open_only: openOnly || undefined })
    .then((r) => setRows(r.products)).catch((e) => setError(e.message)), [q, family, openOnly]);
  useEffect(() => { load(); }, [load]);
  useEffect(() => { api.catalogueFamilies().then((r) => setFamilies(r.families)).catch(() => setFamilies([])); }, []);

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

  const applyBulk = async () => {
    setError(null);
    try {
      const fields = Object.fromEntries(Object.entries({ brand: bulk.brand, category: bulk.category, family: bulk.family,
        price: bulk.price === "" ? undefined : Number(bulk.price) }).filter(([, v]) => v !== "" && v !== undefined));
      const attributes = bulk.attr ? { [bulk.attr]: bulk.value } : {};
      const r = await api.catalogueBulk(picked, fields, attributes);
      setNotice(`${r.changed.length} products changed${r.errors.length ? `, ${r.errors.length} failed (${r.errors[0].error})` : ""}.`);
      setBulk(null);
      setPicked([]);
      load();
    } catch (e) {
      setError(e.message);
    }
  };

  const importFile = async (e) => {
    const f = e.target.files && e.target.files[0];
    e.target.value = "";
    if (!f) return;
    setError(null);
    try {
      const r = await api.catalogueImport(await readText(f));
      setNotice(`Import: ${r.created} created, ${r.updated} updated${r.error_count ? `, ${r.error_count} rows failed (row ${r.errors[0].row}: ${r.errors[0].error})` : ""}.`);
      load();
    } catch (err) {
      setError(err.message);
    }
  };

  const exportFile = async () => {
    try {
      const text = await api.catalogueExport();
      const url = URL.createObjectURL(new Blob([text], { type: "text/csv;charset=utf-8" }));
      const a = document.createElement("a");
      a.href = url;
      a.download = "catalogue.csv";
      a.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (e) {
      setError(e.message);
    }
  };

  const toggle = (sku) => setPicked((p) => (p.includes(sku) ? p.filter((s) => s !== sku) : [...p, sku]));
  const famAttrs = (families.find((f) => f.id === (bulk?.family || family)) || {}).attributes || [];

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
      {bulk && (
        <Panel title={`Bulk edit · ${picked.length} products`} testId="catalogue-bulk" subtitle="Empty fields stay unchanged. Each product is checked like a manual edit.">
          <div className="grid grid-cols-2 md:grid-cols-6 gap-2">
            <Field label="Brand"><Input testId="bulk-brand" value={bulk.brand} onChange={(v) => setBulk((b) => ({ ...b, brand: v }))} /></Field>
            <Field label="Category"><Input testId="bulk-category" value={bulk.category} onChange={(v) => setBulk((b) => ({ ...b, category: v }))} /></Field>
            <Field label="Family">
              <select data-testid="bulk-family" value={bulk.family} onChange={(e) => setBulk((b) => ({ ...b, family: e.target.value }))} className={`w-full ${select}`}>
                <option value="">unchanged</option>{families.map((f) => <option key={f.id} value={f.id}>{f.name}</option>)}
              </select>
            </Field>
            <Field label="List price"><Input testId="bulk-price" value={bulk.price} onChange={(v) => setBulk((b) => ({ ...b, price: v }))} /></Field>
            <Field label="Attribute">
              <select data-testid="bulk-attr" value={bulk.attr} onChange={(e) => setBulk((b) => ({ ...b, attr: e.target.value }))} className={`w-full ${select}`}>
                <option value="">—</option>{famAttrs.map((a) => <option key={a.code} value={a.code}>{a.label}</option>)}
              </select>
            </Field>
            <Field label="Value"><Input testId="bulk-value" value={bulk.value} onChange={(v) => setBulk((b) => ({ ...b, value: v }))} disabled={!bulk.attr} /></Field>
          </div>
          <div className="flex gap-2 mt-3">
            <button className={buttonCls} data-testid="bulk-apply" onClick={applyBulk}>Apply to {picked.length}</button>
            <button className="text-xs text-slate-400" onClick={() => setBulk(null)}>Cancel</button>
          </div>
        </Panel>
      )}
      <Panel title="Products" subtitle="Listings that are not ready and sell the most come first. Ready = what the channel requires, including the family's attributes."
        testId="catalogue-products" right={(
          <div className="flex gap-2 items-center flex-wrap justify-end">
            <div className="w-48"><Input testId="catalogue-search" placeholder="Search SKU or name" value={q} onChange={setQ} /></div>
            <select aria-label="Family" data-testid="catalogue-family" value={family} onChange={(e) => setFamily(e.target.value)} className={select}>
              <option value="">All families</option>{families.map((f) => <option key={f.id} value={f.id}>{f.name}</option>)}
            </select>
            <label className="text-xs text-slate-300 flex items-center gap-1">
              <input type="checkbox" data-testid="catalogue-open" checked={openOnly} onChange={(e) => setOpenOnly(e.target.checked)} /> Needs work
            </label>
            {canWrite && picked.length > 0 && <button className={ghostCls} data-testid="catalogue-bulk-open"
              onClick={() => setBulk({ brand: "", category: "", family: "", price: "", attr: "", value: "" })}>Bulk edit {picked.length}</button>}
            <button className={ghostCls} data-testid="catalogue-export" onClick={exportFile}>Export CSV</button>
            {canWrite && (
              <>
                <button className={ghostCls} data-testid="catalogue-import" onClick={() => file.current && file.current.click()}>Import CSV</button>
                <input ref={file} type="file" accept=".csv,text/csv" className="hidden" data-testid="catalogue-import-file" onChange={importFile} />
              </>
            )}
          </div>
        )}>
        <DataTable testId="catalogue-table" rows={rows.map((r) => ({ ...r, id: r.sku }))} empty="No items yet: add or import them in ERP."
          columns={[
            ...(canWrite ? [{ key: "pick", label: "", render: (r) => <input type="checkbox" aria-label={`Select ${r.sku}`} data-testid={`catalogue-pick-${r.sku}`}
              checked={picked.includes(r.sku)} onChange={() => toggle(r.sku)} /> }] : []),
            { key: "sku", label: "SKU", render: (r) => <span>{r.parent_sku ? <span className="text-slate-500">↳ </span> : null}{r.sku}
              {(r.variants || []).length ? <span className="ml-1 text-[10px] text-sky-300">{r.variants.length} variants</span> : null}</span> },
            { key: "name", label: "Name" },
            { key: "family_name", label: "Family", render: (r) => r.family_name || "—" },
            { key: "completeness", label: "Complete", right: true, render: (r) => (
              <span className={r.completeness === 1 ? "text-emerald-300" : r.completeness < 0.6 ? "text-rose-300" : "text-amber-300"}>{Math.round(r.completeness * 100)}%</span>) },
            { key: "issues", label: "Missing", render: (r) => r.issues.join(", ") || "—" },
            { key: "channels", label: "Channels", render: (r) => r.channels.map((c) => `${c.name} ${c.ready ? "✓" : "✗"}`).join(" · ") || "not listed" },
            { key: "sold_30d", label: "Sold 30 d", right: true },
            { key: "x", label: "", render: (r) => (canWrite ? (
              <button className={ghostCls} data-testid={`catalogue-draft-${r.sku}`} disabled={busy === r.sku} onClick={() => makeDraft(r.sku)}>
                {busy === r.sku ? "Drafting…" : "Draft description"}</button>) : null) },
          ]} />
      </Panel>
    </main>
  );
}
