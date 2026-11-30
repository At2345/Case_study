// Screens per product. The backend decides which products a user may open (/api/v1/hub/products);
// the launcher shows the intersection with this map. Page ids keep the old nav-<id> test ids where possible.
import {
  BarChart3, Bot, Boxes, ClipboardCheck, Cog, Factory, LineChart, PackageCheck, PiggyBank, Plug,
  RotateCcw, Shield, ShoppingCart, Tag, Truck, Umbrella, Users,
} from "lucide-react";

export const PRODUCT_UI = {
  planning: { icon: LineChart, tone: "bg-indigo-600", pages: [
    { id: "workbench", label: "Workbench" }, { id: "scenarios", label: "Scenarios" },
    { id: "supply", label: "Supply & Risk" }, { id: "demand", label: "Shop demand" }, { id: "promotions", label: "Promotions" },
    { id: "copilot", label: "Co-pilot" }] },
  bi: { icon: BarChart3, tone: "bg-sky-600", pages: [{ id: "dashboards", label: "Dashboards", nav: "bi" }] },
  purchasing: { icon: Truck, tone: "bg-teal-600", pages: [{ id: "overview", label: "Overview" }, 
    { id: "reorder", label: "Reorder suggestions" }, { id: "orders", label: "Purchase orders" },
    { id: "suppliers", label: "Supplier scorecards" }] },
  erp: { icon: Factory, tone: "bg-stone-600", pages: [{ id: "overview", label: "Overview" }, { id: "items", label: "Items" }, { id: "stock", label: "Stock" }, { id: "moves", label: "Movements" }, { id: "suppliers", label: "Suppliers" },
    { id: "receipts", label: "Goods receipts" }] },
  channels: { icon: Plug, tone: "bg-amber-600", pages: [{ id: "connections", label: "Channels", nav: "channels" }, { id: "overview", label: "Status" }] },
  orders: { icon: ShoppingCart, tone: "bg-orange-600", pages: [{ id: "overview", label: "Overview" }, { id: "inbox", label: "Order inbox" }, { id: "rules", label: "Order rules" }, { id: "pick", label: "Pick & pack" },
    { id: "routing", label: "Warehouses & routing" }] },
  pricing: { icon: Tag, tone: "bg-lime-700", pages: [{ id: "overview", label: "Overview" }, { id: "rules", label: "Price rules" }, { id: "competitors", label: "Competitor prices" }, { id: "consistency", label: "Consistency" }] },
  catalogue: { icon: Boxes, tone: "bg-cyan-700", pages: [{ id: "overview", label: "Overview" }, { id: "products", label: "Products" }, { id: "families", label: "Families" }] },
  crm: { icon: Users, tone: "bg-pink-600", pages: [{ id: "overview", label: "Overview" }, { id: "customers", label: "Customers" }, { id: "segments", label: "Segments" }, { id: "service", label: "Service inbox" },
    { id: "replies", label: "Saved replies & targets" }] },
  returns: { icon: RotateCcw, tone: "bg-rose-700", pages: [{ id: "overview", label: "Overview" }, { id: "register", label: "Returns" }, { id: "portal", label: "Return portal" }] },
  profit: { icon: PiggyBank, tone: "bg-emerald-700", pages: [{ id: "overview", label: "Overview" }, { id: "margins", label: "Margins" }, { id: "costs", label: "Costs & ad spend" }] },
  cover: { icon: Umbrella, tone: "bg-violet-600", pages: [{ id: "quotes", label: "Overstock cover", nav: "cover" }] },
  automate: { icon: Bot, tone: "bg-fuchsia-700", pages: [{ id: "playbooks", label: "Playbooks", nav: "workflows" }] },
  audit: { icon: Shield, tone: "bg-slate-600", pages: [{ id: "fva", label: "FVA & audit", nav: "scorecard" }] },
  operations: { icon: ClipboardCheck, tone: "bg-blue-800", pages: [{ id: "runs", label: "Runs & schedules", nav: "operations" },
    { id: "mcp", label: "MCP servers", roles: ["admin"] }] },
  admin: { icon: Cog, tone: "bg-zinc-600", pages: [{ id: "products", label: "Products" },
    { id: "integrations", label: "API keys & sharing" }] },
};

// Products whose screens exist in this build (later releases add more without touching the launcher).
export const BUILT = new Set(["planning", "bi", "purchasing", "erp", "channels", "orders", "pricing", "catalogue", "crm",
  "returns", "profit", "cover", "automate", "audit", "operations", "admin"]);

export const ProductIcon = PackageCheck; // fallback icon

export function visiblePages(productId, role) {
  const ui = PRODUCT_UI[productId];
  return ui ? ui.pages.filter((p) => !p.roles || p.roles.includes(role)) : [];
}
