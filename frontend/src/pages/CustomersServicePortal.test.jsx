import React from "react";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { vi, describe, it, expect, beforeEach } from "vitest";

vi.mock("../services/api", () => ({ api: {
  customerSegments: vi.fn(), scoredCustomers: vi.fn(), customers: vi.fn(), customer: vi.fn(), saveCustomerProfile: vi.fn(), eraseCustomer: vi.fn(),
  cases: vi.fn(), caseMacros: vi.fn(), applyCaseMacro: vi.fn(), caseAction: vi.fn(), draftCaseReply: vi.fn(), replyCase: vi.fn(),
  closeCase: vi.fn(), openCase: vi.fn(), caseSettings: vi.fn(), saveCaseSettings: vi.fn(), saveCaseMacro: vi.fn(), deleteCaseMacro: vi.fn(),
  returnPolicy: vi.fn(), saveReturnPolicy: vi.fn(), rotateReturnPortal: vi.fn(), portalInfo: vi.fn(), portalLookup: vi.fn(), portalRequest: vi.fn(),
  returns: vi.fn(), returnsSummary: vi.fn(), receiveReturn: vi.fn(), channelConnections: vi.fn(),
} }));
import { api } from "../services/api";
import SegmentsPage from "./SegmentsPage";
import CrmPage from "./CrmPage";
import ServicePage from "./ServicePage";
import ServiceSetupPage from "./ServiceSetupPage";
import ReturnPortalSettings from "./ReturnPortalSettings";
import PublicReturnPortal from "./PublicReturnPortal";
import ReturnsPage from "./ReturnsPage";

const CUST = { key: "ann@example.com", name: "Ann Lee", email: "ann@example.com", orders: 6, monetary: 1200, clv_12m: 900, churn_risk: "low",
  segment: "Champions", rfm: { code: "555" }, last_order_at: "2026-11-20T10:00:00Z", tags: ["VIP"], revenue: { EUR: 1200 }, channels: ["c1"], countries: ["DE"] };

describe("CRM segments and customer card", () => {
  beforeEach(() => vi.clearAllMocks());

  it("lists segments and filters customers by segment", async () => {
    api.customerSegments.mockResolvedValue({ customers: 2230, repeat_rate: 0.71, clv_12m: 500000,
      segments: [{ segment: "Champions", customers: 469, revenue_share: 0.56, clv_12m: 300000, high_churn_risk: 0, advice: "Reward them" }] });
    api.scoredCustomers.mockResolvedValue({ customers: [CUST] });
    const user = userEvent.setup();
    render(<SegmentsPage />);
    expect(await screen.findByTestId("segments-kpis")).toHaveTextContent("71%");
    expect(screen.getByTestId("segments-table")).toHaveTextContent("Reward them");
    expect(await screen.findByTestId("segments-customers-table")).toHaveTextContent("5 5 5");
    await user.click(screen.getByTestId("segment-Champions"));
    await waitFor(() => expect(api.scoredCustomers).toHaveBeenLastCalledWith({ segment: "Champions", q: undefined }));
  });

  it("shows insights, timeline and saves tags", async () => {
    api.customers.mockResolvedValue({ customers: [CUST] });
    api.customer.mockResolvedValue({ ...CUST, orders_list: [], cases: [], advice: "Reward them", next_order_expected: "2026-12-10",
      average_order_value: 200, timeline: [{ at: "2026-11-20T10:00:00Z", type: "order", text: "Order W1 · 200 EUR" }] });
    api.saveCustomerProfile.mockResolvedValue({});
    const user = userEvent.setup();
    render(<CrmPage page="customers" role="planner" />);
    await user.click(await screen.findByTestId("crm-open-ann@example.com"));
    expect(await screen.findByTestId("crm-insights")).toHaveTextContent("Champions · 555");
    expect(screen.getByTestId("crm-timeline")).toHaveTextContent("Order W1");
    expect(screen.getByTestId("crm-tags")).toHaveValue("VIP");
    await user.type(screen.getByTestId("crm-tags"), ", wholesale");
    await user.click(screen.getByTestId("crm-tags-save"));
    await waitFor(() => expect(api.saveCustomerProfile).toHaveBeenCalledWith("ann@example.com", { tags: ["VIP", "wholesale"], note: null }));
  });
});

