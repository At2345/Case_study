import React from "react";

// Small shared form helpers for the Trading Hub product pages.
export const inputCls = "w-full bg-slate-950 border border-slate-700 rounded px-2 py-1 text-xs";
export const buttonCls = "px-3 py-1.5 bg-indigo-600 hover:bg-indigo-500 disabled:opacity-40 text-white text-xs rounded-lg";
export const ghostCls = "px-2 py-1 bg-slate-800 hover:bg-slate-700 border border-slate-700 text-xs rounded";

export function Field({ label, children, hint }) {
  return (
    <label className="block">
      <span className="text-[10px] uppercase tracking-wider text-slate-400">{label}</span>
      {children}
      {hint && <span className="block text-[10px] text-slate-500 mt-0.5">{hint}</span>}
    </label>
  );
}

export function Input({ value, onChange, testId, ...rest }) {
  return <input data-testid={testId} className={inputCls} value={value ?? ""} onChange={(e) => onChange(e.target.value)} {...rest} />;
}

export const num = (v) => (v === "" || v === null || v === undefined ? undefined : Number(v));
export const money = (v, cur = "EUR") => (v === null || v === undefined ? "—"
  : `${Number(v).toLocaleString("en-GB", { minimumFractionDigits: 2, maximumFractionDigits: 2 })} ${cur}`);
export const when = (iso) => (iso ? String(iso).slice(0, 16).replace("T", " ") : "—");
