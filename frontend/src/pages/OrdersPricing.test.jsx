import React from "react";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { vi, describe, it, expect, beforeEach } from "vitest";

vi.mock("../services/api", () => ({ api: {
  orderInbox: vi.fn(), routeOrder: vi.fn(), shipOrder: vi.fn(), cancelOrder: vi.fn(), warehouses: vi.fn(), saveWarehouse: vi.fn(),
  saveRouting: vi.fn(), channelConnections: vi.fn(), priceRules: vi.fn(), savePriceRule: vi.fn(), deletePriceRule: vi.fn(),
  saveFees: vi.fn(), priceProposals: vi.fn(), applyPrices: vi.fn(), priceConsistency: vi.fn(),
} }));
import { api } from "../services/api";
import OrdersPage from "./OrdersPage";
import PricingPage from "./PricingPage";

const order = (over = {}) => ({ key: "c1:1001", connection_id: "c1", external_id: "1001", created_at: "2026-11-29T10:00:00Z",
  customer_name: "Ann", country: "FR", total: 29.9, currency: "EUR", status: "new", warehouse_id: null, lines: [], ...over });

describe("OrdersPage", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    api.channelConnections.mockResolvedValue({ connections: [{ id: "c1", name: "Amazon DE" }] });
    api.orderInbox.mockResolvedValue({ orders: [order()] });
    api.warehouses.mockResolvedValue({ warehouses: [{ id: "w1", name: "FR 3PL", kind: "3pl", webhook_url: "https://x" }],
      routing: { rules: [{ warehouse_id: "w1", countries: ["FR"], connection_ids: [], sku_prefix: null }], default_warehouse_id: null, auto_route: false } });
  });

  it("routes and ships an order from the inbox", async () => {
    api.routeOrder.mockResolvedValue({ warehouse_id: "w1" });
    api.shipOrder.mockResolvedValue({});
    const user = userEvent.setup();
    render(<OrdersPage page="inbox" role="planner" />);
    expect(await screen.findByTestId("orders-table")).toHaveTextContent("Amazon DE · 1001");
    await user.click(screen.getByTestId("orders-route-c1:1001"));
    await waitFor(() => expect(api.routeOrder).toHaveBeenCalledWith("c1:1001"));
    expect(await screen.findByTestId("orders-notice")).toHaveTextContent("routed to FR 3PL");
    await user.type(screen.getByTestId("orders-tracking-c1:1001"), "JD01");
    await user.click(screen.getByTestId("orders-ship-c1:1001"));
    await waitFor(() => expect(api.shipOrder).toHaveBeenCalledWith("c1:1001", { carrier: null, tracking: "JD01" }));
    await user.selectOptions(screen.getByTestId("orders-status"), "shipped");
    await waitFor(() => expect(api.orderInbox).toHaveBeenLastCalledWith("shipped"));
  });

  it("auditors see orders without actions", async () => {
    render(<OrdersPage page="inbox" role="auditor" />);
    await screen.findByTestId("orders-table");
    expect(screen.queryByTestId("orders-route-c1:1001")).not.toBeInTheDocument();
  });

  it("adds a warehouse; only admins save routing", async () => {
    api.saveWarehouse.mockResolvedValue({});
    api.saveRouting.mockResolvedValue({});
    const user = userEvent.setup();
    const { unmount } = render(<OrdersPage page="routing" role="planner" />);
    expect(await screen.findByTestId("orders-warehouses-table")).toHaveTextContent("webhook");
    await user.type(screen.getByTestId("orders-wh-name"), "Own DC");
    await user.click(screen.getByTestId("orders-wh-save"));
    await waitFor(() => expect(api.saveWarehouse).toHaveBeenCalledWith({ name: "Own DC", kind: "own" }));
    expect(screen.queryByTestId("orders-routing-save")).not.toBeInTheDocument();
    unmount();
    render(<OrdersPage page="routing" role="admin" />);
    await screen.findByTestId("orders-rule-0");
    await user.click(screen.getByTestId("orders-auto"));
    await user.click(screen.getByTestId("orders-routing-save"));
    await waitFor(() => expect(api.saveRouting).toHaveBeenCalledWith(expect.objectContaining({ auto_route: true })));
  });
});

describe("PricingPage", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    api.channelConnections.mockResolvedValue({ connections: [{ id: "c1", name: "Amazon DE" }, { id: "c2", name: "Own shop" }] });
    api.priceRules.mockResolvedValue({ rules: [{ id: "r1", name: "Default", priority: 100, strategy: "cost_plus", markup_pct: 1,
      min_margin_pct: 0.2, sku: null, category: null }], fees: { c1: 0.15, c2: 0.02 } });
    api.priceProposals.mockResolvedValue({ proposals: [
      { connection_id: "c1", channel: "Amazon DE", sku: "MAT", rule: "Default", floor: 14.12, current: null, price: 23.99, currency: "EUR", status: "change" },
      { connection_id: "c1", channel: "Amazon DE", sku: "MUG", rule: "Default", floor: 5.88, current: 5.99, price: 5.99, currency: "EUR", status: "unchanged", raised_to_floor: true },
    ] });
  });

  it("creates a rule and applies proposals", async () => {
    api.savePriceRule.mockResolvedValue({});
    api.applyPrices.mockResolvedValue({ applied: ["c1:MAT"], errors: [{ key: "c2:MAT", error: "down" }] });
    const user = userEvent.setup();
    render(<PricingPage page="rules" role="planner" />);
    expect(await screen.findByTestId("pricing-rules-table")).toHaveTextContent("cost + 100%");
    expect(screen.getByTestId("pricing-fees")).toHaveTextContent("15%");
    expect(screen.getByTestId("pricing-proposals-table")).toHaveTextContent("23.99 EUR");
    await user.click(screen.getByTestId("pricing-new"));
    await user.type(screen.getByTestId("pricing-name"), "Mugs");
    await user.type(screen.getByTestId("pricing-category"), "kitchen");
    await user.click(screen.getByTestId("pricing-save"));
    await waitFor(() => expect(api.savePriceRule).toHaveBeenCalledWith(expect.objectContaining({
      name: "Mugs", category: "kitchen", strategy: "cost_plus", markup_pct: 0.5, min_margin_pct: 0.1, priority: 100 })));
    await user.click(screen.getByTestId("pricing-apply"));
    expect(await screen.findByTestId("pricing-notice")).toHaveTextContent("1 prices published, 1 failed");
  });

  it("shows consistency flags", async () => {
    api.priceConsistency.mockResolvedValue({ skus: [{ sku: "MAT", prices: { c1: 23.99, c2: 20.99 }, spread_pct: 0.143, flag: true }] });
    render(<PricingPage page="consistency" role="auditor" />);
    expect(await screen.findByTestId("pricing-consistency-table")).toHaveTextContent("Amazon DE: 23.99 · Own shop: 20.99");
  });
});