describe("Service inbox and setup", () => {
  beforeEach(() => vi.clearAllMocks());

  it("shows overdue cases, inserts a saved reply and starts a return", async () => {
    api.cases.mockResolvedValue({ cases: [{ id: "k1", subject: "Broken mug", topic: "damaged", priority: "high", tags: ["quality"], status: "open",
      customer_name: "Ann", order_key: "c1:A2", updated_at: "2026-11-29T10:00:00Z", suggested_macro: "m1",
      sla: { first_response_due: "2026-11-29T08:00:00Z", responded_at: null, first_response_breached: true },
      messages: [{ direction: "in", text: "broken", at: "2026-11-29T07:00:00Z" }, { direction: "note", text: "Return started", by: "danny", at: "2026-11-29T09:00:00Z" }] }] });
    api.caseMacros.mockResolvedValue({ macros: [{ id: "m1", name: "Damaged", text: "x" }], placeholders: [] });
    api.applyCaseMacro.mockResolvedValue({ text: "Hello Ann, sorry" });
    api.caseAction.mockResolvedValue({});
    vi.spyOn(window, "confirm").mockReturnValue(true);
    const user = userEvent.setup();
    render(<ServicePage role="planner" />);
    expect(await screen.findByTestId("service-sla-k1")).toHaveTextContent("overdue");
    expect(screen.getByTestId("service-table")).toHaveTextContent("high");
    await user.click(screen.getByTestId("service-case-k1"));
    expect(screen.getByTestId("service-thread")).toHaveTextContent("Note · danny");
    expect(screen.getByTestId("service-macro")).toHaveTextContent("★ Damaged");
    await user.selectOptions(screen.getByTestId("service-macro"), "m1");
    await waitFor(() => expect(screen.getByTestId("service-reply")).toHaveValue("Hello Ann, sorry"));
    expect(screen.getByTestId("service-draft-source")).toHaveTextContent("saved reply");
    await user.click(screen.getByTestId("service-start-return"));
    await waitFor(() => expect(api.caseAction).toHaveBeenCalledWith("k1", "start_return"));
  });

  it("creates a saved reply; admins save targets", async () => {
    api.caseMacros.mockResolvedValue({ macros: [], placeholders: ["customer_first_name", "tracking"] });
    api.caseSettings.mockResolvedValue({ first_response_hours: 24, resolution_hours: 72, shop_name: null, rules: [] });
    api.saveCaseMacro.mockResolvedValue({});
    api.saveCaseSettings.mockResolvedValue({});
    const user = userEvent.setup();
    render(<ServiceSetupPage role="admin" />);
    expect(await screen.findByTestId("macros")).toHaveTextContent("{{tracking}}");
    await user.click(screen.getByTestId("macro-new"));
    await user.type(screen.getByTestId("macro-name"), "Thanks");
    await user.type(screen.getByTestId("macro-text"), "Thank you");
    await user.click(screen.getByTestId("macro-save"));
    await waitFor(() => expect(api.saveCaseMacro).toHaveBeenCalledWith({ name: "Thanks", text: "Thank you", close_after: false }));
    await user.clear(screen.getByTestId("sla-first"));
    await user.type(screen.getByTestId("sla-first"), "8");
    await user.click(screen.getByTestId("service-rule-add"));
    await user.click(screen.getByTestId("service-targets-save"));
    await waitFor(() => expect(api.saveCaseSettings).toHaveBeenCalledWith({ first_response_hours: 8, resolution_hours: 72, shop_name: null,
      rules: [{ topic: "damaged", priority: "high", tags: [], macro_id: null }] }));
  });
});

