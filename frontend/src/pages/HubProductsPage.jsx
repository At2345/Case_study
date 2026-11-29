import React, { useCallback, useEffect, useState } from "react";
import { api } from "../services/api";
import { ErrorNote, Panel } from "../components/ui";
import { PRODUCT_UI, ProductIcon } from "../hub/registry";

const GROUPS = { plan: "Plan", supply: "Supply", sell: "Sell", customers: "Customers", finance: "Finance", platform: "Platform" };

// Admin: switch Trading Hub products on or off for this company.
export default function HubProductsPage({ onChanged }) {
  const [products, setProducts] = useState([]);
  const [error, setError] = useState(null);

  const load = useCallback(() => api.adminHubProducts().then((r) => setProducts(r.products)).catch((e) => setError(e.message)), []);
  useEffect(() => { load(); }, [load]);

  const toggle = async (p) => {
    try {
      const r = await api.setHubProduct(p.id, !p.enabled);
      setProducts(r.products);
      if (onChanged) onChanged();
    } catch (e) {
      setError(e.message);
    }
  };

  return (
    <main className="flex-1 px-8 py-6 space-y-6" data-testid="hub-products-page">
      <ErrorNote error={error} />
      {Object.entries(GROUPS).map(([group, label]) => {
        const rows = products.filter((p) => p.group === group);
        if (!rows.length) return null;
        return (
          <Panel key={group} title={label}>
            <ul className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-3">
              {rows.map((p) => {
                const ui = PRODUCT_UI[p.id] || {};
                const Icon = ui.icon || ProductIcon;
                return (
                  <li key={p.id} data-testid={`hub-product-${p.id}`} className="flex items-start gap-3 bg-slate-950 border border-slate-800 rounded-lg p-3">
                    <span className={`h-9 w-9 shrink-0 rounded-full flex items-center justify-center text-white ${ui.tone || "bg-slate-600"}`}>
                      <Icon className="h-4 w-4" />
                    </span>
                    <div className="flex-1 text-xs">
                      <div className="text-slate-100 font-semibold">{p.name}</div>
                      <div className="text-slate-400">{p.description}</div>
                      <div className="text-slate-500 mt-1">Roles: {p.roles.join(", ")}</div>
                    </div>
                    <button data-testid={`hub-toggle-${p.id}`} onClick={() => toggle(p)} disabled={!p.can_disable}
                      title={p.can_disable ? "" : "Always on"}
                      className={`text-xs px-2 py-1 rounded ${p.enabled ? "bg-emerald-800 text-emerald-100" : "bg-slate-800 text-slate-400"} disabled:opacity-60`}>
                      {p.enabled ? "On" : "Off"}
                    </button>
                  </li>
                );
              })}
            </ul>
          </Panel>
        );
      })}
    </main>
  );
}
