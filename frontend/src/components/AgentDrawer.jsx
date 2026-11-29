import React from "react";
import { X } from "lucide-react";
import AgentConsole from "./AgentConsole";

// The ✦ button opens the operations agent beside any product.
export default function AgentDrawer({ open, role, onClose, onError }) {
  if (!open) return null;
  return (
    <aside data-testid="agent-drawer" aria-label="Operations agent"
      className="fixed right-0 top-0 h-full w-full sm:w-[28rem] bg-slate-950 border-l border-slate-800 shadow-2xl z-[70] overflow-y-auto p-4">
      <div className="flex justify-end mb-2">
        <button onClick={onClose} aria-label="Close agent" className="p-1 text-slate-400 hover:text-white"><X className="h-5 w-5" /></button>
      </div>
      <AgentConsole role={role} onError={onError} />
    </aside>
  );
}
