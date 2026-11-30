import React from "react";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { vi, describe, it, expect, beforeEach } from "vitest";

vi.mock("../services/api", () => ({ api: {
  catalogue: vi.fn(), catalogueFamilies: vi.fn(), saveCatalogueFamily: vi.fn(), catalogueBulk: vi.fn(), catalogueImport: vi.fn(),
  catalogueExport: vi.fn(), draftDescription: vi.fn(), saveDescription: vi.fn(),
  competitorPrices: vi.fn(), saveCompetitorPrice: vi.fn(), importCompetitorPrices: vi.fn(), refreshCompetitorPrices: vi.fn(),
  profitCosts: vi.fn(), saveProfitCosts: vi.fn(), importAdSpend: vi.fn(), deleteAdSpend: vi.fn(), warehouses: vi.fn(), profit: vi.fn(),
  priceRules: vi.fn(), savePriceRule: vi.fn(), priceProposals: vi.fn(), channelConnections: vi.fn(),
} }));
import { api } from "../services/api";
import CataloguePage from "./CataloguePage";
import FamiliesPage from "./FamiliesPage";
import CompetitorsPage from "./CompetitorsPage";
import CostsPage from "./CostsPage";
import ProfitPage from "./ProfitPage";
import PricingPage from "./PricingPage";

const FAM = { id: "f1", name: "Mats", variant_axes: ["thickness_mm"], attributes: [
  { code: "material", label: "Material", type: "text", options: [], required_for: ["all"] },
  { code: "thickness_mm", label: "Thickness", type: "number", options: [], required_for: ["amazon"] }] };
const PRODUCT = (over = {}) => ({ sku: "YM-6", name: "Yoga mat", family: "f1", family_name: "Mats", parent_sku: "YM", variants: [], completeness: 0.8,
  issues: ["no Thickness"], channels: [{ id: "c1", name: "Amazon", ready: false }], sold_30d: 120, ...over });

describe("Catalogue", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    api.catalogueFamilies.mockResolvedValue({ families: [FAM], channel_types: ["all", "amazon", "ebay"] });
    api.catalogue.mockResolvedValue({ products: [PRODUCT(), PRODUCT({ sku: "YM", parent_sku: null, variants: ["YM-6"], issues: [], channels: [], sold_30d: 0 })] });
  });

  it("filters, bulk-edits a family attribute and imports a CSV", async () => {
    api.catalogueBulk.mockResolvedValue({ changed: ["YM-6"], errors: [] });
    api.catalogueImport.mockResolvedValue({ created: 2, updated: 1, errors: [], error_count: 0 });
    const user = userEvent.setup();
    render(<CataloguePage role="planner" />);
    expect(await screen.findByTestId("catalogue-table")).toHaveTextContent("1 variants");
    await user.selectOptions(screen.getByTestId("catalogue-family"), "f1");
    await user.click(screen.getByTestId("catalogue-open"));
    await waitFor(() => expect(api.catalogue).toHaveBeenLastCalledWith(undefined, { family: "f1", open_only: true }));
    await user.click(screen.getByTestId("catalogue-pick-YM-6"));
    await user.click(screen.getByTestId("catalogue-bulk-open"));
    await user.selectOptions(screen.getByTestId("bulk-attr"), "thickness_mm");
    await user.type(screen.getByTestId("bulk-value"), "6");
    await user.type(screen.getByTestId("bulk-brand"), "Asana");
    await user.click(screen.getByTestId("bulk-apply"));
    await waitFor(() => expect(api.catalogueBulk).toHaveBeenCalledWith(["YM-6"], { brand: "Asana" }, { thickness_mm: "6" }));
    expect(await screen.findByTestId("catalogue-notice")).toHaveTextContent("1 products changed");
    const file = new File(["sku,name\nA,Alpha\n"], "c.csv", { type: "text/csv" });
    await user.upload(screen.getByTestId("catalogue-import-file"), file);
    await waitFor(() => expect(api.catalogueImport).toHaveBeenCalledWith("sku,name\nA,Alpha\n"));
    expect(await screen.findByTestId("catalogue-notice")).toHaveTextContent("2 created, 1 updated");
  });

  it("creates a family with required attributes", async () => {
    api.saveCatalogueFamily.mockResolvedValue({});
    const user = userEvent.setup();
    render(<FamiliesPage role="planner" />);
    expect(await screen.findByTestId("families-table")).toHaveTextContent("Thickness (amazon)");
    await user.click(screen.getByTestId("family-new"));
    await user.type(screen.getByTestId("family-name"), "Pans");
    await user.type(screen.getByTestId("family-attr-code-0"), "diameter_cm");
    await user.type(screen.getByTestId("family-attr-label-0"), "Diameter");
    await user.click(screen.getByTestId("family-attr-req-0-ebay"));
    await user.click(screen.getByTestId("family-save"));
    await waitFor(() => expect(api.saveCatalogueFamily).toHaveBeenCalledWith({ name: "Pans", variant_axes: [],
      attributes: [{ code: "diameter_cm", label: "Diameter", type: "text", options: [], required_for: ["ebay"] }] }));
  });
});

