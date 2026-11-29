import React from "react";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { vi, describe, it, expect, beforeEach } from "vitest";

vi.mock("../services/api", () => ({ api: {
  adminHubProducts: vi.fn(), setHubProduct: vi.fn(), notifications: vi.fn(), readNotification: vi.fn(), readAllNotifications: vi.fn(),
  agentStatus: vi.fn(), agentProposals: vi.fn(), askAgent: vi.fn(), decideAgentProposal: vi.fn(),
} }));
import { api } from "../services/api";
import { pathFor, resolve } from "./routes";
import { BUILT, PRODUCT_UI, visiblePages } from "./registry";
import AppLauncher from "../components/AppLauncher";
import HubHeader from "../components/HubHeader";
import HubProductsPage from "../pages/HubProductsPage";

const P = (id, name, extra = {}) => ({ id, name, group: "plan", description: `${name} desc`, roles: ["planner", "admin", "auditor"],
  enabled: true, can_disable: true, ...extra });
const PRODUCTS = [P("planning", "Demand Planning"), P("bi", "BI & Analytics"), P("channels", "Channels"), P("operations", "Operations Center")];

describe("routes", () => {
  it("resolves paths, legacy tab names and fallbacks", () => {
    const ids = ["planning", "bi", "channels", "operations", "admin"];
    expect(resolve("/channels/connections", ids)).toEqual({ product: "channels", page: "connections" });
    expect(resolve("/planning", ids)).toEqual({ product: "planning", page: "workbench" });
    expect(resolve("scorecard", ids)).toEqual({ product: "planning", page: "workbench" }); // audit not allowed: first product
    expect(resolve("scorecard", [...ids, "audit"])).toEqual({ product: "audit", page: "fva" });
    expect(resolve("workflows", ["automate"])).toEqual({ product: "automate", page: "playbooks" });
    expect(resolve("/bi/nope", ids)).toEqual({ product: "bi", page: "dashboards" });
    expect(resolve("/cover/quotes", ids)).toEqual({ product: "planning", page: "workbench" }); // switched off -> home
    expect(pathFor("operations")).toBe("/operations/runs");
  });

  it("filters admin-only pages and lists built products", () => {
    expect(visiblePages("operations", "planner").map((p) => p.id)).toEqual(["runs"]);
    expect(visiblePages("operations", "admin").map((p) => p.id)).toEqual(["runs", "mcp"]);
    for (const id of BUILT) expect(PRODUCT_UI[id]).toBeTruthy();
  });
});

describe("launcher and header", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    api.notifications.mockResolvedValue([]);
  });

  it("opens the product grid and navigates", async () => {
    const onOpen = vi.fn();
    const user = userEvent.setup();
    render(<AppLauncher products={PRODUCTS} current="planning" onOpen={onOpen} />);
    expect(screen.queryByTestId("launcher-panel")).not.toBeInTheDocument();
    await user.click(screen.getByTestId("launcher-button"));
    expect(screen.getByTestId("launcher-panel")).toHaveTextContent("BI & Analytics");
    await user.click(screen.getByTestId("launcher-channels"));
    expect(onOpen).toHaveBeenCalledWith("channels");
    expect(screen.queryByTestId("launcher-panel")).not.toBeInTheDocument();
    await user.click(screen.getByTestId("launcher-button"));
    await user.keyboard("{Escape}");
    expect(screen.queryByTestId("launcher-panel")).not.toBeInTheDocument();
  });

  it("shows product title, sub-tabs and the planning toolbar only in planning", async () => {
    const onNavigate = vi.fn();
    const user = userEvent.setup();
    const props = { user: { username: "danny", role: "planner", tenant: "default" }, products: PRODUCTS, onNavigate,
      onLogout: vi.fn(), onNotification: vi.fn(), onAgent: vi.fn(), agentOpen: false,
      summary: { cutoff: "2026-02-01", first_month: "2026-03-01", committed: false, pending_decisions: 0 },
      planning: { onExport: vi.fn(), onCommit: vi.fn(), onBriefing: vi.fn(), committing: false } };
    const { rerender } = render(<HubHeader {...props} product="planning" page="workbench" />);
    expect(screen.getByTestId("product-title")).toHaveTextContent("Trading Hub · Demand Planning");
    expect(screen.getByTestId("commit-consensus-btn")).toBeEnabled();
    await user.click(screen.getByTestId("nav-scenarios"));
    expect(onNavigate).toHaveBeenCalledWith("/planning/scenarios");
    expect(screen.getByTestId("settings-button")).toBeDisabled(); // only admins manage settings

    rerender(<HubHeader {...props} product="channels" page="connections" />);
    expect(screen.getByTestId("product-title")).toHaveTextContent("Channels");
    expect(screen.queryByTestId("commit-consensus-btn")).not.toBeInTheDocument();
    expect(screen.getByTestId("nav-channels")).toBeInTheDocument();
    await user.click(screen.getByTestId("agent-button"));
    expect(props.onAgent).toHaveBeenCalled();
  });
});

describe("HubProductsPage", () => {
  it("switches products on and off; admin stays on", async () => {
    api.adminHubProducts.mockResolvedValue({ products: [P("cover", "Overstock Cover", { group: "finance" }),
      P("admin", "Admin", { group: "platform", can_disable: false, roles: ["admin"] })] });
    api.setHubProduct.mockResolvedValue({ products: [P("cover", "Overstock Cover", { group: "finance", enabled: false }),
      P("admin", "Admin", { group: "platform", can_disable: false, roles: ["admin"] })] });
    const onChanged = vi.fn();
    const user = userEvent.setup();
    render(<HubProductsPage onChanged={onChanged} />);
    expect(await screen.findByTestId("hub-toggle-cover")).toHaveTextContent("On");
    expect(screen.getByTestId("hub-toggle-admin")).toBeDisabled();
    await user.click(screen.getByTestId("hub-toggle-cover"));
    await waitFor(() => expect(api.setHubProduct).toHaveBeenCalledWith("cover", false));
    expect(await screen.findByTestId("hub-toggle-cover")).toHaveTextContent("Off");
    expect(onChanged).toHaveBeenCalled();
  });
});
