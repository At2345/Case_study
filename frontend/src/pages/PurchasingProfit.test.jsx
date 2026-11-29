import React from "react";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { vi, describe, it, expect, beforeEach } from "vitest";

vi.mock("../services/api", () => ({ api: {
  reorder: vi.fn(), saveReorderSettings: vi.fn(), reorderPurchaseOrders: vi.fn(), supplierScorecards: vi.fn(),
  purchaseOrders: vi.fn(), suppliers: vi.fn(), createPurchaseOrder: vi.fn(), sendPurchaseOrder: vi.fn(),
  cancelPurchaseOrder: vi.fn(), receivePurchaseOrder: vi.fn(), profit: vi.fn(),
} }));
import { api } from "../services/api";
import PurchasingPage from "./PurchasingPage";
import ProfitPage from "./ProfitPage";

const settings = { stock_mode: "pooled", safety_days: 7, cover_days: 30, window_days: 30 };
const po = (over = {}) => ({ id: "p1", number: "PO-261129-AAAAA", supplier_name: "Mats Ltd", currency: "EUR", total: 120,
  status: "sent", source: "reorder", created_at: "2026-11-29T10:00:00Z", lines: [{ sku: "MAT", quantity: 10, received: 4 }], ...over });

describe("PurchasingPage", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    api.reorder.mockResolvedValue({ settings, suggestions: [
      { sku: "MAT", supplier_id: "s1", supplier_name: "Mats Ltd", daily_velocity: 0.2, on_hand: 2, on_order: 0, days_of_cover: 10,
        lead_time_days: 14, suggested_quantity: 9, urgent: true },
      { sku: "MUG", supplier_id: null, supplier_name: null, note: "no supplier on the item", daily_velocity: 0, on_hand: 9, on_order: 0,
        days_of_cover: null, lead_time_days: null, suggested_quantity: 0, urgent: false }] });
    api.suppliers.mockResolvedValue({ suppliers: [{ id: "s1", name: "Mats Ltd", lead_time_days: 14 }] });
    api.purchaseOrders.mockResolvedValue({ purchase_orders: [po()] });
  });

  it("drafts purchase orders from suggestions and saves settings", async () => {
    api.reorderPurchaseOrders.mockResolvedValue({ purchase_orders: [{}] });
    api.saveReorderSettings.mockResolvedValue(settings);
    const user = userEvent.setup();
    render(<PurchasingPage page="reorder" role="planner" />);
    expect(await screen.findByTestId("purchasing-reorder-table")).toHaveTextContent("no supplier on the item");
    await user.click(screen.getByTestId("purchasing-draft-all"));
    expect(await screen.findByTestId("purchasing-notice")).toHaveTextContent("1 draft purchase order created");
    await user.selectOptions(screen.getByTestId("purchasing-stock-mode"), "separate");
    await waitFor(() => expect(api.saveReorderSettings).toHaveBeenCalledWith({ stock_mode: "separate" }));
  });

  it("auditors cannot draft", async () => {
    render(<PurchasingPage page="reorder" role="auditor" />);
    await screen.findByTestId("purchasing-reorder-table");
    expect(screen.queryByTestId("purchasing-draft-all")).not.toBeInTheDocument();
    expect(screen.queryByTestId("purchasing-settings")).not.toBeInTheDocument();
  });

  it("creates, receives and filters purchase orders", async () => {
    api.createPurchaseOrder.mockResolvedValue({});
    api.receivePurchaseOrder.mockResolvedValue({});
    const user = userEvent.setup();
    render(<PurchasingPage page="orders" role="planner" />);
    expect(await screen.findByTestId("purchasing-orders-table")).toHaveTextContent("MAT 4/10");
    await user.click(screen.getByTestId("purchasing-receive-p1"));
    await waitFor(() => expect(api.receivePurchaseOrder).toHaveBeenCalledWith("p1", { lines: [{ sku: "MAT", quantity: 6 }] }));
    await user.click(screen.getByTestId("purchasing-new"));
    await user.type(screen.getByTestId("purchasing-sku"), "MAT");
    await user.type(screen.getByTestId("purchasing-qty"), "5");
    await user.click(screen.getByTestId("purchasing-create"));
    await waitFor(() => expect(api.createPurchaseOrder).toHaveBeenCalledWith({ supplier_id: "s1", lines: [{ sku: "MAT", quantity: 5 }] }));
    await user.selectOptions(screen.getByTestId("purchasing-status"), "draft");
    await waitFor(() => expect(api.purchaseOrders).toHaveBeenLastCalledWith("draft"));
  });

  it("shows supplier scorecards", async () => {
    api.supplierScorecards.mockResolvedValue({ suppliers: [{ supplier_id: "s1", name: "Mats Ltd", purchase_orders: 2, on_time_rate: 0.5,
      avg_lead_days: 15.5, promised_lead_days: 14, fill_rate: 1, ack_rate: null, open_value: 0 }] });
    render(<PurchasingPage page="suppliers" role="auditor" />);
    const table = await screen.findByTestId("purchasing-scorecards-table");
    expect(table).toHaveTextContent("50%");
    expect(table).toHaveTextContent("15.5 / 14 d");
  });
});

describe("ProfitPage", () => {
  it("shows totals, warnings and regroups", async () => {
    vi.clearAllMocks();
    api.profit.mockResolvedValue({ currencies: ["EUR"], warnings: ["Some units have no landed cost; their margin is overstated."],
      totals: { revenue: 190, fees: 27.2, cogs: 72, returns: 30, contribution: 60.8, margin_pct: 0.32 },
      rows: [{ key: "MAT", sku: "MAT", units: 6, revenue: 180, fees: 27, cogs: 72, returns: 30, contribution: 51, margin_pct: 0.2833, missing_cost_units: 0 }] });
    const user = userEvent.setup();
    render(<ProfitPage />);
    expect(await screen.findByTestId("profit-totals")).toHaveTextContent("32% margin");
    expect(screen.getByTestId("profit-warning")).toHaveTextContent("landed cost");
    expect(screen.getByTestId("profit-table")).toHaveTextContent("28.3%");
    await user.selectOptions(screen.getByTestId("profit-group"), "channel");
    await waitFor(() => expect(api.profit).toHaveBeenLastCalledWith(30, "channel"));
  });
});
