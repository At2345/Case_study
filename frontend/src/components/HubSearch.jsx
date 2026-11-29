import React, { useEffect, useRef, useState } from "react";
import { Search } from "lucide-react";
import { api } from "../services/api";

const LABELS = { item: "Item", order: "Order", purchase_order: "PO", customer: "Customer", case: "Case" };

// Search across the hub: items, orders, purchase orders, customers and cases the user's products show.
export default function HubSearch({ onNavigate }) {
  const [q, setQ] = useState("");
  const [results, setResults] = useState(null);
  const box = useRef(null);

  useEffect(() => {
    const term = q.trim();
    if (term.length < 2) {
      setResults(null);
      return undefined;
    }
    const t = setTimeout(() => {
      api.hubSearch(term).then((r) => setResults(r.results)).catch(() => setResults([]));
    }, 250);
    return () => clearTimeout(t);
  }, [q]);

  useEffect(() => {
    const close = (e) => { if (box.current && !box.current.contains(e.target)) setResults(null); };
    document.addEventListener("mousedown", close);
    return () => document.removeEventListener("mousedown", close);
  }, []);

  const go = (link) => {
    setResults(null);
    setQ("");
    onNavigate(link);
  };

  return (
    <div className="relative" ref={box}>
      <label className="flex items-center gap-1 bg-slate-950 border border-slate-700 rounded-lg px-2 py-1">
        <Search className="h-3.5 w-3.5 text-slate-500" />
        <input aria-label="Search the hub" data-testid="hub-search" value={q} onChange={(e) => setQ(e.target.value)}
          onKeyDown={(e) => e.key === "Escape" && setResults(null)} placeholder="Search SKU, order, PO, customer…"
          className="bg-transparent text-xs w-56 outline-none" />
      </label>
      {results && (
        <ul className="absolute right-0 mt-1 w-96 max-h-96 overflow-auto bg-slate-900 border border-slate-700 rounded-lg shadow-xl z-50 text-xs" data-testid="hub-search-results">
          {results.length === 0 && <li className="px-3 py-2 text-slate-400">No matches.</li>}
          {results.map((r, i) => (
            <li key={i}>
              <button className="w-full text-left px-3 py-2 hover:bg-slate-800 flex gap-2" data-testid="hub-search-hit" onClick={() => go(r.link)}>
                <span className="text-slate-500 w-16 shrink-0">{LABELS[r.type] || r.type}</span>
                <span className="text-slate-200 truncate">{r.title}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
