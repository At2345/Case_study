import React, { useEffect, useState } from "react";
import { api } from "../services/api";
import { ErrorNote, Panel } from "../components/ui";
import { Field, Input, buttonCls, ghostCls } from "../components/FormRow";

const list = (v) => v.split(",").map((s) => s.trim()).filter(Boolean);

// Admin: the customer return portal (link, window, non-returnable items, exchange and store credit).
export default function ReturnPortalSettings({ role }) {
  const [p, setP] = useState(null);
  const [error, setError] = useState(null);
  const [notice, setNotice] = useState(null);
  const isAdmin = role === "admin";

  useEffect(() => {
    api.returnPolicy().then((x) => setP({ ...x, skus: x.non_returnable_skus.join(", "), cats: x.non_returnable_categories.join(", ") }))
      .catch((e) => setError(e.message));
  }, []);

  const save = async () => {
    setError(null);
    try {
      const x = await api.saveReturnPolicy({ enabled: p.enabled, window_days: Number(p.window_days), non_returnable_skus: list(p.skus),
        non_returnable_categories: list(p.cats), allow_exchange: p.allow_exchange, allow_store_credit: p.allow_store_credit,
        store_credit_bonus_pct: Number(p.store_credit_bonus_pct), instructions: p.instructions, shop_name: p.shop_name || null });
      setP({ ...x, skus: x.non_returnable_skus.join(", "), cats: x.non_returnable_categories.join(", ") });
      setNotice("Return policy saved.");
    } catch (e) {
      setError(e.message);
    }
  };
  const rotate = async () => {
    if (!window.confirm("Create a new portal link? The current link stops working.")) return;
    try {
      const x = await api.rotateReturnPortal();
      setP((old) => ({ ...old, token: x.token }));
      setNotice("New portal link created.");
    } catch (e) {
      setError(e.message);
    }
  };

  if (!p) return <main className="flex-1 px-8 py-6"><ErrorNote error={error} /></main>;
  const link = p.token ? `${window.location.origin}/portal/returns/${p.token}` : null;
  const set = (k) => (v) => setP((x) => ({ ...x, [k]: v }));
  return (
    <main className="flex-1 px-8 py-6 space-y-6" data-testid="portal-settings">
      <ErrorNote error={error} />
      {notice && <div className="text-xs text-emerald-200" data-testid="portal-notice">{notice}</div>}
      <Panel title="Customer return portal" testId="portal-policy"
        subtitle="Customers enter their order number and e-mail, pick items and a reason, and choose refund, exchange or store credit. Requests arrive under Returns with an RMA number.">
        {!isAdmin && <p className="text-xs text-slate-400 mb-3">Only admins change the portal.</p>}
        {link && p.enabled && (
          <div className="text-xs mb-4 flex gap-2 items-center" data-testid="portal-link">
            <code className="bg-slate-950 border border-slate-800 rounded px-2 py-1 break-all">{link}</code>
            <button className={ghostCls} onClick={() => navigator.clipboard && navigator.clipboard.writeText(link)}>Copy</button>
            {isAdmin && <button className={ghostCls} data-testid="portal-rotate" onClick={rotate}>New link</button>}
          </div>
        )}
        <div className="grid grid-cols-2 md:grid-cols-4 gap-3 text-xs">
          <label className="flex items-center gap-2 col-span-full text-slate-200">
            <input type="checkbox" data-testid="portal-enabled" checked={p.enabled} disabled={!isAdmin} onChange={(e) => set("enabled")(e.target.checked)} />
            Portal switched on
          </label>
          <Field label="Shop name shown"><Input testId="portal-shop" value={p.shop_name || ""} onChange={set("shop_name")} disabled={!isAdmin} /></Field>
          <Field label="Return window (days)"><Input testId="portal-window" value={p.window_days} onChange={set("window_days")} disabled={!isAdmin} /></Field>
          <Field label="Store-credit bonus (0.1 = +10%)"><Input testId="portal-bonus" value={p.store_credit_bonus_pct} onChange={set("store_credit_bonus_pct")} disabled={!isAdmin} /></Field>
          <div className="flex flex-col gap-1 justify-end">
            <label className="flex items-center gap-2"><input type="checkbox" checked={p.allow_exchange} disabled={!isAdmin} onChange={(e) => set("allow_exchange")(e.target.checked)} /> Offer exchanges</label>
            <label className="flex items-center gap-2"><input type="checkbox" checked={p.allow_store_credit} disabled={!isAdmin} onChange={(e) => set("allow_store_credit")(e.target.checked)} /> Offer store credit</label>
          </div>
          <div className="col-span-2"><Field label="Non-returnable SKUs (comma)"><Input testId="portal-skus" value={p.skus} onChange={set("skus")} disabled={!isAdmin} /></Field></div>
          <div className="col-span-2"><Field label="Non-returnable categories (comma)"><Input testId="portal-cats" value={p.cats} onChange={set("cats")} disabled={!isAdmin} /></Field></div>
          <div className="col-span-full"><Field label="Instructions after a request">
            <textarea rows={2} value={p.instructions} disabled={!isAdmin} onChange={(e) => set("instructions")(e.target.value)}
              className="w-full bg-slate-950 border border-slate-700 rounded p-2 text-xs" /></Field></div>
        </div>
        {isAdmin && <button className={`${buttonCls} mt-3`} data-testid="portal-save" onClick={save}>Save policy</button>}
      </Panel>
    </main>
  );
}
