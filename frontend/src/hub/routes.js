// Trading Hub routing: /<product>/<page>. Old single-app tab names redirect to their new place.
import { PRODUCT_UI } from "./registry";

export const LEGACY = {
  workbench: ["planning", "workbench"], scenarios: ["planning", "scenarios"], supply: ["planning", "supply"],
  copilot: ["planning", "copilot"], scorecard: ["audit", "fva"], operations: ["operations", "runs"],
  mcp: ["operations", "mcp"], bi: ["bi", "dashboards"], channels: ["channels", "connections"],
  workflows: ["automate", "playbooks"], cover: ["cover", "quotes"], integrations: ["admin", "integrations"],
};

export function pathFor(product, page) {
  const ui = PRODUCT_UI[product];
  const target = page || (ui && ui.pages[0].id) || "";
  return `/${product}/${target}`;
}

// Resolve a pathname (or a legacy tab name such as a notification link) to {product, page}.
export function resolve(pathOrLegacy, allowedIds) {
  const raw = String(pathOrLegacy || "").replace(/^\/+|\/+$/g, "");
  if (LEGACY[raw]) {
    const [product, page] = LEGACY[raw];
    return pick(product, page, allowedIds);
  }
  const [product, page] = raw.split("/");
  return pick(product, page, allowedIds);
}

function pick(product, page, allowedIds) {
  const allowed = allowedIds && allowedIds.length ? allowedIds : Object.keys(PRODUCT_UI);
  const productId = allowed.includes(product) && PRODUCT_UI[product] ? product : allowed.find((p) => PRODUCT_UI[p]);
  if (!productId) return { product: null, page: null };
  const pages = PRODUCT_UI[productId].pages;
  const pageId = pages.some((p) => p.id === page) && productId === product ? page : pages[0].id;
  return { product: productId, page: pageId };
}