describe("Competitor prices and price rules", () => {
  beforeEach(() => vi.clearAllMocks());

  it("fetches, adds and lists competitor prices", async () => {
    api.competitorPrices.mockResolvedValue({ prices: [{ id: "x", sku: "YM-6", competitor: "Amazon Buy Box", price: 33.5, currency: "EUR", source: "channel", seen_at: "2026-11-29T10:00:00Z" }] });
    api.refreshCompetitorPrices.mockResolvedValue({ fetched: 30, errors: [] });
    api.saveCompetitorPrice.mockResolvedValue({});
    const user = userEvent.setup();
    render(<CompetitorsPage role="planner" />);
    expect(await screen.findByTestId("competitors-table")).toHaveTextContent("Amazon Buy Box");
    await user.click(screen.getByTestId("competitors-refresh"));
    expect(await screen.findByTestId("competitors-notice")).toHaveTextContent("30 prices fetched");
    await user.type(screen.getByTestId("competitor-sku"), "YM-6");
    await user.type(screen.getByTestId("competitor-name"), "Decathlon");
    await user.type(screen.getByTestId("competitor-price"), "31.9");
    await user.click(screen.getByTestId("competitor-save"));
    await waitFor(() => expect(api.saveCompetitorPrice).toHaveBeenCalledWith({ sku: "YM-6", competitor: "Decathlon", price: 31.9 }));
  });

  it("saves a competitor rule with ceiling and overstock discount; shows why", async () => {
    api.channelConnections.mockResolvedValue({ connections: [] });
    api.priceRules.mockResolvedValue({ rules: [], fees: {} });
    api.priceProposals.mockResolvedValue({ proposals: [{ connection_id: "c1", channel: "Amazon", sku: "YM-6", rule: "Beat", floor: 20, current: null, price: 30.5,
      currency: "EUR", status: "change", competitor: { name: "Buy Box", price: 31.0 }, notes: ["Buy Box 31.00", "overstock (130 days) -10%"] }] });
    api.savePriceRule.mockResolvedValue({});
    const user = userEvent.setup();
    render(<PricingPage page="rules" role="planner" />);
    expect(await screen.findByTestId("pricing-proposals-table")).toHaveTextContent("overstock (130 days) -10%");
    await user.click(screen.getByTestId("pricing-new"));
    await user.type(screen.getByTestId("pricing-name"), "Beat");
    await user.selectOptions(screen.getByTestId("pricing-strategy"), "competitor");
    await user.type(screen.getByTestId("pricing-undercut"), "0.01");
    await user.type(screen.getByTestId("pricing-max-price"), "60");
    await user.type(screen.getByTestId("pricing-overstock-days"), "120");
    await user.type(screen.getByTestId("pricing-overstock-pct"), "0.1");
    await user.click(screen.getByTestId("pricing-save"));
    await waitFor(() => expect(api.savePriceRule).toHaveBeenCalledWith(expect.objectContaining({ name: "Beat", strategy: "competitor",
      undercut_pct: 0.01, max_price: 60, overstock_days: 120, overstock_discount_pct: 0.1 })));
  });
});

describe("Profit", () => {
  beforeEach(() => vi.clearAllMocks());

  it("shows CM levels and ROAS", async () => {
    api.profit.mockResolvedValue({ currencies: ["EUR"], warnings: [], rows: [{ key: "YM-6", sku: "YM-6", units: 10, revenue: 300, fees: 45, cogs: 110,
      cm1: 145, shipping: 49, packaging: 6, payment: 0, returns: 0, ads: 30, contribution: 60, margin_pct: 0.2, roas: 10, break_even_roas: 3.33, missing_cost_units: 0 }],
    totals: { revenue: 300, cm1: 145, cm2: 90, ads: 30, contribution: 60, margin_pct: 0.2, roas: 10, break_even_roas: 3.33 } });
    render(<ProfitPage />);
    expect(await screen.findByTestId("profit-totals")).toHaveTextContent("ROAS 10 · break-even 3.33");
    expect(screen.getByTestId("profit-table")).toHaveTextContent("10 / 3.33");
  });

  it("admin saves costs; planners import ad spend", async () => {
    api.profitCosts.mockResolvedValue({ cost_model: { shipping_per_order: 0, shipping_by_country: {}, shipping_by_warehouse: {}, packaging_per_order: 0,
      payment_fee_pct: 0, payment_fee_fixed: 0 }, ad_spend: [] });
    api.warehouses.mockResolvedValue({ warehouses: [{ id: "w1", name: "3PL" }] });
    api.saveProfitCosts.mockResolvedValue({});
    api.importAdSpend.mockResolvedValue({ imported: 2, total: 50, errors: [] });
    const user = userEvent.setup();
    const { unmount } = render(<CostsPage role="admin" />);
    await user.clear(await screen.findByTestId("cost-shipping"));
    await user.type(screen.getByTestId("cost-shipping"), "4.9");
    await user.type(screen.getByTestId("cost-countries"), "FR=7.5, CH=12");
    await user.click(screen.getByTestId("costs-save"));
    await waitFor(() => expect(api.saveProfitCosts).toHaveBeenCalledWith(expect.objectContaining({ shipping_per_order: 4.9,
      shipping_by_country: { FR: 7.5, CH: 12 } })));
    unmount();
    render(<CostsPage role="planner" />);
    expect(await screen.findByTestId("cost-shipping")).toBeDisabled();
    await user.upload(screen.getByTestId("ads-file"), new File(["date,amount\n2026-11-28,20\n"], "ads.csv", { type: "text/csv" }));
    expect(await screen.findByTestId("costs-notice")).toHaveTextContent("2 ad spend rows imported");
  });
});
