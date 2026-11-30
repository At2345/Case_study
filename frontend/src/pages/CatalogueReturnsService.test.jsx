import React from "react";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { vi, describe, it, expect, beforeEach } from "vitest";

vi.mock("../services/api", () => ({ api: {
  catalogue: vi.fn(), draftDescription: vi.fn(), saveDescription: vi.fn(),
  catalogueFamilies: vi.fn(() => Promise.resolve({ families: [], channel_types: [] })), catalogueBulk: vi.fn(), catalogueImport: vi.fn(), catalogueExport: vi.fn(),
  returns: vi.fn(), returnsSummary: vi.fn(), registerReturn: vi.fn(), gradeReturn: vi.fn(), closeReturn: vi.fn(), channelConnections: vi.fn(),
  cases: vi.fn(), openCase: vi.fn(), draftCaseReply: vi.fn(), replyCase: vi.fn(), closeCase: vi.fn(),
  caseMacros: vi.fn(() => Promise.resolve({ macros: [], placeholders: [] })), applyCaseMacro: vi.fn(), caseAction: vi.fn(),
} }));
import { api } from "../services/api";
import CataloguePage from "./CataloguePage";
import ReturnsPage from "./ReturnsPage";
import ServicePage from "./ServicePage";

describe("CataloguePage", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    api.catalogue.mockResolvedValue({ products: [{ sku: "MAT", name: "Yoga mat", completeness: 0.714, issues: ["no GTIN/EAN", "no brand"],
      channels: [{ id: "c1", name: "Amazon DE", ready: false }, { id: "c2", name: "Own shop", ready: true }] }] });
  });

  it("shows issues, drafts and saves a description", async () => {
    api.draftDescription.mockResolvedValue({ sku: "MAT", text: "A grippy mat.", source: "local_ai" });
    api.saveDescription.mockResolvedValue({});
    const user = userEvent.setup();
    render(<CataloguePage role="planner" />);
    const table = await screen.findByTestId("catalogue-table");
    expect(table).toHaveTextContent("Amazon DE ✗ · Own shop ✓");
    expect(table).toHaveTextContent("71%");
    await user.click(screen.getByTestId("catalogue-draft-MAT"));
    expect(await screen.findByTestId("catalogue-draft")).toHaveTextContent("local AI");
    await user.type(screen.getByTestId("catalogue-draft-text"), " Edited.");
    await user.click(screen.getByTestId("catalogue-save"));
    await waitFor(() => expect(api.saveDescription).toHaveBeenCalledWith("MAT", "A grippy mat. Edited."));
  });

  it("auditors cannot draft", async () => {
    render(<CataloguePage role="auditor" />);
    await screen.findByTestId("catalogue-table");
    expect(screen.queryByTestId("catalogue-draft-MAT")).not.toBeInTheDocument();
  });
});

describe("ReturnsPage", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    api.channelConnections.mockResolvedValue({ connections: [{ id: "c2", name: "Own shop", type: "shopify" }, { id: "e1", name: "EDI", type: "edi" }] });
    api.returnsSummary.mockResolvedValue({ days: 90, skus: [{ sku: "MAT", returned: 2, sold: 10, return_rate: 0.2, top_reason: "changed_mind" }] });
    api.returns.mockResolvedValue({ returns: [
      { id: "r1", sku: "MAT", quantity: 2, reason: "changed_mind", status: "received", created_at: "2026-11-29T10:00:00Z" },
      { id: "r2", sku: "MUG", quantity: 1, reason: "damaged", status: "graded", grade: "A", suggested_disposition: "restock", created_at: "2026-11-29T09:00:00Z" }] });
  });

  it("registers, grades and closes with restock", async () => {
    api.registerReturn.mockResolvedValue({});
    api.gradeReturn.mockResolvedValue({});
    api.closeReturn.mockResolvedValue({});
    const user = userEvent.setup();
    render(<ReturnsPage role="planner" />);
    expect(await screen.findByTestId("returns-summary-table")).toHaveTextContent("20%");
    await user.click(screen.getByTestId("returns-grade-r1-B"));
    await waitFor(() => expect(api.gradeReturn).toHaveBeenCalledWith("r1", "B"));
    expect(screen.getByTestId("returns-disposition-r2")).not.toHaveTextContent("destroy");
    expect(screen.getByTestId("returns-restock-r2")).not.toHaveTextContent("EDI");
    await user.selectOptions(screen.getByTestId("returns-restock-r2"), "c2");
    await user.click(screen.getByTestId("returns-close-r2"));
    await waitFor(() => expect(api.closeReturn).toHaveBeenCalledWith("r2", { disposition: "restock", restock_connection: "c2" }));
    await user.click(screen.getByTestId("returns-new"));
    await user.type(screen.getByTestId("returns-sku"), "MAT");
    await user.selectOptions(screen.getByTestId("returns-reason"), "defective");
    await user.click(screen.getByTestId("returns-save"));
    await waitFor(() => expect(api.registerReturn).toHaveBeenCalledWith({ sku: "MAT", quantity: 1, reason: "defective" }));
  });
});

describe("ServicePage", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    api.cases.mockResolvedValue({ cases: [{ id: "k1", subject: "Where is my parcel?", topic: "where_is_my_order", status: "open",
      customer_name: "Ann", order_key: "c1:A1", updated_at: "2026-11-29T10:00:00Z",
      messages: [{ direction: "in", text: "Not arrived", at: "2026-11-29T10:00:00Z" }] }] });
  });

  it("drafts and approves a reply, filters and opens cases", async () => {
    api.draftCaseReply.mockResolvedValue({ text: "Hello Ann, tracking JD01.", source: "template" });
    api.replyCase.mockResolvedValue({});
    api.openCase.mockResolvedValue({});
    const user = userEvent.setup();
    render(<ServicePage role="planner" />);
    await user.click(await screen.findByTestId("service-case-k1"));
    expect(screen.getByTestId("service-thread")).toHaveTextContent("Not arrived");
    await user.click(screen.getByTestId("service-draft"));
    await waitFor(() => expect(screen.getByTestId("service-reply")).toHaveValue("Hello Ann, tracking JD01."));
    expect(screen.getByTestId("service-draft-source")).toHaveTextContent("template");
    await user.click(screen.getByTestId("service-send"));
    await waitFor(() => expect(api.replyCase).toHaveBeenCalledWith("k1", "Hello Ann, tracking JD01."));
    await user.selectOptions(screen.getByTestId("service-status"), "closed");
    await waitFor(() => expect(api.cases).toHaveBeenLastCalledWith("closed"));
    await user.click(screen.getByTestId("service-new"));
    await user.type(screen.getByTestId("service-subject"), "Invoice");
    await user.type(screen.getByTestId("service-message"), "Need it");
    await user.click(screen.getByTestId("service-open"));
    await waitFor(() => expect(api.openCase).toHaveBeenCalledWith({ subject: "Invoice", message: "Need it" }));
  });

  it("auditors only read", async () => {
    const user = userEvent.setup();
    render(<ServicePage role="auditor" />);
    await user.click(await screen.findByTestId("service-case-k1"));
    expect(screen.queryByTestId("service-reply")).not.toBeInTheDocument();
    expect(screen.queryByTestId("service-new")).not.toBeInTheDocument();
  });
});
