import React, { useCallback, useEffect, useState } from "react";
import { api } from "../services/api";
import { DataTable, ErrorNote, Panel } from "../components/ui";
import { Field, Input, buttonCls } from "../components/FormRow";

const EMPTY_ATTR = { code: "", label: "", type: "text", options: "", required_for: [] };

// Catalogue families: which attributes a kind of product carries and which channels require them.
export default function FamiliesPage({ role }) {
  const canWrite = role === "planner" || role === "admin";
  const [families, setFamilies] = useState([]);
  const [types, setTypes] = useState([]);
  const [fam, setFam] = useState(null);
  const [error, setError] = useState(null);
  const [notice, setNotice] = useState(null);

  const load = useCallback(() => api.catalogueFamilies().then((r) => { setFamilies(r.families); setTypes(r.channel_types); })
    .catch((e) => setError(e.message)), []);
  useEffect(() => { load(); }, [load]);

  const setAttr = (i, patch) => setFam((f) => ({ ...f, attributes: f.attributes.map((a, j) => (j === i ? { ...a, ...patch } : a)) }));
  const save = async () => {
    setError(null);
    try {
      await api.saveCatalogueFamily({
        ...(fam.id ? { id: fam.id } : {}), name: fam.name, variant_axes: fam.axes.split(",").map((s) => s.trim()).filter(Boolean),
        attributes: fam.attributes.filter((a) => a.code).map((a) => ({ code: a.code, label: a.label || a.code, type: a.type,
          options: typeof a.options === "string" ? a.options.split(",").map((s) => s.trim()).filter(Boolean) : a.options, required_for: a.required_for })),
      });
      setFam(null);
      setNotice("Family saved; completeness now checks its attributes.");
      load();
    } catch (e) {
      setError(e.message);
    }
  };

  return (
    <main className="flex-1 px-8 py-6 space-y-6" data-testid="families-page">
      <ErrorNote error={error} />
      {notice && <div className="text-xs text-emerald-200" data-testid="families-notice">{notice}</div>}
      <Panel title="Product families" subtitle="Attributes per kind of product (e.g. thickness for mats). Mark where each is required: all channels or specific ones."
        testId="families" right={canWrite && <button className={buttonCls} data-testid="family-new"
          onClick={() => setFam({ name: "", axes: "", attributes: [{ ...EMPTY_ATTR }] })}>New family</button>}>
        {fam && (
          <div className="space-y-2 mb-4 bg-slate-950 border border-slate-800 rounded-lg p-3 text-xs" data-testid="family-form">
            <div className="grid grid-cols-2 gap-2">
              <Field label="Name"><Input testId="family-name" value={fam.name} onChange={(v) => setFam((f) => ({ ...f, name: v }))} /></Field>
              <Field label="Variant axes (attribute codes)"><Input testId="family-axes" value={fam.axes} onChange={(v) => setFam((f) => ({ ...f, axes: v }))} placeholder="size, colour" /></Field>
            </div>
            {fam.attributes.map((a, i) => (
              <div key={i} className="grid grid-cols-12 gap-2 items-end" data-testid={`family-attr-${i}`}>
                <div className="col-span-2"><Field label="Code"><Input testId={`family-attr-code-${i}`} value={a.code} onChange={(v) => setAttr(i, { code: v })} placeholder="thickness_mm" /></Field></div>
                <div className="col-span-2"><Field label="Label"><Input testId={`family-attr-label-${i}`} value={a.label} onChange={(v) => setAttr(i, { label: v })} /></Field></div>
                <div className="col-span-2"><Field label="Type">
                  <select value={a.type} onChange={(e) => setAttr(i, { type: e.target.value })} className="w-full bg-slate-950 border border-slate-700 rounded px-2 py-1">
                    {["text", "number", "select", "boolean"].map((t) => <option key={t} value={t}>{t}</option>)}</select></Field></div>
                <div className="col-span-2"><Field label="Options (select)"><Input value={a.options} onChange={(v) => setAttr(i, { options: v })} disabled={a.type !== "select"} /></Field></div>
                <div className="col-span-4 flex flex-wrap gap-2 pb-1">
                  {types.map((t) => (
                    <label key={t} className="flex items-center gap-1">
                      <input type="checkbox" data-testid={`family-attr-req-${i}-${t}`} checked={a.required_for.includes(t)}
                        onChange={(e) => setAttr(i, { required_for: e.target.checked ? [...a.required_for, t] : a.required_for.filter((x) => x !== t) })} />{t}
                    </label>
                  ))}
                </div>
              </div>
            ))}
            <div className="flex gap-2">
              <button className="text-indigo-300" data-testid="family-attr-add" onClick={() => setFam((f) => ({ ...f, attributes: [...f.attributes, { ...EMPTY_ATTR }] }))}>Add attribute</button>
              <button className={buttonCls} data-testid="family-save" onClick={save}>Save family</button>
              <button className="text-slate-400" onClick={() => setFam(null)}>Cancel</button>
            </div>
          </div>
        )}
        <DataTable testId="families-table" rows={families} empty="No families yet."
          columns={[
            { key: "name", label: "Family", render: (f) => (canWrite ? <button className="text-indigo-300 hover:underline" onClick={() => setFam({ ...f, axes: f.variant_axes.join(", "),
              attributes: f.attributes.map((a) => ({ ...a, options: a.options.join(", ") })) })}>{f.name}</button> : f.name) },
            { key: "attributes", label: "Attributes", render: (f) => f.attributes.map((a) => `${a.label}${a.required_for.length ? ` (${a.required_for.join("/")})` : ""}`).join(", ") },
            { key: "variant_axes", label: "Variants by", render: (f) => f.variant_axes.join(", ") || "—" },
          ]} />
      </Panel>
    </main>
  );
}
