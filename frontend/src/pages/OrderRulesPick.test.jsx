import React from "react";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { vi, describe, it, expect, beforeEach } from "vitest";

vi.mock("../services/api", () => ({ api: {
  orderRules: vi.fn(), saveOrderRule: vi.fn(), deleteOrderRule: vi.fn(), warehouses: vi.fn(), picklist: vi.fn(), packingSlips: vi.fn(),
  batchOrders: vi.fn(), orderInbox: vi.fn(), channelConnections: vi.fn(), releaseOrder: vi.fn(), routeOrder: vi.fn(),
} }));
import { api } from "../services/api";
import OrderRulesPage from "./OrderRulesPage";
import PickPage from "./PickPage";
import OrdersPage from "./OrdersPage";
import { picklistHtml, slipsHtml } from "../lib/print";

const WH = { warehouses: [{ id: "w1", name: "Own DC" }, { id: "w2", name: "3PL" }], routing: { rules: [], default_warehouse_id: null, auto_route: false } };
const PICK = { warehouse: { id: "w1", name: "Own DC" }, units: 3, lines: [{ sku: "YB-CORK", name: "Block", bin: "A-01", quantity: 2, orders: 1 },
  { sku: "YM-6", name: "Mat", bin: "B-02", quantity: 1, orders: 1 }],
orders: [{ key: "c1:1", external_id: "1", customer_name: "Ann", country: "DE", created_at: "2026-11-29T10:00:00Z", lines: [{ sku: "YM-6", quantity: 1 }], tags: ["review"] }] };

describe("OrderRulesPage", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    api.warehouses.mockResolvedValue(WH);
    api.orderRules.mockResolvedValue({ rules: [{ id: "r1", name: "Big", priority: 10, enabled: true, countries: [], connection_ids: [],
      sku_prefix: null, min_total: 150, max_total: null, min_units: null, hold_reason: "check", tags: ["review"], warehouse_id: null, stop: false }] });
  });

  it("describes rules and saves a new one", async () => {
    api.saveOrderRule.mockResolvedValue({});
    const user = userEvent.setup();
    render(<OrderRulesPage role="planner" />);
    expect(await screen.findByTestId("order-rules-table")).toHaveTextContent("total ≥ 150");
    expect(screen.getByTestId("order-rules-table")).toHaveTextContent("hold: check · tag review");
    await user.click(screen.getByTestId("order-rule-new"));
    await user.type(screen.getByTestId("order-rule-name"), "France to 3PL");
    await user.type(screen.getByTestId("order-rule-countries"), "FR, BE");
    await user.selectOptions(screen.getByTestId("order-rule-wh"), "w2");
    await user.click(screen.getByTestId("order-rule-save"));
    await waitFor(() => expect(api.saveOrderRule).toHaveBeenCalledWith({ name: "France to 3PL", priority: 100, countries: ["FR", "BE"],
      sku_prefix: null, min_total: null, max_total: null, min_units: null, hold_reason: null, tags: [], warehouse_id: "w2", stop: false }));
    expect(await screen.findByTestId("order-rules-notice")).toHaveTextContent("Rule saved");
  });
});

describe("PickPage", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    api.warehouses.mockResolvedValue(WH);
    api.picklist.mockResolvedValue(PICK);
  });

  it("shows the pick list, prints and ships everything", async () => {
    const doc = { open: vi.fn(), write: vi.fn(), close: vi.fn() };
    const openSpy = vi.spyOn(window, "open").mockReturnValue({ document: doc });
    api.packingSlips.mockResolvedValue({ slips: [{ external_id: "1", channel: "Shop", customer_name: "Ann", lines: [{ sku: "YM-6", name: "Mat", quantity: 1 }] }] });
    api.batchOrders.mockResolvedValue({ done: ["c1:1"], errors: [] });
    const user = userEvent.setup();
    render(<PickPage role="planner" />);
    expect(await screen.findByTestId("pick-table")).toHaveTextContent("A-01");
    expect(api.picklist).toHaveBeenCalledWith("w1");
    await user.click(screen.getByTestId("pick-print"));
    expect(doc.write.mock.calls[0][0]).toContain("Pick list · Own DC");
    await user.click(screen.getByTestId("pick-slips"));
    await waitFor(() => expect(api.packingSlips).toHaveBeenCalledWith(["c1:1"]));
    expect(doc.write.mock.calls[1][0]).toContain("Packing slip · 1");
    await user.click(screen.getByTestId("pick-ship-all"));
    expect(await screen.findByTestId("pick-notice")).toHaveTextContent("1 orders marked shipped");
    await user.selectOptions(screen.getByTestId("pick-wh"), "w2");
    await waitFor(() => expect(api.picklist).toHaveBeenLastCalledWith("w2"));
    openSpy.mockRestore();
  });

  it("escapes values in printed documents", () => {
    expect(picklistHtml({ ...PICK, warehouse: { name: "<b>x</b>" } })).toContain("&lt;b&gt;x&lt;/b&gt;");
    expect(slipsHtml([{ external_id: "1", customer_name: "A & B", lines: [] }])).toContain("A &amp; B");
  });
});

describe("Order inbox batch actions and holds", () => {
  it("selects orders, routes them in one go and releases a held one", async () => {
    vi.clearAllMocks();
    api.warehouses.mockResolvedValue(WH);
    api.channelConnections.mockResolvedValue({ connections: [{ id: "c1", name: "Shop" }] });
    api.orderInbox.mockResolvedValue({ orders: [
      { key: "c1:1", connection_id: "c1", external_id: "1", created_at: "2026-11-29T10:00:00Z", total: 500, currency: "EUR", status: "on_hold",
        hold_reason: "order value over 150 EUR (rule: Big)", tags: ["review"], lines: [], shipments: 0 },
      { key: "c1:2", connection_id: "c1", external_id: "2", created_at: "2026-11-29T09:00:00Z", total: 20, currency: "EUR", status: "new", tags: [], lines: [], shipments: 0 },
    ] });
    api.batchOrders.mockResolvedValue({ done: ["c1:2"], errors: [{ key: "c1:1", error: "order is on hold" }] });
    api.releaseOrder.mockResolvedValue({});
    const user = userEvent.setup();
    render(<OrdersPage page="inbox" role="planner" />);
    expect(await screen.findByTestId("orders-table")).toHaveTextContent("rule: Big");
    await user.click(screen.getByTestId("orders-select-c1:1"));
    await user.click(screen.getByTestId("orders-select-c1:2"));
    await user.click(screen.getByTestId("orders-batch-route"));
    await waitFor(() => expect(api.batchOrders).toHaveBeenCalledWith(["c1:1", "c1:2"], "route"));
    expect(await screen.findByTestId("orders-notice")).toHaveTextContent("1 orders routed, 1 failed (order is on hold)");
    await user.click(screen.getByTestId("orders-release-c1:1"));
    await waitFor(() => expect(api.releaseOrder).toHaveBeenCalledWith("c1:1"));
  });
});
