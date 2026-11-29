import React, { useCallback, useEffect, useState } from "react";
import { api } from "../services/api";
import { ErrorNote, Panel } from "./ui";
import { buttonCls, ghostCls, when } from "./FormRow";

// Admin: load or remove the sample company (simulated channels and six months of activity).
export default function DemoPanel({ role, onChanged, compact = false }) {
  const [status, setStatus] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const isAdmin = role === "admin";

  const load = useCallback(() => api.demoStatus().then(setStatus).catch((e) => setError(e.message)), []);
  useEffect(() => { load(); }, [load]);

  const run = async (fn) => {
    setBusy(true);
    setError(null);
    try {
      await fn();
      await load();
      if (onChanged) onChanged();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  };

  const loadDemo = () => run(() => api.loadDemo());
  const removeDemo = () => {
    if (!window.confirm("Remove the demo company? Its channels, orders, items, purchase orders, returns and cases are deleted. Your own data stays.")) return;
    run(() => api.removeDemo());
  };

  if (!status) return <ErrorNote error={error} />;
  const body = (
    <div className="text-xs space-y-2" data-testid="demo-panel">
      <ErrorNote error={error} />
      {status.loaded ? (
        <p className="text-slate-300" data-testid="demo-status">
          Demo company loaded {when(status.loaded_at)}: {status.connections} simulated channels, {status.orders.toLocaleString("en-GB")} orders.
          The simulated channels keep selling a little on every sync.
        </p>
      ) : (
        <p className="text-slate-300" data-testid="demo-status">
          Try every product with a sample company: 30 products in 5 categories, 5 suppliers, Amazon-, eBay- and shop-like channels
          with six months of sales, purchase orders, returns and service cases. Nothing leaves this computer; you can remove it any time.
        </p>
      )}
      {isAdmin ? (
        status.loaded
          ? <button className={ghostCls} data-testid="demo-remove" disabled={busy} onClick={removeDemo}>{busy ? "Removing…" : "Remove demo company"}</button>
          : <button className={buttonCls} data-testid="demo-load" disabled={busy} onClick={loadDemo}>{busy ? "Loading… (about 10 seconds)" : "Load demo company"}</button>
      ) : !status.loaded && <p className="text-slate-500">An admin can load it under Admin → Products.</p>}
    </div>
  );
  return compact ? body : <Panel title="Demo workspace" testId="demo-workspace">{body}</Panel>;
}
