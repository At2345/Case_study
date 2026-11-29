// Printable documents (pick lists, packing slips) as plain HTML in a new window: free, no PDF library needed.
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

const STYLE = `body{font:12px/1.4 system-ui,sans-serif;color:#111;margin:24px}h1{font-size:18px;margin:0 0 4px}
h2{font-size:14px;margin:0}table{border-collapse:collapse;width:100%;margin-top:8px}th,td{border-bottom:1px solid #ccc;padding:4px 6px;text-align:left}
td.n,th.n{text-align:right}.slip{page-break-after:always;padding-bottom:16px}.muted{color:#555}.box{width:14px;height:14px;border:1px solid #333;display:inline-block}
@media print{button{display:none}}`;

export function picklistHtml(pick) {
  const rows = pick.lines.map((l) => `<tr><td><span class="box"></span></td><td>${esc(l.bin || "—")}</td><td>${esc(l.sku)}</td><td>${esc(l.name || "")}</td>`
    + `<td class="n">${esc(l.quantity)}</td><td class="n">${esc(l.orders)}</td></tr>`).join("");
  return `<!doctype html><html><head><meta charset="utf-8"><title>Pick list ${esc(pick.warehouse.name)}</title><style>${STYLE}</style></head><body>`
    + `<h1>Pick list · ${esc(pick.warehouse.name)}</h1><div class="muted">${esc(pick.orders.length)} orders · ${esc(pick.units)} units · in bin order</div>`
    + `<table><thead><tr><th></th><th>Bin</th><th>SKU</th><th>Product</th><th class="n">Qty</th><th class="n">Orders</th></tr></thead><tbody>${rows}</tbody></table>`
    + "<script>window.onload=()=>window.print()</script></body></html>";
}

export function slipsHtml(slips, shopName = "") {
  const one = (s) => `<div class="slip"><h1>Packing slip · ${esc(s.external_id)}</h1>`
    + `<div class="muted">${esc(shopName || s.channel)} · ordered ${esc(String(s.created_at || "").slice(0, 10))}${s.warehouse ? ` · from ${esc(s.warehouse)}` : ""}</div>`
    + `<h2 style="margin-top:12px">${esc(s.customer_name || "Customer")}${s.country ? ` · ${esc(s.country)}` : ""}</h2>`
    + `<table><thead><tr><th>SKU</th><th>Product</th><th>Bin</th><th class="n">Qty</th></tr></thead><tbody>`
    + s.lines.map((l) => `<tr><td>${esc(l.sku)}</td><td>${esc(l.name)}</td><td>${esc(l.bin || "")}</td><td class="n">${esc(l.quantity)}</td></tr>`).join("")
    + "</tbody></table><p class=\"muted\">Thank you for your order.</p></div>";
  return `<!doctype html><html><head><meta charset="utf-8"><title>Packing slips</title><style>${STYLE}</style></head><body>`
    + slips.map(one).join("") + "<script>window.onload=()=>window.print()</script></body></html>";
}

export function openPrint(html) {
  const w = window.open("", "_blank", "width=900,height=700");
  if (!w) return false;
  w.document.open();
  w.document.write(html);
  w.document.close();
  return true;
}
