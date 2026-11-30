import React, { Suspense, lazy, useCallback, useEffect, useState } from "react";
import Login from "./components/Login";
import HubHeader from "./components/HubHeader";
import AgentDrawer from "./components/AgentDrawer";
import HubProductsPage from "./pages/HubProductsPage";
import { BUILT } from "./hub/registry";
import { pathFor, resolve } from "./hub/routes";
import SummaryCards from "./components/SummaryCards";
import QualityBanner from "./components/QualityBanner";
import ExceptionTable from "./components/ExceptionTable";
import DetailPanel from "./components/DetailPanel";
import ScorecardPage from "./pages/ScorecardPage";
import SupplyRiskPage from "./pages/SupplyRiskPage";
import OperationsPage from "./pages/OperationsPage";
import CopilotPage from "./pages/CopilotPage";
import ScenariosPage from "./pages/ScenariosPage";
import McpPage from "./pages/McpPage";
import BiPage from "./pages/BiPage";
import CoverPage from "./pages/CoverPage";
import ChannelsPage from "./pages/ChannelsPage";
import IntegrationsPage from "./pages/IntegrationsPage";
import ErpPage from "./pages/ErpPage";
import CrmPage from "./pages/CrmPage";
import OrdersPage from "./pages/OrdersPage";
import PricingPage from "./pages/PricingPage";
import PurchasingPage from "./pages/PurchasingPage";
import ProfitPage from "./pages/ProfitPage";
import CataloguePage from "./pages/CataloguePage";
import ReturnsPage from "./pages/ReturnsPage";
import ServicePage from "./pages/ServicePage";
import OverviewPage from "./pages/OverviewPage";
import StockPage from "./pages/StockPage";
import DemandPage from "./pages/DemandPage";
import OrderRulesPage from "./pages/OrderRulesPage";
import PickPage from "./pages/PickPage";
import SegmentsPage from "./pages/SegmentsPage";
import ServiceSetupPage from "./pages/ServiceSetupPage";
import ReturnPortalSettings from "./pages/ReturnPortalSettings";
import FamiliesPage from "./pages/FamiliesPage";
import CompetitorsPage from "./pages/CompetitorsPage";
import CostsPage from "./pages/CostsPage";
import DemoPanel from "./components/DemoPanel";

// React Flow is large; load the editor only when the Workflows tab is opened.
const WorkflowsPage = lazy(() => import("./pages/WorkflowsPage"));
import { api, getStoredUser, getToken, onUnauthorized } from "./services/api";

const DEFAULT_FILTERS = { state: "EXCEPTION_REVIEW", channel: "", risk_type: "", pending: "", limit: 50, offset: 0 };

