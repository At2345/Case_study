const BASE = (import.meta.env && (import.meta.env.REACT_APP_BACKEND_URL || import.meta.env.VITE_API_URL)) || "";
const TOKEN_KEY = "sop_token";
const USER_KEY = "sop_user";

export class ApiError extends Error {
  constructor(status, message) {
    super(message);
    this.status = status;
  }
}

let unauthorizedHandler = () => {};
export const onUnauthorized = (fn) => {
  unauthorizedHandler = fn;
};

export const getToken = () => sessionStorage.getItem(TOKEN_KEY);
export const getStoredUser = () => {
  try {
    return JSON.parse(sessionStorage.getItem(USER_KEY));
  } catch {
    return null;
  }
};
export const clearSession = () => {
  sessionStorage.removeItem(TOKEN_KEY);
  sessionStorage.removeItem(USER_KEY);
};

export const detailToMessage = (detail) => {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) return detail.map((d) => d.msg || JSON.stringify(d)).join("; ");
  return "Request failed";
};

async function request(path, { method = "GET", body, raw = false } = {}) {
  const headers = {};
  const token = getToken();
  if (token) headers.Authorization = `Bearer ${token}`;
  if (body !== undefined) headers["Content-Type"] = "application/json";
  let res;
  try {
    res = await fetch(`${BASE}${path}`, { method, headers, body: body !== undefined ? JSON.stringify(body) : undefined });
  } catch {
    throw new ApiError(0, "Cannot reach the API. Is the backend running?");
  }
  if (res.status === 401 && path !== "/api/v1/auth/login") {
    clearSession();
    unauthorizedHandler();
  }
  if (!res.ok) {
    let detail = null;
    try {
      detail = (await res.json()).detail;
    } catch {
      /* non-JSON error body */
    }
    throw new ApiError(res.status, detailToMessage(detail));
  }
  return raw ? res : res.json();
}

const qs = (params) => {
  const p = new URLSearchParams();
  Object.entries(params || {}).forEach(([k, v]) => {
    if (v !== undefined && v !== null && v !== "") p.set(k, v);
  });
  const s = p.toString();
  return s ? `?${s}` : "";
};

