import React from "react";
import { CheckCheck, Download, FileText, HelpCircle, LogOut, Settings, ShieldCheck, Sparkles } from "lucide-react";
import { monthLabel } from "../lib/format";
import NotificationBell from "./NotificationBell";
import AppLauncher from "./AppLauncher";
import HubSearch from "./HubSearch";
import { PRODUCT_UI, ProductIcon, visiblePages } from "../hub/registry";

const HELP = "https://github.com/At2345/Case_study#readme";

// Shared Trading Hub header: product title, product toolbar, help, settings, agent, launcher, notifications.
export default function HubHeader({ user, products, product, page, onNavigate, onLogout, onNotification, onAgent,
  agentOpen, summary, planning }) {
  const meta = products.find((p) => p.id === product) || { name: "Trading Hub" };
  const ui = PRODUCT_UI[product] || {};
  const Icon = ui.icon || ProductIcon;
  const pages = visiblePages(product, user.role);
  const canWrite = user.role === "planner" || user.role === "admin";
  const canCommit = canWrite && summary && !summary.committed && summary.pending_decisions === 0;

  return (
    <header className="border-b border-slate-800 bg-slate-900/80 backdrop-blur px-8 pt-3 sticky top-0 z-50">
      <div className="flex justify-between items-center gap-4 flex-wrap">
        <div className="flex items-center gap-3">
          <span className={`h-9 w-9 rounded-lg flex items-center justify-center text-white ${ui.tone || "bg-slate-600"}`}>
            <Icon className="h-5 w-5" />
          </span>
          <div>
            <h1 className="text-lg font-bold tracking-tight text-white leading-tight" data-testid="product-title">
              <span className="text-slate-400 font-medium">Trading Hub · </span>{meta.name}
            </h1>
            <p className="text-xs text-slate-400">
              {product === "planning" && summary ? (
                <>Last actuals: <span className="text-slate-200 font-semibold">{monthLabel(summary.cutoff)}</span> | Planning from{" "}
                  <span className="text-slate-200 font-semibold">{monthLabel(summary.first_month)}</span> | </>
              ) : null}
              Signed in as <span className="text-indigo-300 font-semibold">{user.username}</span> ({user.role}
              {user.tenant ? ` · ${user.tenant}` : ""})
              {product === "planning" && summary && summary.committed && <span className="ml-2 text-emerald-400 font-semibold">Cycle committed</span>}
            </p>
          </div>
        </div>
        <div className="flex items-center gap-2">
          {product === "planning" && planning && (
            <div className="flex items-center gap-2 mr-2">
              <span className="hidden xl:flex items-center gap-2 bg-slate-800/80 px-3 py-1.5 rounded-lg border border-slate-700 text-xs">
                <ShieldCheck className="h-4 w-4 text-emerald-400" /> Audit ledger: insert-only
              </span>
              <button data-testid="briefing-pdf-btn" onClick={planning.onBriefing} className="px-3 py-2 bg-slate-800 hover:bg-slate-700 border border-slate-700 text-xs font-semibold rounded-lg flex items-center gap-2">
                <FileText className="h-4 w-4" /> Executive briefing
              </button>
              <button data-testid="export-draft-btn" onClick={planning.onExport} className="px-3 py-2 bg-slate-800 hover:bg-slate-700 border border-slate-700 text-xs font-semibold rounded-lg flex items-center gap-2">
                <Download className="h-4 w-4" /> Export draft plan
              </button>
              {canWrite && (
                <button data-testid="commit-consensus-btn" onClick={planning.onCommit} disabled={!canCommit || planning.committing}
                  title={canCommit ? "Commit the consensus plan" : "Decide every exception first"}
                  className="px-4 py-2 bg-indigo-600 hover:bg-indigo-500 disabled:opacity-40 text-white text-xs font-semibold rounded-lg flex items-center gap-2">
                  <CheckCheck className="h-4 w-4" /> Commit consensus
                </button>
              )}
            </div>
          )}
          <HubSearch onNavigate={onNavigate} />
          <a href={HELP} target="_blank" rel="noreferrer" aria-label="Help" className="p-2 rounded-full text-slate-300 hover:bg-slate-800">
            <HelpCircle className="h-5 w-5" />
          </a>
          <button aria-label="Settings" data-testid="settings-button"
            onClick={() => onNavigate("/admin/products")}
            disabled={user.role !== "admin"} title={user.role === "admin" ? "Products, API keys, sharing" : "Settings are managed by your admin"}
            className="p-2 rounded-full text-slate-300 hover:bg-slate-800 disabled:opacity-40">
            <Settings className="h-5 w-5" />
          </button>
          <button aria-label="Operations agent" data-testid="agent-button" onClick={onAgent}
            className={`p-2 rounded-full hover:bg-slate-800 ${agentOpen ? "bg-slate-800 text-fuchsia-300" : "text-fuchsia-300"}`}>
            <Sparkles className="h-5 w-5" />
          </button>
          <AppLauncher products={products} current={product} onOpen={(id) => onNavigate(`/${id}`)} />
          <NotificationBell onNavigate={onNotification} />
          <button onClick={onLogout} aria-label="Sign out" className="p-2 text-slate-400 hover:text-white">
            <LogOut className="h-4 w-4" />
          </button>
        </div>
      </div>
      <nav className="flex gap-1 mt-2 overflow-x-auto" aria-label={`${meta.name} sections`}>
        {pages.map((p) => (
          <button key={p.id} data-testid={`nav-${p.nav || p.id}`} onClick={() => onNavigate(`/${product}/${p.id}`)}
            className={`px-3 py-2 text-sm font-semibold border-b-2 transition-colors whitespace-nowrap ${page === p.id ? "border-indigo-400 text-white" : "border-transparent text-slate-400 hover:text-slate-200"}`}>
            {p.label}
          </button>
        ))}
      </nav>
    </header>
  );
}