export default function App() {
  const [user, setUser] = useState(getToken() ? getStoredUser() : null);
  const [summary, setSummary] = useState(null);
  const [queue, setQueue] = useState(null);
  const [reasonCodes, setReasonCodes] = useState(null);
  const [filters, setFilters] = useState(DEFAULT_FILTERS);
  const [selectedId, setSelectedId] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const [notice, setNotice] = useState(null);
  const [committing, setCommitting] = useState(false);
  const [products, setProducts] = useState([]);
  const [route, setRoute] = useState(() => resolve(window.location.pathname));
  const [agentOpen, setAgentOpen] = useState(false);
  const [scenarioPrompt, setScenarioPrompt] = useState("");

  // navigate("/channels"), navigate("/planning/scenarios") or a legacy tab name such as "scenarios"
  const navigate = useCallback((target) => {
    const next = resolve(target, products.map((p) => p.id));
    if (!next.product) return;
    const path = pathFor(next.product, next.page);
    if (path !== window.location.pathname) window.history.pushState({}, "", path);
    setRoute(next);
  }, [products]);
  const setPage = navigate; // older code paths navigate by tab name

  useEffect(() => {
    if (!user) return;
    api.hubProducts().then((r) => setProducts(r.products.filter((p) => BUILT.has(p.id))))
      .catch((e) => setError(e.message));
  }, [user]);

  useEffect(() => {
    if (!products.length) return;
    const ids = products.map((p) => p.id);
    const current = resolve(window.location.pathname, ids);
    const path = pathFor(current.product, current.page);
    if (path !== window.location.pathname) window.history.replaceState({}, "", path);
    setRoute(current);
    const onPop = () => setRoute(resolve(window.location.pathname, ids));
    window.addEventListener("popstate", onPop);
    return () => window.removeEventListener("popstate", onPop);
  }, [products]);
  const [operationsRunId, setOperationsRunId] = useState(null);

  const logout = useCallback(() => {
    api.logout();
    setUser(null);
    setSummary(null);
    setQueue(null);
    setSelectedId(null);
  }, []);

  useEffect(() => onUnauthorized(logout), [logout]);

  const refreshQueue = useCallback(async () => {
    setLoading(true);
    try {
      const q = await api.exceptions(filters);
      setQueue(q);
      setError(null);
      setSelectedId((cur) => (cur === null && q.items.length ? q.items[0].item_id : cur));
    } catch (e) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  }, [filters]);

  const refreshSummary = useCallback(async () => {
    try {
      setSummary(await api.summary());
    } catch (e) {
      setError(e.message);
    }
  }, []);

  useEffect(() => {
    if (!user) return;
    refreshSummary();
    api.reasonCodes().then(setReasonCodes).catch((e) => setError(e.message));
  }, [user, refreshSummary]);

  useEffect(() => {
    if (user) refreshQueue();
  }, [user, refreshQueue]);

  const onChanged = () => {
    refreshSummary();
    refreshQueue();
  };

  const download = async (fetchBlob, name) => {
    try {
      const blob = await fetchBlob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = name;
      a.click();
      URL.revokeObjectURL(url);
    } catch (e) {
      setError(e.message);
    }
  };
  const cutoff = summary ? summary.cutoff : "draft";
  const exportDraft = () => download(api.exportDraft, `consensus_${cutoff}_draft.csv`);
  const briefing = () => download(api.briefing, `sop_briefing_${cutoff}.pdf`);

  const commit = async () => {
    if (!summary || !window.confirm("Commit the consensus plan? Decisions will be closed for this cycle.")) return;
    setCommitting(true);
    try {
      const r = await api.commit(summary.cutoff);
      setNotice(`Consensus committed: ${r.items.toLocaleString("en-GB")} items written to ${r.path}`);
      onChanged();
    } catch (e) {
      setError(e.message);
    } finally {
      setCommitting(false);
    }
  };

  const navigateAction = (action) => {
    if (action.type === "scenario_prompt") {
      setScenarioPrompt(action.prompt);
      setPage("scenarios");
      setNotice("Scenario prompt loaded. Generate an editable draft when ready.");
      return;
    }
    if (action.type === "apply_autopilot") {
      setPage("scorecard");
      setNotice("Opened FVA & audit. Review the autopilot recommendation before applying.");
      return;
    }
    if (action.type === "review_phasing") {
      setPage("supply");
      setNotice("Opened Supply & Risk for delivery phasing review.");
      return;
    }
    if (action.type === "view_operation") {
      setOperationsRunId(action.run_id || null);
      setPage("operations");
      setNotice(action.title ? `${action.title}: ${action.detail || ""}`.trim() : "Opened the Operations page.");
      return;
    }
    if (action.filters) {
      setFilters({ ...DEFAULT_FILTERS, ...action.filters });
      setPage("workbench");
      setNotice("Opened the workbench queue filtered to the selected risk flag.");
      return;
    }
    if (action.item_id) {
      setSelectedId(action.item_id);
      setPage("workbench");
      setNotice(action.title ? `${action.title}: ${action.detail || ""}`.trim() : `Opened item ${action.item_id} in the workbench.`);
    }
  };

  const handleNotification = (n) => {
    if (!n) return;
    if (n.run_id) setOperationsRunId(n.run_id);
    navigate(n.link || "operations"); // legacy link names ("workflows", "cover", ...) resolve to products
  };

  if (!user) return <Login onLoggedIn={setUser} />;
  if (!products.length || !route.product) {
    return <div className="min-h-screen bg-slate-950 text-slate-400 flex items-center justify-center text-sm">
      {error || "Loading Trading Hub…"}</div>;
  }

  const at = `${route.product}/${route.page}`;
  const isAdmin = user.role === "admin";
  return (
    <div className="min-h-screen bg-slate-950 text-slate-100 flex flex-col font-sans">
      <HubHeader user={user} products={products} product={route.product} page={route.page} onNavigate={navigate}
        onLogout={logout} onNotification={handleNotification} onAgent={() => setAgentOpen((o) => !o)} agentOpen={agentOpen}
        summary={summary} planning={{ onExport: exportDraft, onCommit: commit, onBriefing: briefing, committing }} />
      <AgentDrawer open={agentOpen} role={user.role} onClose={() => setAgentOpen(false)} onError={setError} />
      {route.product === "planning" && summary && <QualityBanner warnings={summary.quality_warnings} />}
      {notice && <div className="mx-8 mt-4 bg-emerald-950/50 border border-emerald-800 text-emerald-200 rounded-lg px-4 py-3 text-xs">{notice}</div>}
      {error && <div role="alert" className="mx-8 mt-4 bg-rose-950/50 border border-rose-800 text-rose-200 rounded-lg px-4 py-3 text-xs">{error}</div>}
      {at === "audit/fva" && <ScorecardPage role={user.role} />}
      {at === "planning/supply" && <SupplyRiskPage onNavigateAction={navigateAction} />}
      {at === "operations/runs" && <OperationsPage role={user.role} onReloaded={onChanged} onNavigateAction={navigateAction} initialRunId={operationsRunId} />}
      {(at === "planning/demand" || at === "planning/promotions") && <DemandPage key={route.page} page={route.page} role={user.role} />}
      {at === "planning/copilot" && <CopilotPage onNavigateAction={navigateAction} />}
      {at === "operations/mcp" && isAdmin && <McpPage role={user.role} />}
      {at === "bi/dashboards" && <BiPage role={user.role} />}
      {at === "cover/quotes" && <CoverPage role={user.role} />}
      {at === "channels/connections" && <ChannelsPage role={user.role} />}
      {route.page === "overview" && <OverviewPage key={route.product} product={route.product} role={user.role} onNavigate={navigate} />}
      {(at === "erp/stock" || at === "erp/moves") && <StockPage key={route.page} page={route.page} role={user.role} />}
      {route.product === "erp" && !["overview", "stock", "moves"].includes(route.page) && <ErpPage key={route.page} page={route.page} role={user.role} />}
      {at === "crm/segments" && <SegmentsPage />}
      {at === "crm/replies" && <ServiceSetupPage role={user.role} />}
      {at === "returns/portal" && <ReturnPortalSettings role={user.role} />}
      {route.product === "crm" && ["customers", "service"].includes(route.page) && <CrmPage page={route.page} role={user.role} extra={route.page === "service" ? <ServicePage role={user.role} /> : null} />}
      {at === "orders/rules" && <OrderRulesPage role={user.role} />}
      {at === "orders/pick" && <PickPage role={user.role} />}
      {route.product === "orders" && ["inbox", "routing"].includes(route.page) && <OrdersPage key={route.page} page={route.page} role={user.role} />}
      {route.product === "pricing" && ["rules", "consistency"].includes(route.page) && <PricingPage key={route.page} page={route.page} role={user.role} />}
      {route.product === "purchasing" && route.page !== "overview" && <PurchasingPage key={route.page} page={route.page} role={user.role} />}
      {at === "profit/margins" && <ProfitPage />}
      {at === "catalogue/products" && <CataloguePage role={user.role} />}
      {at === "catalogue/families" && <FamiliesPage role={user.role} />}
      {at === "pricing/competitors" && <CompetitorsPage role={user.role} />}
      {at === "profit/costs" && <CostsPage role={user.role} />}
      {at === "returns/register" && <ReturnsPage role={user.role} />}
      {at === "admin/integrations" && isAdmin && <IntegrationsPage />}
      {at === "admin/products" && isAdmin && <div className="px-8 pt-6"><DemoPanel role={user.role} /></div>}
      {at === "admin/products" && isAdmin && <HubProductsPage onChanged={() => api.hubProducts()
        .then((r) => setProducts(r.products.filter((p) => BUILT.has(p.id))))} />}
      {at === "automate/playbooks" && (
        <Suspense fallback={<div className="px-8 py-6 text-xs text-slate-400">Loading workflow editor…</div>}>
          <WorkflowsPage role={user.role} />
        </Suspense>
      )}
      {at === "planning/scenarios" && <ScenariosPage user={user} summary={summary} initialPrompt={scenarioPrompt} />}
      {at === "planning/workbench" && <SummaryCards summary={summary} />}
      {at === "planning/workbench" && <main className="flex-1 px-8 pb-8 grid grid-cols-1 lg:grid-cols-12 gap-6">
        <ExceptionTable data={queue} filters={filters} onFilters={setFilters} selectedId={selectedId} onSelect={setSelectedId} loading={loading} />
        <section className="lg:col-span-5 bg-slate-900 border border-slate-800 rounded-xl p-5">
          {selectedId !== null && reasonCodes ? (
            <DetailPanel key={selectedId} itemId={selectedId} reasonCodes={reasonCodes} role={user.role} onChanged={onChanged} />
          ) : (
            <div className="flex-1 flex items-center justify-center text-slate-500 text-xs h-full">Select an item from the queue to start the review.</div>
          )}
          <div className="text-[11px] text-slate-500 pt-3 mt-4 border-t border-slate-800 text-center">
            All decisions are written to the insert-only audit ledger and feed the rolling FVA scorecard.
          </div>
        </section>
      </main>}
    </div>
  );
}
