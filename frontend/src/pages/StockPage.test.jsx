import React from "react";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { vi, describe, it, expect, beforeEach } from "vitest";

vi.mock("../services/api", () => ({ api: {
  warehouses: vi.fn(), stock: vi.fn(), stockMoves: vi.fn(), adjustStock: vi.fn(), countStock: vi.fn(), transferStock: vi.fn(),
  stockOpening: vi.fn(), publishStock: vi.fn(), items: vi.fn(), suppliers: vi.fn(), saveItem: vi.fn(),
} }));
import { api } from "../services/api";
import StockPage, { parseCount } from "./StockPage";
import ErpPage, { formatKit, parseKit } from "./ErpPage";

const WH = { warehouses: [{ id: "w1", name: "Own DC" }, { id: "w2", name: "3PL" }], routing: {} };
const LEVELS = {
  rows: [{ sku: "YM-6", name: "Yoga mat", warehouse_id: "w1", warehouse: "Own DC", bin: "A-01-1", on_hand: 10, reserved: 3, available: 7, value: 110 },
    { sku: "YB-CORK", name: "Block", warehouse_id: "w1", warehouse: "Own DC", bin: null, on_hand: -1, reserved: 0, available: -1, value: null }],
  kits: [{ sku: "SET", name: "Set", available: 0, components: [{ sku: "YM-6", quantity: 1 }, { sku: "YB-CORK", quantity: 1 }] }],
  totals: { on_hand: 9, value: 110, negative: 1, out_of_stock: 2 },
};

describe("StockPage", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    api.warehouses.mockResolvedValue(WH);
    api.stock.mockResolvedValue(LEVELS);
  });

  it("shows levels and kits, adjusts, counts and publishes", async () => {
    api.adjustStock.mockResolvedValue({});
    api.countStock.mockResolvedValue({ differences: 2 });
    api.publishStock.mockResolvedValue({ applied: 4, unchanged: 10, errors: [] });
    const user = userEvent.setup();
    render(<StockPage page="stock" role="planner" />);
    expect(await screen.findByTestId("stock-table")).toHaveTextContent("A-01-1");
    expect(screen.getByTestId("stock-totals")).toHaveTextContent("Below zero1");
    expect(screen.getByTestId("stock-kits-table")).toHaveTextContent("YM-6 ×1, YB-CORK ×1");
    await user.click(screen.getByTestId("stock-tool-adjust"));
    await user.type(screen.getByTestId("stock-adjust-sku"), "YB-CORK");
    await user.selectOptions(screen.getByTestId("stock-adjust-wh"), "w1");
    await user.type(screen.getByTestId("stock-adjust-qty"), "5");
    await user.click(screen.getByTestId("stock-adjust-save"));
    await waitFor(() => expect(api.adjustStock).toHaveBeenCalledWith({ sku: "YB-CORK", warehouse_id: "w1", quantity: 5, note: undefined }));
    await user.click(screen.getByTestId("stock-tool-count"));
    await user.selectOptions(screen.getByTestId("stock-count-wh"), "w2");
    await user.type(screen.getByTestId("stock-count-lines"), "YM-6;4{enter}YB-CORK;0");
    await user.click(screen.getByTestId("stock-count-save"));
    await waitFor(() => expect(api.countStock).toHaveBeenCalledWith({ warehouse_id: "w2", counts: [{ sku: "YM-6", counted: 4 }, { sku: "YB-CORK", counted: 0 }] }));
    expect(await screen.findByTestId("stock-notice")).toHaveTextContent("2 differences");
    await user.click(screen.getByTestId("stock-publish"));
    expect(await screen.findByTestId("stock-notice")).toHaveTextContent("4 updated, 10 unchanged");
  });

  it("offers an opening balance when no ledger exists; auditors only read", async () => {
    api.stock.mockResolvedValue({ rows: [], kits: [], totals: { on_hand: 0, value: 0, negative: 0, out_of_stock: 0 } });
    api.stockOpening.mockResolvedValue({ skus: 3, units: 40 });
    const user = userEvent.setup();
    const { unmount } = render(<StockPage page="stock" role="planner" />);
    await user.selectOptions(await screen.findByTestId("stock-opening-wh"), "w1");
    await user.click(screen.getByTestId("stock-opening"));
    expect(await screen.findByTestId("stock-notice")).toHaveTextContent("40 units of 3 SKUs");
    unmount();
    api.stock.mockResolvedValue(LEVELS);
    render(<StockPage page="stock" role="auditor" />);
    await screen.findByTestId("stock-table");
    expect(screen.queryByTestId("stock-publish")).not.toBeInTheDocument();
  });

  it("lists and filters movements", async () => {
    api.stockMoves.mockResolvedValue({ moves: [{ id: "m1", at: "2026-11-29T10:00:00Z", sku: "YM-6", warehouse_id: "w1", type: "sale", quantity: -2, ref: "order:c1:1", by: "danny" }] });
    const user = userEvent.setup();
    render(<StockPage page="moves" role="auditor" />);
    expect(await screen.findByTestId("stock-moves-table")).toHaveTextContent("Own DC");
    await user.selectOptions(screen.getByTestId("stock-moves-type"), "receipt");
    await waitFor(() => expect(api.stockMoves).toHaveBeenLastCalledWith({ sku: undefined, warehouse_id: undefined, type: "receipt" }));
  });
});

describe("ERP item edit", () => {
  it("sends only editable fields and kit components", async () => {
    vi.clearAllMocks();
    api.items.mockResolvedValue({ items: [{ id: "SET", sku: "SET", name: "Set", currency: "EUR", cost: 5, created_at: "x", updated_at: "y",
      attributes: { bin: "A" }, images: [], components: [{ sku: "YM-6", quantity: 1 }] }] });
    api.suppliers.mockResolvedValue({ suppliers: [] });
    api.saveItem.mockResolvedValue({});
    const user = userEvent.setup();
    render(<ErpPage page="items" role="planner" />);
    await user.click(await screen.findByText("SET"));
    expect(screen.getByTestId("erp-item-kit")).toHaveValue("YM-6 x1");
    await user.type(screen.getByTestId("erp-item-kit"), ", YB-CORK x2");
    await user.click(screen.getByTestId("erp-item-save"));
    await waitFor(() => expect(api.saveItem).toHaveBeenCalledWith({ sku: "SET", name: "Set", currency: "EUR", cost: 5,
      attributes: { bin: "A" }, images: [], components: [{ sku: "YM-6", quantity: 1 }, { sku: "YB-CORK", quantity: 2 }] }));
  });

  it("parses kits and counts", () => {
    expect(parseKit("A x2, B × 1.5, C")).toEqual([{ sku: "A", quantity: 2 }, { sku: "B", quantity: 1.5 }, { sku: "C", quantity: 1 }]);
    expect(formatKit([{ sku: "A", quantity: 2 }])).toBe("A x2");
    expect(parseCount("A;3\n\nB,0")).toEqual([{ sku: "A", counted: 3 }, { sku: "B", counted: 0 }]);
  });
});
