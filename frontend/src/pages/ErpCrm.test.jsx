import React from "react";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { vi, describe, it, expect, beforeEach } from "vitest";

vi.mock("../services/api", () => ({ api: {
  items: vi.fn(), saveItem: vi.fn(), importItems: vi.fn(), suppliers: vi.fn(), saveSupplier: vi.fn(), receipts: vi.fn(),
  channelConnections: vi.fn(), customers: vi.fn(), customer: vi.fn(), eraseCustomer: vi.fn(),
} }));
import { api } from "../services/api";
import ErpPage from "./ErpPage";
import CrmPage from "./CrmPage";

describe("ErpPage", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    api.items.mockResolvedValue({ items: [{ sku: "MAT", name: "Yoga mat", cost: 8, price: 29.9, currency: "EUR", supplier_id: "s1" }] });
    api.suppliers.mockResolvedValue({ suppliers: [{ id: "s1", name: "Supplier 01", lead_time_days: 21, edi_connection_id: "c9", email: null }] });
    api.receipts.mockResolvedValue({ receipts: [{ id: "r1", created_at: "2026-11-29T10:00:00Z", po_number: "PO-1", sku: "MAT", quantity: 500, by: "wh" }] });
    api.channelConnections.mockResolvedValue({ connections: [{ id: "c9", type: "edi", name: "Supplier EDI" }, { id: "c1", type: "shopify", name: "Shop" }] });
  });

  it("lists items, imports SKUs and saves a new item", async () => {
    api.importItems.mockResolvedValue({ created: 3 });
    api.saveItem.mockResolvedValue({});
    const user = userEvent.setup();
    render(<ErpPage page="items" role="planner" />);
    expect(await screen.findByTestId("erp-items-table")).toHaveTextContent("Supplier 01");
    await user.click(screen.getByTestId("erp-import"));
    expect(await screen.findByTestId("erp-notice")).toHaveTextContent("3 items created");
    await user.click(screen.getByTestId("erp-new-item"));
    await user.type(screen.getByTestId("erp-item-sku"), "MUG");
    await user.type(screen.getByTestId("erp-item-name"), "Mug");
    await user.type(screen.getByTestId("erp-item-cost"), "1.5");
    await user.click(screen.getByTestId("erp-item-save"));
    await waitFor(() => expect(api.saveItem).toHaveBeenCalledWith({ sku: "MUG", name: "Mug", cost: 1.5, currency: "EUR" }));
  });

  it("offers only EDI connections for suppliers; auditors cannot edit", async () => {
    const user = userEvent.setup();
    const { unmount } = render(<ErpPage page="suppliers" role="admin" />);
    expect(await screen.findByTestId("erp-suppliers-table")).toHaveTextContent("21 d");
    await user.click(screen.getByTestId("erp-new-supplier"));
    const options = [...screen.getByTestId("erp-supplier-edi").querySelectorAll("option")].map((o) => o.textContent);
    expect(options).toEqual(["None (send manually)", "Supplier EDI"]);
    unmount();
    render(<ErpPage page="items" role="auditor" />);
    await screen.findByTestId("erp-items-table");
    expect(screen.queryByTestId("erp-new-item")).not.toBeInTheDocument();
  });

  it("shows goods receipts", async () => {
    render(<ErpPage page="receipts" role="auditor" />);
    expect(await screen.findByTestId("erp-receipts-table")).toHaveTextContent("PO-1");
  });
});

describe("CrmPage", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    api.customers.mockResolvedValue({ customers: [{ key: "ann@example.com", name: "Ann", email: "ann@example.com", orders: 3,
      revenue: { EUR: 45 }, channels: ["c1", "c2"], countries: ["DE"], last_order_at: "2026-11-25T10:00:00Z" }] });
    api.customer.mockResolvedValue({ key: "ann@example.com", name: "Ann", email: "ann@example.com", orders: 3, revenue: { EUR: 45 },
      countries: ["DE"], channels: ["c1"], orders_list: [{ connection_id: "c1", external_id: "1001", status: "paid", total: 30, currency: "EUR",
        created_at: "2026-11-20T10:00:00Z" }], cases: [] });
  });

  it("opens a customer and lets an admin erase them", async () => {
    api.eraseCustomer.mockResolvedValue({ orders_anonymised: 3 });
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(true);
    const user = userEvent.setup();
    render(<CrmPage page="customers" role="admin" />);
    expect(await screen.findByTestId("crm-table")).toHaveTextContent("45.00 EUR");
    await user.click(screen.getByTestId("crm-open-ann@example.com"));
    expect(await screen.findByTestId("crm-detail")).toHaveTextContent("order 1001");
    await user.click(screen.getByTestId("crm-erase"));
    await waitFor(() => expect(api.eraseCustomer).toHaveBeenCalledWith("ann@example.com"));
    confirm.mockRestore();
  });

  it("auditors see customers but cannot open or erase", async () => {
    render(<CrmPage page="customers" role="auditor" />);
    expect(await screen.findByTestId("crm-table")).toHaveTextContent("Ann");
    expect(screen.queryByTestId("crm-open-ann@example.com")).not.toBeInTheDocument();
    expect(screen.queryByTestId("crm-erase")).not.toBeInTheDocument();
  });
});
