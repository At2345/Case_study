// CSV export of table rows (raw values, not the rendered cells). Excel-friendly: BOM, quoted fields.
const cell = (v) => {
  if (v === null || v === undefined) return "";
  const s = Array.isArray(v) ? v.map((x) => (typeof x === "object" ? x.name || x.sku || JSON.stringify(x) : x)).join("; ")
    : typeof v === "object" ? JSON.stringify(v) : String(v);
  return /[",\n;]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
};

export function toCsv(rows, columns) {
  const cols = columns.filter((c) => c.key && c.label);
  return [cols.map((c) => cell(c.label)).join(","), ...rows.map((r) => cols.map((c) => cell(r[c.key])).join(","))].join("\r\n");
}

export function downloadCsv(name, rows, columns) {
  const blob = new Blob(["﻿" + toCsv(rows, columns)], { type: "text/csv;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `${name}.csv`;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