describe("Return portal", () => {
  beforeEach(() => vi.clearAllMocks());

  it("admin switches the portal on and sees the link", async () => {
    api.returnPolicy.mockResolvedValue({ enabled: false, window_days: 30, non_returnable_skus: [], non_returnable_categories: [], allow_exchange: true,
      allow_store_credit: true, store_credit_bonus_pct: 0.1, instructions: "Pack it", shop_name: null, token: "tok123456789012345678" });
    api.saveReturnPolicy.mockResolvedValue({ enabled: true, window_days: 45, non_returnable_skus: [], non_returnable_categories: ["vouchers"],
      allow_exchange: true, allow_store_credit: true, store_credit_bonus_pct: 0.1, instructions: "Pack it", shop_name: null, token: "tok123456789012345678" });
    const user = userEvent.setup();
    render(<ReturnPortalSettings role="admin" />);
    await user.click(await screen.findByTestId("portal-enabled"));
    await user.clear(screen.getByTestId("portal-window"));
    await user.type(screen.getByTestId("portal-window"), "45");
    await user.type(screen.getByTestId("portal-cats"), "vouchers");
    await user.click(screen.getByTestId("portal-save"));
    await waitFor(() => expect(api.saveReturnPolicy).toHaveBeenCalledWith(expect.objectContaining({ enabled: true, window_days: 45, non_returnable_categories: ["vouchers"] })));
    expect(await screen.findByTestId("portal-link")).toHaveTextContent("/portal/returns/tok123456789012345678");
  });

  it("customers find their order and register a return for store credit", async () => {
    api.portalInfo.mockResolvedValue({ shop_name: "Acme", window_days: 30, allow_exchange: true, allow_store_credit: true, store_credit_bonus_pct: 0.1,
      reasons: ["too_small", "changed_mind"] });
    api.portalLookup.mockResolvedValue({ order_number: "W1", return_by: "2026-12-20", currency: "EUR", lines: [
      { sku: "MAT", name: "Yoga mat", quantity: 2, price: 20, returnable: true }, { sku: "GIFT", name: "Gift card", quantity: 1, price: 25, returnable: false, reason_not: "This item cannot be returned." }] });
    api.portalRequest.mockResolvedValue({ rma: "RMA-ABC", resolution: "store_credit", instructions: "Pack it", store_credit: 22, refund: null });
    const user = userEvent.setup();
    render(<PublicReturnPortal token="tok123456789012345678" />);
    await user.type(await screen.findByTestId("portal-order"), "W1");
    await user.type(screen.getByTestId("portal-email"), "ann@example.com");
    await user.click(screen.getByTestId("portal-find"));
    expect(await screen.findByTestId("portal-lines")).toHaveTextContent("This item cannot be returned.");
    expect(screen.getByTestId("portal-submit")).toBeDisabled();
    await user.selectOptions(screen.getByTestId("portal-qty-MAT"), "1");
    await user.selectOptions(screen.getByTestId("portal-reason-MAT"), "too_small");
    await user.click(screen.getByTestId("portal-res-credit"));
    await user.click(screen.getByTestId("portal-submit"));
    await waitFor(() => expect(api.portalRequest).toHaveBeenCalledWith("tok123456789012345678", { order_number: "W1", email: "ann@example.com",
      lines: [{ sku: "MAT", quantity: 1, reason: "too_small" }], resolution: "store_credit" }));
    expect(await screen.findByTestId("portal-done")).toHaveTextContent("RMA-ABC");
    expect(screen.getByTestId("portal-done")).toHaveTextContent("22.00 in store credit");
  });

  it("invalid links say so; requested returns can be marked arrived", async () => {
    api.portalInfo.mockRejectedValue(new Error("unknown"));
    render(<PublicReturnPortal token="badtoken1234567890" />);
    expect(await screen.findByRole("alert")).toHaveTextContent("not valid");
    api.channelConnections.mockResolvedValue({ connections: [] });
    api.returnsSummary.mockResolvedValue({ days: 90, skus: [] });
    api.returns.mockResolvedValue({ returns: [{ id: "r1", sku: "MAT", quantity: 1, reason: "too_small", status: "requested", rma: "RMA-ABC",
      resolution: "store_credit", created_at: "2026-11-29T10:00:00Z" }] });
    api.receiveReturn.mockResolvedValue({});
    const user = userEvent.setup();
    render(<ReturnsPage role="planner" />);
    expect(await screen.findByTestId("returns-table")).toHaveTextContent("RMA-ABC · store credit");
    await user.click(screen.getByTestId("returns-receive-r1"));
    await waitFor(() => expect(api.receiveReturn).toHaveBeenCalledWith("r1"));
  });
});
