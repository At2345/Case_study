import React from "react";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { vi, describe, it, expect, beforeEach } from "vitest";

vi.mock("../services/api", () => ({ api: {
  productOverview: vi.fn(), demoStatus: vi.fn(), loadDemo: vi.fn(), removeDemo: vi.fn(), hubSearch: vi.fn(),
} }));
import { api } from "../services/api";
import OverviewPage from "./OverviewPage";
import DemoPanel from "../components/DemoPanel";
import HubSearch from "../components/HubSearch";
import { DataTable } from "../components/ui";
import { toCsv } from "../lib/csv";

const OVERVIEW = {
  product: "purchasing", empty: false,
  kpis: [{ label: "SKUs to reorder", value: 6 }, { label: "Urgent (cover < lead time)", value: 2, tone: "rose" }],
  todos: [{ label: "Urgent SKUs: stock runs out before goods can arrive", count: 2, link: "/purchasing/reorder", tone: "rose" }],
  steps: [{ label: "Add suppliers with lead times", done: true, link: "/erp/suppliers" },
    { label: "Create the first purchase order", done: false, link: "/purchasing/reorder" }],
  activity: [{ at: "2026-11-29T10:00:00Z", text: "PO-1 sent (Baltic Linen)", link: "/purchasing/orders" }],
};

describe("OverviewPage", () => {
  beforeEach(() => vi.clearAllMocks());

  it("shows figures, to-dos, steps and activity and navigates", async () => {
    api.productOverview.mockResolvedValue(OVERVIEW);
    const onNavigate = vi.fn();
    const user = userEvent.setup();
    render(<OverviewPage product="purchasing" role="planner" onNavigate={onNavigate} />);
    expect(await screen.findByTestId("overview-kpis")).toHaveTextContent("SKUs to reorder6");
    expect(screen.getByTestId("overview-steps")).toHaveTextContent("1 of 2 done");
    expect(screen.getByTestId("overview-activity")).toHaveTextContent("PO-1 sent");
    await user.click(screen.getByTestId("overview-todo"));
    expect(onNavigate).toHaveBeenCalledWith("/purchasing/reorder");
    await user.click(screen.getAllByTestId("overview-step")[0]);
    expect(onNavigate).toHaveBeenLastCalledWith("/erp/suppliers");
    expect(api.productOverview).toHaveBeenCalledWith("purchasing");
  });

  it("offers the demo company when the product is empty", async () => {
    api.productOverview.mockResolvedValue({ ...OVERVIEW, empty: true, todos: [], activity: [] });
    api.demoStatus.mockResolvedValue({ loaded: false });
    render(<OverviewPage product="orders" role="planner" onNavigate={vi.fn()} />);
    expect(await screen.findByTestId("overview-empty")).toHaveTextContent("An admin can load it");
    expect(screen.getByTestId("overview-clear")).toBeInTheDocument();
  });
});

describe("DemoPanel", () => {
  beforeEach(() => vi.clearAllMocks());

  it("loads and removes the demo company (admin)", async () => {
    api.demoStatus.mockResolvedValueOnce({ loaded: false })
      .mockResolvedValueOnce({ loaded: true, loaded_at: "2026-11-29T10:00:00Z", connections: 3, orders: 8600 })
      .mockResolvedValueOnce({ loaded: false });
    api.loadDemo.mockResolvedValue({});
    api.removeDemo.mockResolvedValue({});
    const onChanged = vi.fn();
    const user = userEvent.setup();
    vi.spyOn(window, "confirm").mockReturnValue(true);
    render(<DemoPanel role="admin" onChanged={onChanged} />);
    await user.click(await screen.findByTestId("demo-load"));
    expect(await screen.findByTestId("demo-status")).toHaveTextContent("8,600 orders");
    expect(onChanged).toHaveBeenCalled();
    await user.click(screen.getByTestId("demo-remove"));
    await waitFor(() => expect(api.removeDemo).toHaveBeenCalled());
    expect(await screen.findByTestId("demo-load")).toBeInTheDocument();
  });

  it("non-admins cannot load it", async () => {
    api.demoStatus.mockResolvedValue({ loaded: false });
    render(<DemoPanel role="planner" />);
    expect(await screen.findByTestId("demo-panel")).toHaveTextContent("An admin can load it");
    expect(screen.queryByTestId("demo-load")).not.toBeInTheDocument();
  });
});

describe("HubSearch", () => {
  it("searches after two characters and opens a hit", async () => {
    vi.clearAllMocks();
    api.hubSearch.mockResolvedValue({ results: [{ type: "item", title: "YM-6 · Yoga mat 6 mm", link: "/erp/items" }] });
    const onNavigate = vi.fn();
    const user = userEvent.setup();
    render(<HubSearch onNavigate={onNavigate} />);
    await user.type(screen.getByTestId("hub-search"), "y");
    expect(api.hubSearch).not.toHaveBeenCalled();
    await user.type(screen.getByTestId("hub-search"), "oga");
    expect(await screen.findByTestId("hub-search-results")).toHaveTextContent("Yoga mat 6 mm");
    expect(api.hubSearch).toHaveBeenLastCalledWith("yoga");
    await user.click(screen.getByTestId("hub-search-hit"));
    expect(onNavigate).toHaveBeenCalledWith("/erp/items");
    expect(screen.getByTestId("hub-search")).toHaveValue("");
  });
});

describe("CSV export", () => {
  it("writes raw values with quoting and skips action columns", () => {
    const cols = [{ key: "sku", label: "SKU" }, { key: "name", label: "Name" }, { key: "issues", label: "Missing" }, { key: "x", label: "" }];
    expect(toCsv([{ sku: "A", name: 'Mat "pro", 6 mm', issues: ["no GTIN", "no brand"] }], cols))
      .toBe('SKU,Name,Missing\r\nA,"Mat ""pro"", 6 mm","no GTIN; no brand"');
  });

  it("shows an export button on tables that opt in", () => {
    render(<DataTable testId="t" csv="items" rows={[{ id: 1, sku: "A" }]} columns={[{ key: "sku", label: "SKU" }]} />);
    expect(screen.getByTestId("t-csv")).toHaveTextContent("Export CSV (1)");
  });
});