export const api = {
  async login(username, password) {
    const data = await request("/api/v1/auth/login", { method: "POST", body: { username, password } });
    const user = { username: data.username, role: data.role, tenant: data.tenant };
    sessionStorage.setItem(TOKEN_KEY, data.access_token);
    sessionStorage.setItem(USER_KEY, JSON.stringify(user));
    return user;
  },
  logout: clearSession,
  summary: () => request("/api/v1/summary"),
  exceptions: (params) => request(`/api/v1/exceptions${qs(params)}`),
  item: (id) => request(`/api/v1/items/${id}`),
  narrative: (id) => request(`/api/v1/items/${id}/narrative`, { method: "POST" }),
  override: (payload) => request("/api/v1/override", { method: "POST", body: payload }),
  reasonCodes: () => request("/api/v1/reason-codes"),
  allocate: (payload) => request("/api/v1/allocation/simulate", { method: "POST", body: payload }),
  fva: (groupBy = "planner_id") => request(`/api/v1/fva${qs({ group_by: groupBy })}`),
  commit: (cutoff) => request(`/api/v1/cycles/${cutoff}/commit`, { method: "POST" }),
  otif: (limit = 50) => request(`/api/v1/otif${qs({ limit })}`),
  disaggregate: (payload) => request("/api/v1/disaggregate", { method: "POST", body: payload }),
  dynamicForecast: (itemId, method = "auto") => request(`/api/v1/forecast/items/${itemId}${qs({ method })}`),
  agenticForecast: (itemId, method = "auto") => request(`/api/v1/forecast/items/${itemId}/agentic${qs({ method })}`),
  safetyStock: (params) => request(`/api/v1/inventory/safety-stock${qs(params)}`),
  runs: () => request("/api/v1/cycles/runs"),
  runDetail: (runId) => request(`/api/v1/cycles/runs/${runId}`),
  rerunNode: (runId, node) => request("/api/v1/admin/cycles/rerun-node", { method: "POST", body: { run_id: runId, node } }),
  riskFlags: () => request("/api/v1/supply/risk-flags"),
  cycleAgentActions: () => request("/api/v1/cycles/agent-actions"),
  runCycle: () => request("/api/v1/admin/cycles/run", { method: "POST" }),
  reload: () => request("/api/v1/admin/reload", { method: "POST" }),
  autopilot: (segment = "channel") => request(`/api/v1/fva/autopilot${qs({ segment })}`),
  applyAutopilot: (body) => request("/api/v1/fva/autopilot/apply", { method: "POST", body }),
  overrides: (limit = 200) => request(`/api/v1/overrides${qs({ limit })}`),
  auditVerify: () => request("/api/v1/audit/verify"),
  assistantHistory: () => request("/api/v1/assistant/history"),
  assistantClear: () => request("/api/v1/assistant/history", { method: "DELETE" }),
  async assistantStream(question, onDelta, onActions, onMeta, onSuggestions) {
    const res = await request("/api/v1/assistant/stream", { method: "POST", body: { question }, raw: true });
    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buf = "";
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buf += decoder.decode(value, { stream: true });
      const events = buf.split("\n\n");
      buf = events.pop();
      for (const ev of events) {
        const line = ev.trim();
        if (!line.startsWith("data:")) continue;
        const msg = JSON.parse(line.slice(5));
        if (msg.error) throw new ApiError(503, msg.error);
        if (msg.delta) onDelta(msg.delta);
        if (msg.actions && onActions) onActions(msg.actions);
        if (msg.suggestions && onSuggestions) onSuggestions(msg.suggestions);
        if (onMeta && (msg.tier || msg.sources)) onMeta({ tier: msg.tier, sources: msg.sources });
      }
    }
  },
  schedules: () => request("/api/v1/schedules"),
  updateSchedule: (job, body) => request(`/api/v1/admin/schedules/${job}`, { method: "PUT", body }),
  notifications: () => request("/api/v1/notifications"),
  readNotification: (id) => request(`/api/v1/notifications/${id}/read`, { method: "POST" }),
  readAllNotifications: () => request("/api/v1/notifications/read-all", { method: "POST" }),
  tasks: () => request("/api/v1/tasks"),
  runTask: (id) => request(`/api/v1/tasks/${id}/run`, { method: "POST" }),
  mcpServers: () => request("/api/v1/mcp/servers"),
  biStatus: () => request("/api/v1/bi/status"),
  biDashboard: () => request("/api/v1/bi/dashboard"),
  biDashboardExceptions: (params) => request(`/api/v1/bi/dashboard/exceptions${qs(params)}`),
  biKpiTree: () => request("/api/v1/bi/kpi-tree"),
  biMetrics: () => request("/api/v1/bi/metrics"),
  biDiagnostics: (series) => request(`/api/v1/bi/diagnostics${qs({ series })}`),
  biContracts: () => request("/api/v1/bi/contracts"),
  biFinops: (days) => request(`/api/v1/bi/finops${qs({ days })}`),
  biServing: (days) => request(`/api/v1/bi/serving${qs({ days })}`),
  biTransport: (tables) => request(`/api/v1/bi/transport${qs({ tables: (tables || []).join(",") })}`),
  biExportColumnar: async (table, format) => {
    const res = await request(`/api/v1/bi/export/columnar${qs({ table, format })}`, { raw: true });
    return res.blob();
  },
  biAnnotations: (params) => request(`/api/v1/bi/annotations${qs(params)}`),
  biAnnotate: (body) => request("/api/v1/bi/annotations", { method: "POST", body }),
  biActions: () => request("/api/v1/bi/actions"),
  biProposeAction: (body) => request("/api/v1/bi/actions", { method: "POST", body }),
  biDecideAction: (id, body) => request(`/api/v1/bi/actions/${id}/decide`, { method: "POST", body }),
  biWritebackVerify: () => request("/api/v1/bi/writeback/verify"),
  biAsk: (question) => request("/api/v1/bi/ask", { method: "POST", body: { question } }),
  biExport: () => request("/api/v1/bi/export", { method: "POST" }),
  createMcpServer: (body) => request("/api/v1/mcp/servers", { method: "POST", body }),
  updateMcpServer: (id, body) => request(`/api/v1/mcp/servers/${id}`, { method: "PUT", body }),
  deleteMcpServer: (id) => request(`/api/v1/mcp/servers/${id}`, { method: "DELETE" }),
  testMcpServer: (id) => request(`/api/v1/mcp/servers/${id}/test`, { method: "POST" }),
  mcpCalls: (limit = 50) => request(`/api/v1/mcp/calls${qs({ limit })}`),
  scenarios: () => request("/api/v1/scenarios"),
  generateScenario: (prompt) => request("/api/v1/scenarios/generate", { method: "POST", body: { prompt } }),
  scenarioSuggestions: () => request("/api/v1/scenarios/suggestions"),
  createScenario: (body) => request("/api/v1/scenarios", { method: "POST", body }),
  updateScenario: (id, body) => request(`/api/v1/scenarios/${id}`, { method: "PUT", body }),
  deleteScenario: (id) => request(`/api/v1/scenarios/${id}`, { method: "DELETE" }),
  compareScenarios: (ids) => request(`/api/v1/scenarios/compare${qs({ ids: ids.join(",") })}`),
  promoteScenario: (id) => request(`/api/v1/scenarios/${id}/promote`, { method: "POST" }),
  workflowNodeTypes: () => request("/api/v1/workflows/node-types"),
  workflows: () => request("/api/v1/workflows"),
  workflow: (id, version) => request(`/api/v1/workflows/${encodeURIComponent(id)}${qs({ version })}`),
  validateWorkflow: (spec) => request("/api/v1/workflows/validate", { method: "POST", body: spec }),
  saveWorkflow: (spec) => request("/api/v1/workflows", { method: "POST", body: spec }),
  startWorkflowRun: (id, body) => request(`/api/v1/workflows/${encodeURIComponent(id)}/runs`, { method: "POST", body }),
  workflowRuns: (params) => request(`/api/v1/workflow-runs${qs(params)}`),
  workflowRun: (runId) => request(`/api/v1/workflow-runs/${encodeURIComponent(runId)}`),
  approveWorkflowRun: (runId, body) => request(`/api/v1/workflow-runs/${encodeURIComponent(runId)}/approve`, { method: "POST", body }),
  workflowRunLedger: (runId) => request(`/api/v1/workflow-runs/${encodeURIComponent(runId)}/decisions`),
  recordWorkflowOutcome: (runId, body) => request(`/api/v1/workflow-runs/${encodeURIComponent(runId)}/outcomes`, { method: "POST", body }),
  workflowPerformance: () => request("/api/v1/workflows-performance"),
  workflowTemplates: () => request("/api/v1/workflows-templates"),
  coverQuote: (body) => request("/api/v1/cover/quotes", { method: "POST", body }),
  coverQuotes: (limit = 20) => request(`/api/v1/cover/quotes${qs({ limit })}`),
  bindCoverQuote: (id, body) => request(`/api/v1/cover/quotes/${encodeURIComponent(id)}/bind`, { method: "POST", body }),
  coverPolicies: () => request("/api/v1/cover/policies"),
  coverPortfolio: () => request("/api/v1/cover/portfolio"),
  observeCoverPolicy: (id, body) => request(`/api/v1/cover/policies/${encodeURIComponent(id)}/observations`, { method: "POST", body }),
  items: (q) => request(`/api/v1/commerce/items${qs({ q })}`),
  saveItem: (body) => request("/api/v1/commerce/items", { method: "POST", body }),
  deleteItem: (sku) => request(`/api/v1/commerce/items/${encodeURIComponent(sku)}`, { method: "DELETE" }),
  importItems: () => request("/api/v1/commerce/items-import", { method: "POST" }),
  suppliers: () => request("/api/v1/commerce/suppliers"),
  saveSupplier: (body) => request("/api/v1/commerce/suppliers", { method: "POST", body }),
  receipts: () => request("/api/v1/commerce/receipts"),
  purchaseOrders: (status) => request(`/api/v1/commerce/purchase-orders${qs({ status })}`),
  createPurchaseOrder: (body) => request("/api/v1/commerce/purchase-orders", { method: "POST", body }),
  sendPurchaseOrder: (id) => request(`/api/v1/commerce/purchase-orders/${encodeURIComponent(id)}/send`, { method: "POST" }),
  cancelPurchaseOrder: (id) => request(`/api/v1/commerce/purchase-orders/${encodeURIComponent(id)}/cancel`, { method: "POST" }),
  receivePurchaseOrder: (id, body) => request(`/api/v1/commerce/purchase-orders/${encodeURIComponent(id)}/receive`, { method: "POST", body }),
  customers: (q) => request(`/api/v1/commerce/customers${qs({ q })}`),
  customer: (key) => request(`/api/v1/commerce/customers/${encodeURIComponent(key)}`),
  eraseCustomer: (key) => request(`/api/v1/commerce/customers/${encodeURIComponent(key)}`, { method: "DELETE" }),
  orderInbox: (status) => request(`/api/v1/commerce/orders${qs({ status })}`),
  routeOrder: (key, warehouseId) => request(`/api/v1/commerce/orders/${encodeURIComponent(key)}/route`, { method: "POST", body: warehouseId ? { warehouse_id: warehouseId } : {} }),
  shipOrder: (key, body) => request(`/api/v1/commerce/orders/${encodeURIComponent(key)}/ship`, { method: "POST", body }),
  cancelOrder: (key) => request(`/api/v1/commerce/orders/${encodeURIComponent(key)}/cancel`, { method: "POST" }),
  warehouses: () => request("/api/v1/commerce/warehouses"),
  saveWarehouse: (body) => request("/api/v1/commerce/warehouses", { method: "POST", body }),
  saveRouting: (body) => request("/api/v1/commerce/routing", { method: "PUT", body }),
  priceRules: () => request("/api/v1/commerce/pricing/rules"),
  savePriceRule: (body) => request("/api/v1/commerce/pricing/rules", { method: "POST", body }),
  deletePriceRule: (id) => request(`/api/v1/commerce/pricing/rules/${encodeURIComponent(id)}`, { method: "DELETE" }),
  saveFees: (body) => request("/api/v1/commerce/pricing/fees", { method: "PUT", body }),
  priceProposals: () => request("/api/v1/commerce/pricing/proposals"),
  applyPrices: (keys) => request("/api/v1/commerce/pricing/apply", { method: "POST", body: keys ? { keys } : {} }),
  priceConsistency: () => request("/api/v1/commerce/pricing/consistency"),
  reorder: () => request("/api/v1/commerce/reorder"),
  saveReorderSettings: (body) => request("/api/v1/commerce/reorder/settings", { method: "PUT", body }),
  reorderPurchaseOrders: (skus) => request("/api/v1/commerce/reorder/purchase-orders", { method: "POST", body: skus ? { skus } : {} }),
  supplierScorecards: () => request("/api/v1/commerce/reorder/scorecards"),
  profit: (days, groupBy) => request(`/api/v1/commerce/profit${qs({ days, group_by: groupBy })}`),
  catalogue: (q, extra = {}) => request(`/api/v1/commerce/catalogue${qs({ q, ...extra })}`),
  catalogueFamilies: () => request("/api/v1/commerce/catalogue-families"),
  saveCatalogueFamily: (body) => request("/api/v1/commerce/catalogue-families", { method: "POST", body }),
  catalogueBulk: (skus, fields, attributes) => request("/api/v1/commerce/catalogue-bulk", { method: "POST", body: { skus, fields, attributes } }),
  catalogueImport: (csv) => request("/api/v1/commerce/catalogue-import", { method: "POST", body: { csv } }),
  catalogueExport: () => request("/api/v1/commerce/catalogue-export", { raw: true }).then((r) => r.text()),
  competitorPrices: () => request("/api/v1/commerce/pricing/competitors"),
  saveCompetitorPrice: (body) => request("/api/v1/commerce/pricing/competitors", { method: "POST", body }),
  importCompetitorPrices: (csv) => request("/api/v1/commerce/pricing/competitors/import", { method: "POST", body: { csv } }),
  refreshCompetitorPrices: () => request("/api/v1/commerce/pricing/competitors/refresh", { method: "POST" }),
  profitCosts: () => request("/api/v1/commerce/profit/costs"),
  saveProfitCosts: (body) => request("/api/v1/commerce/profit/costs", { method: "PUT", body }),
  importAdSpend: (csv) => request("/api/v1/commerce/profit/ad-spend", { method: "POST", body: { csv } }),
  deleteAdSpend: (id) => request(`/api/v1/commerce/profit/ad-spend/${encodeURIComponent(id)}`, { method: "DELETE" }),
  draftDescription: (sku, language) => request(`/api/v1/commerce/catalogue/${encodeURIComponent(sku)}/draft-description`, { method: "POST", body: language ? { language } : {} }),
  saveDescription: (sku, text) => request(`/api/v1/commerce/catalogue/${encodeURIComponent(sku)}/description`, { method: "PUT", body: { text } }),
  returns: (status) => request(`/api/v1/commerce/returns${qs({ status })}`),
  returnsSummary: () => request("/api/v1/commerce/returns-summary"),
  registerReturn: (body) => request("/api/v1/commerce/returns", { method: "POST", body }),
  gradeReturn: (id, grade) => request(`/api/v1/commerce/returns/${encodeURIComponent(id)}/grade`, { method: "POST", body: { grade } }),
  closeReturn: (id, body) => request(`/api/v1/commerce/returns/${encodeURIComponent(id)}/close`, { method: "POST", body }),
  cases: (status) => request(`/api/v1/commerce/cases${qs({ status })}`),
  openCase: (body) => request("/api/v1/commerce/cases", { method: "POST", body }),
  draftCaseReply: (id) => request(`/api/v1/commerce/cases/${encodeURIComponent(id)}/draft`, { method: "POST" }),
  replyCase: (id, text) => request(`/api/v1/commerce/cases/${encodeURIComponent(id)}/reply`, { method: "POST", body: { text } }),
  closeCase: (id) => request(`/api/v1/commerce/cases/${encodeURIComponent(id)}/close`, { method: "POST" }),
  stock: (warehouseId) => request(`/api/v1/commerce/stock${qs({ warehouse_id: warehouseId })}`),
  stockMoves: (params = {}) => request(`/api/v1/commerce/stock/moves${qs(params)}`),
  adjustStock: (body) => request("/api/v1/commerce/stock/adjust", { method: "POST", body }),
  countStock: (body) => request("/api/v1/commerce/stock/count", { method: "POST", body }),
  transferStock: (body) => request("/api/v1/commerce/stock/transfer", { method: "POST", body }),
  stockOpening: (warehouseId) => request("/api/v1/commerce/stock/opening", { method: "POST", body: { warehouse_id: warehouseId } }),
  publishStock: (connectionIds) => request("/api/v1/commerce/stock/publish", { method: "POST", body: connectionIds ? { connection_ids: connectionIds } : {} }),
  forecast: () => request("/api/v1/commerce/forecast"),
  adjustForecast: (body) => request("/api/v1/commerce/forecast/adjust", { method: "PUT", body }),
  promotions: () => request("/api/v1/commerce/promotions"),
  savePromotion: (body) => request("/api/v1/commerce/promotions", { method: "POST", body }),
  deletePromotion: (id) => request(`/api/v1/commerce/promotions/${encodeURIComponent(id)}`, { method: "DELETE" }),
  releaseOrder: (key) => request(`/api/v1/commerce/orders/${encodeURIComponent(key)}/release`, { method: "POST" }),
  batchOrders: (keys, action, carrier) => request("/api/v1/commerce/orders-batch", { method: "POST", body: { keys, action, ...(carrier ? { carrier } : {}) } }),
  orderRules: () => request("/api/v1/commerce/order-rules"),
  saveOrderRule: (body) => request("/api/v1/commerce/order-rules", { method: "POST", body }),
  deleteOrderRule: (id) => request(`/api/v1/commerce/order-rules/${encodeURIComponent(id)}`, { method: "DELETE" }),
  picklist: (warehouseId) => request(`/api/v1/commerce/picklist${qs({ warehouse_id: warehouseId })}`),
  packingSlips: (keys) => request("/api/v1/commerce/packing-slips", { method: "POST", body: { keys } }),
  scoredCustomers: (params = {}) => request(`/api/v1/commerce/customers-scored${qs(params)}`),
  customerSegments: () => request("/api/v1/commerce/customers-segments"),
  saveCustomerProfile: (key, body) => request(`/api/v1/commerce/customers/${encodeURIComponent(key)}/profile`, { method: "PUT", body }),
  caseMacros: () => request("/api/v1/commerce/cases-macros"),
  saveCaseMacro: (body) => request("/api/v1/commerce/cases-macros", { method: "POST", body }),
  deleteCaseMacro: (id) => request(`/api/v1/commerce/cases-macros/${encodeURIComponent(id)}`, { method: "DELETE" }),
  applyCaseMacro: (cid, mid) => request(`/api/v1/commerce/cases/${encodeURIComponent(cid)}/macro/${encodeURIComponent(mid)}`, { method: "POST" }),
  caseAction: (cid, action, sku) => request(`/api/v1/commerce/cases/${encodeURIComponent(cid)}/action`, { method: "POST", body: { action, ...(sku ? { sku } : {}) } }),
  caseSettings: () => request("/api/v1/commerce/cases-settings"),
  saveCaseSettings: (body) => request("/api/v1/commerce/cases-settings", { method: "PUT", body }),
  receiveReturn: (id) => request(`/api/v1/commerce/returns/${encodeURIComponent(id)}/receive`, { method: "POST" }),
  returnPolicy: () => request("/api/v1/commerce/returns-policy"),
  saveReturnPolicy: (body) => request("/api/v1/commerce/returns-policy", { method: "PUT", body }),
  rotateReturnPortal: () => request("/api/v1/commerce/returns-policy/rotate", { method: "POST" }),
  portalInfo: (token) => request(`/api/v1/public/returns/${encodeURIComponent(token)}`),
  portalLookup: (token, body) => request(`/api/v1/public/returns/${encodeURIComponent(token)}/lookup`, { method: "POST", body }),
  portalRequest: (token, body) => request(`/api/v1/public/returns/${encodeURIComponent(token)}/request`, { method: "POST", body }),
  productOverview: (product) => request(`/api/v1/commerce/overview/${encodeURIComponent(product)}`),
  hubSearch: (q) => request(`/api/v1/hub/search${qs({ q })}`),
  demoStatus: () => request("/api/v1/admin/demo"),
  loadDemo: () => request("/api/v1/admin/demo", { method: "POST" }),
  removeDemo: () => request("/api/v1/admin/demo", { method: "DELETE" }),
  itemsFromPlanning: () => request("/api/v1/commerce/items-from-planning", { method: "POST" }),
  hubProducts: () => request("/api/v1/hub/products"),
  adminHubProducts: () => request("/api/v1/admin/hub/products"),
  setHubProduct: (id, enabled) => request(`/api/v1/admin/hub/products/${encodeURIComponent(id)}`, { method: "PUT", body: { enabled } }),
  channelTypes: () => request("/api/v1/channels/types"),
  channelConnections: () => request("/api/v1/channels/connections"),
  addChannelConnection: (body) => request("/api/v1/channels/connections", { method: "POST", body }),
  updateChannelConnection: (id, body) => request(`/api/v1/channels/connections/${encodeURIComponent(id)}`, { method: "PATCH", body }),
  deleteChannelConnection: (id) => request(`/api/v1/channels/connections/${encodeURIComponent(id)}`, { method: "DELETE" }),
  testChannelConnection: (id) => request(`/api/v1/channels/connections/${encodeURIComponent(id)}/test`, { method: "POST" }),
  syncChannelConnection: (id) => request(`/api/v1/channels/connections/${encodeURIComponent(id)}/sync`, { method: "POST" }),
  channelInventory: () => request("/api/v1/channels/inventory"),
  channelOrders: (limit = 50) => request(`/api/v1/channels/orders${qs({ limit })}`),
  channelEvents: (limit = 50) => request(`/api/v1/channels/events${qs({ limit })}`),
  agentStatus: () => request("/api/v1/agents/status"),
  askAgent: (question) => request("/api/v1/agents/ask", { method: "POST", body: { question } }),
  agentProposals: (status) => request(`/api/v1/agents/proposals${qs({ status })}`),
  decideAgentProposal: (id, approved) => request(`/api/v1/agents/proposals/${encodeURIComponent(id)}/decide`, { method: "POST", body: { approved } }),
  apiKeys: () => request("/api/v1/admin/api-keys"),
  createApiKey: (body) => request("/api/v1/admin/api-keys", { method: "POST", body }),
  revokeApiKey: (id) => request(`/api/v1/admin/api-keys/${encodeURIComponent(id)}`, { method: "DELETE" }),
  workflowSettings: () => request("/api/v1/admin/workflows-settings"),
  updateWorkflowSettings: (body) => request("/api/v1/admin/workflows-settings", { method: "PUT", body }),
  coverLots: () => request("/api/v1/cover/lots"),
  bidCoverLot: (id, body) => request(`/api/v1/cover/lots/${encodeURIComponent(id)}/bids`, { method: "POST", body }),
  awardCoverLot: (id) => request(`/api/v1/cover/lots/${encodeURIComponent(id)}/award`, { method: "POST" }),
  settleCoverPolicy: (id, body) => request(`/api/v1/cover/policies/${encodeURIComponent(id)}/settle`, { method: "POST", body }),
  draftWorkflow: (description) => request("/api/v1/workflows/draft", { method: "POST", body: { description } }),
  installWorkflowTemplate: (id, body) => request(`/api/v1/workflows-templates/${encodeURIComponent(id)}/install`, { method: "POST", body }),
  async briefing() {
    const res = await request("/api/v1/export/briefing.pdf", { raw: true });
    return res.blob();
  },
  async exportDraft() {
    const res = await request("/api/v1/export/consensus", { raw: true });
    return res.blob();
  },
};
