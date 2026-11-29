import React from "react";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { vi, describe, it, expect, beforeEach } from "vitest";

vi.mock("../services/api", () => ({ api: {
  forecast: vi.fn(), adjustForecast: vi.fn(), promotions: vi.fn(), savePromotion: vi.fn(), deletePromotion: vi.fn(),
} }));
import { api } from "../services/api";
import DemandPage, { Spark } from "./DemandPage";

const ROW = (over = {}) => ({ sku: "YM-6", name: "Yoga mat", method: "holt", wape: 0.21, history_weeks: 26, note: null, adjustment: null,
  scores: { holt: 0.21, ses: 0.3 }, history: [10, 12, 11], forecast: [12, 13, 20], promotions: [[], [], ["Deal"]],
  last_4w: 33, next_4w: 45, next_13w: 160, ...over });

describe("DemandPage", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    api.forecast.mockResolvedValue({ accuracy: 0.31, rows: [ROW(), ROW({ sku: "NEW", name: "New mat", method: "like YM-6", wape: null,
      note: "new product: forecast of YM-6 × 0.4" })] });
  });

  it("shows forecasts, opens a SKU and saves an adjustment", async () => {
    api.adjustForecast.mockResolvedValue({ pct: 0.1 });
    const user = userEvent.setup();
    render(<DemandPage page="demand" role="planner" />);
    expect(await screen.findByTestId("demand-kpis")).toHaveTextContent("31%");
    expect(screen.getByTestId("demand-table")).toHaveTextContent("trend (Holt)");
    expect(screen.getByTestId("demand-table")).toHaveTextContent("like YM-6");
    await user.type(screen.getByTestId("demand-search"), "new");
    expect(screen.queryByTestId("demand-open-YM-6")).not.toBeInTheDocument();
    await user.clear(screen.getByTestId("demand-search"));
    await user.click(screen.getByTestId("demand-open-YM-6"));
    expect(screen.getByTestId("demand-scores")).toHaveTextContent("exp. smoothing 30%");
    await user.type(screen.getByTestId("demand-adjust-pct"), "0.1");
    await user.type(screen.getByTestId("demand-adjust-note"), "magazine");
    await user.click(screen.getByTestId("demand-adjust-save"));
    await waitFor(() => expect(api.adjustForecast).toHaveBeenCalledWith({ sku: "YM-6", pct: 0.1, note: "magazine" }));
    expect(await screen.findByTestId("demand-notice")).toHaveTextContent("Adjustment saved");
  });

  it("manages promotions", async () => {
    api.promotions.mockResolvedValue({ promotions: [{ id: "p1", name: "Deal", start: "2026-12-01", end: "2026-12-07", uplift_pct: 0.3,
      skus: ["YM-6"], category: null, connection_ids: [] }] });
    api.savePromotion.mockResolvedValue({});
    api.deletePromotion.mockResolvedValue({});
    const user = userEvent.setup();
    render(<DemandPage page="promotions" role="planner" />);
    expect(await screen.findByTestId("promo-table")).toHaveTextContent("+30%");
    await user.click(screen.getByTestId("promo-new"));
    await user.type(screen.getByTestId("promo-name"), "Kitchen week");
    await user.type(screen.getByTestId("promo-start"), "2026-12-10");
    await user.type(screen.getByTestId("promo-end"), "2026-12-16");
    await user.type(screen.getByTestId("promo-category"), "Kitchen");
    await user.click(screen.getByTestId("promo-save"));
    await waitFor(() => expect(api.savePromotion).toHaveBeenCalledWith({ name: "Kitchen week", start: "2026-12-10", end: "2026-12-16",
      uplift_pct: 0.2, skus: [], category: "Kitchen" }));
    await user.click(screen.getByTestId("promo-delete-p1"));
    await waitFor(() => expect(api.deletePromotion).toHaveBeenCalledWith("p1"));
  });

  it("auditors read only; sparkline marks promotion weeks", async () => {
    render(<DemandPage page="demand" role="auditor" />);
    const user = userEvent.setup();
    await user.click(await screen.findByTestId("demand-open-YM-6"));
    expect(screen.queryByTestId("demand-adjust-save")).not.toBeInTheDocument();
    const { container } = render(<Spark history={[1, 2]} forecast={[3, 4]} promotions={[[], ["x"]]} />);
    expect(container.querySelectorAll("rect.fill-amber-400")).toHaveLength(1);
    expect(container.querySelectorAll("rect.fill-slate-600")).toHaveLength(2);
  });
});
