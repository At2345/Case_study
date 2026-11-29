import React, { useEffect, useState } from "react";
import { api } from "../services/api";

const REASON_LABEL = { damaged: "Arrived damaged", defective: "Does not work", wrong_item: "Wrong item", not_as_described: "Not as described",
  too_small: "Too small", too_large: "Too large", changed_mind: "Changed my mind", late: "Arrived too late", other: "Other" };
const input = "w-full border border-slate-300 rounded px-3 py-2 text-sm";

// Public page (no login): customers start a return with their order number and e-mail.
export default function PublicReturnPortal({ token }) {
  const [info, setInfo] = useState(null);
  const [form, setForm] = useState({ order_number: "", email: "" });
  const [order, setOrder] = useState(null);
  const [chosen, setChosen] = useState({});
  const [resolution, setResolution] = useState("refund");
  const [exchangeSku, setExchangeSku] = useState("");
  const [done, setDone] = useState(null);
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => { api.portalInfo(token).then(setInfo).catch(() => setError("This return link is not valid.")); }, [token]);

  const find = async (e) => {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      setOrder(await api.portalLookup(token, form));
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  };

  const submit = async () => {
    setError(null);
    setBusy(true);
    try {
      const lines = Object.entries(chosen).filter(([, c]) => c.quantity > 0).map(([sku, c]) => ({ sku, quantity: c.quantity, reason: c.reason }));
      setDone(await api.portalRequest(token, { ...form, lines, resolution, ...(resolution === "exchange" ? { exchange_sku: exchangeSku } : {}) }));
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  };

  const bonus = info ? Math.round(info.store_credit_bonus_pct * 100) : 0;
  return (
    <div className="min-h-screen bg-slate-50 text-slate-900 flex justify-center px-4 py-10 font-sans" data-testid="public-portal">
      <div className="w-full max-w-xl bg-white rounded-xl shadow p-6 space-y-4">
        <h1 className="text-xl font-bold">{info?.shop_name || "Returns"}</h1>
        {error && <div role="alert" className="bg-rose-50 border border-rose-200 text-rose-800 rounded px-3 py-2 text-sm">{error}</div>}
        {done ? (
          <div className="space-y-2 text-sm" data-testid="portal-done">
            <p className="text-lg font-semibold">Your return is registered: {done.rma}</p>
            <p>{done.instructions}</p>
            {done.store_credit !== null && done.store_credit !== undefined && <p>You will receive {done.store_credit.toFixed(2)} in store credit once the parcel arrives.</p>}
            {done.refund !== null && done.refund !== undefined && <p>We will refund {done.refund.toFixed(2)} once the parcel arrives.</p>}
            {done.resolution === "exchange" && <p>We will send your replacement once the parcel arrives.</p>}
          </div>
        ) : !order ? (
          info && (
            <form onSubmit={find} className="space-y-3">
              <p className="text-sm text-slate-600">Returns are possible within {info.window_days} days. Enter your order number and the e-mail address you ordered with.</p>
              <input className={input} placeholder="Order number" aria-label="Order number" data-testid="portal-order"
                value={form.order_number} onChange={(e) => setForm((f) => ({ ...f, order_number: e.target.value }))} required />
              <input className={input} placeholder="E-mail address" aria-label="E-mail address" type="email" data-testid="portal-email"
                value={form.email} onChange={(e) => setForm((f) => ({ ...f, email: e.target.value }))} required />
              <button className="w-full bg-slate-900 text-white rounded py-2 text-sm disabled:opacity-50" disabled={busy} data-testid="portal-find">Find my order</button>
            </form>
          )
        ) : (
          <div className="space-y-4 text-sm">
            <p className="text-slate-600">Order {order.order_number} · return by {order.return_by}</p>
            <ul className="space-y-2" data-testid="portal-lines">
              {order.lines.map((l) => (
                <li key={l.sku} className="border border-slate-200 rounded p-3">
                  <div className="flex justify-between"><span className="font-medium">{l.name}</span><span>{l.price?.toFixed?.(2)} {order.currency}</span></div>
                  {l.returnable ? (
                    <div className="flex gap-2 mt-2">
                      <select aria-label={`Quantity ${l.sku}`} data-testid={`portal-qty-${l.sku}`} className="border rounded px-2 py-1"
                        value={chosen[l.sku]?.quantity || 0} onChange={(e) => setChosen((c) => ({ ...c, [l.sku]: { reason: "changed_mind", ...c[l.sku], quantity: Number(e.target.value) } }))}>
                        {Array.from({ length: l.quantity + 1 }, (_, i) => <option key={i} value={i}>{i === 0 ? "Keep" : `Return ${i}`}</option>)}
                      </select>
                      {chosen[l.sku]?.quantity > 0 && (
                        <select aria-label={`Reason ${l.sku}`} data-testid={`portal-reason-${l.sku}`} className="border rounded px-2 py-1 flex-1"
                          value={chosen[l.sku].reason} onChange={(e) => setChosen((c) => ({ ...c, [l.sku]: { ...c[l.sku], reason: e.target.value } }))}>
                          {info.reasons.map((r) => <option key={r} value={r}>{REASON_LABEL[r] || r}</option>)}
                        </select>
                      )}
                    </div>
                  ) : <div className="text-slate-500 mt-1">{l.reason_not}</div>}
                </li>
              ))}
            </ul>
            <fieldset className="space-y-1">
              <legend className="font-medium mb-1">What would you like?</legend>
              {info.allow_store_credit && (
                <label className="flex gap-2"><input type="radio" name="res" checked={resolution === "store_credit"} onChange={() => setResolution("store_credit")} data-testid="portal-res-credit" />
                  Store credit{bonus ? ` (+${bonus}% bonus)` : ""}</label>
              )}
              {info.allow_exchange && (
                <label className="flex gap-2"><input type="radio" name="res" checked={resolution === "exchange"} onChange={() => setResolution("exchange")} data-testid="portal-res-exchange" />
                  Exchange for another item</label>
              )}
              <label className="flex gap-2"><input type="radio" name="res" checked={resolution === "refund"} onChange={() => setResolution("refund")} data-testid="portal-res-refund" />
                Refund to the original payment</label>
              {resolution === "exchange" && (
                <input className={input} placeholder="Item number (SKU) you want instead" aria-label="Exchange item" value={exchangeSku} onChange={(e) => setExchangeSku(e.target.value)} />
              )}
            </fieldset>
            <button className="w-full bg-slate-900 text-white rounded py-2 disabled:opacity-50" data-testid="portal-submit"
              disabled={busy || !Object.values(chosen).some((c) => c.quantity > 0)} onClick={submit}>Register return</button>
          </div>
        )}
      </div>
    </div>
  );
}
