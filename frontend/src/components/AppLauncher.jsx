import React, { useEffect, useRef, useState } from "react";
import { Grip } from "lucide-react";
import { PRODUCT_UI, ProductIcon } from "../hub/registry";

// The Google-style app launcher: a grid of every product this user may open.
export default function AppLauncher({ products, current, onOpen }) {
  const [open, setOpen] = useState(false);
  const ref = useRef(null);

  useEffect(() => {
    if (!open) return undefined;
    const close = (e) => { if (ref.current && !ref.current.contains(e.target)) setOpen(false); };
    const esc = (e) => { if (e.key === "Escape") setOpen(false); };
    document.addEventListener("mousedown", close);
    document.addEventListener("keydown", esc);
    return () => { document.removeEventListener("mousedown", close); document.removeEventListener("keydown", esc); };
  }, [open]);

  return (
    <div className="relative" ref={ref}>
      <button data-testid="launcher-button" aria-label="Trading Hub products" aria-expanded={open} onClick={() => setOpen((o) => !o)}
        className={`p-2 rounded-full hover:bg-slate-800 ${open ? "bg-slate-800 text-white" : "text-slate-300"}`}>
        <Grip className="h-5 w-5" />
      </button>
      {open && (
        <div role="menu" data-testid="launcher-panel"
          className="absolute right-0 mt-2 w-80 max-h-[70vh] overflow-y-auto bg-slate-900 border border-slate-700 rounded-2xl shadow-2xl p-3 z-[60]">
          <div className="grid grid-cols-3 gap-1">
            {products.map((p) => {
              const ui = PRODUCT_UI[p.id] || {};
              const Icon = ui.icon || ProductIcon;
              return (
                <button key={p.id} role="menuitem" data-testid={`launcher-${p.id}`} title={p.description}
                  onClick={() => { setOpen(false); onOpen(p.id); }}
                  className={`flex flex-col items-center gap-1 p-2 rounded-xl hover:bg-slate-800 ${current === p.id ? "bg-slate-800" : ""}`}>
                  <span className={`h-10 w-10 rounded-full flex items-center justify-center text-white ${ui.tone || "bg-slate-600"}`}>
                    <Icon className="h-5 w-5" />
                  </span>
                  <span className="text-[11px] text-slate-200 text-center leading-tight">{p.name}</span>
                </button>
              );
            })}
          </div>
        </div>
      )}
    </div>
  );
}
