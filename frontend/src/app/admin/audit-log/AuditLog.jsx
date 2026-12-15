"use client";

import { useEffect, useState, useCallback } from "react";
import { useRouter } from "next/navigation";
import { apiFetch } from "@/Services/api";
import useAuth from "@/hooks/useAuth";
import Sidebar from "@/app/components/Sidebar";
import useSidebarState from "@/hooks/useSidebarState";

// ── Action badge colours (dark-theme aware) ────────────────────────────────
const ACTION_STYLES = {
  INVENTORY_QUERY: "bg-emerald-500/15 text-emerald-400 border border-emerald-500/25",
  PRICE_QUERY:     "bg-yellow-500/15  text-yellow-400  border border-yellow-500/25",
  INVOICE_QUERY:   "bg-blue-500/15    text-blue-400    border border-blue-500/25",
  CUSTOMER_QUERY:  "bg-purple-500/15  text-purple-400  border border-purple-500/25",
  SUPPLIER_QUERY:  "bg-orange-500/15  text-orange-400  border border-orange-500/25",
  ANALYTICS_QUERY: "bg-cyan-500/15    text-cyan-400    border border-cyan-500/25",
  GENERAL_QUERY:   "bg-zinc-700/60    text-zinc-400    border border-zinc-600/40",
};

const ENGINE_STYLES = {
  gemini:    "bg-indigo-500/15 text-indigo-400 border border-indigo-500/25",
  local_nlp: "bg-teal-500/15   text-teal-400   border border-teal-500/25",
  cache:     "bg-pink-500/15   text-pink-400   border border-pink-500/25",
};

const CACHE_STYLES = {
  HIT:  "bg-emerald-500/20 text-emerald-300 border border-emerald-500/30 font-semibold",
  MISS: "bg-red-500/15     text-red-400     border border-red-500/25",
  "N/A":"bg-zinc-700/40   text-zinc-500    border border-zinc-600/30",
};

function Badge({ label, styleMap, fallback = "bg-zinc-700/60 text-zinc-400 border border-zinc-600/40" }) {
  const cls = styleMap[label] ?? fallback;
  return (
    <span className={`inline-block px-2 py-0.5 rounded-md text-[11px] font-medium tracking-wide ${cls}`}>
      {label || "—"}
    </span>
  );
}

// ── Helpers ────────────────────────────────────────────────────────────────
function fmtCost(cost) {
  if (cost == null) return "—";
  const n = Number(cost);
  if (n === 0) return <span className="text-zinc-600">$0.00</span>;
  if (n < 0.000001) return <span className="text-amber-400">${n.toExponential(2)}</span>;
  return <span className="text-amber-400">${n.toFixed(6)}</span>;
}

function fmtTokens(input, output, cached) {
  if (!input && !output) return <span className="text-zinc-600">—</span>;
  return (
    <span className="font-mono text-[11px] text-zinc-300">
      ↑<span className="text-blue-400">{input ?? 0}</span>{" "}
      ↓<span className="text-emerald-400">{output ?? 0}</span>
      {cached ? <span className="text-pink-400"> 💾{cached}</span> : null}
    </span>
  );
}

function fmtTs(ts) {
  if (!ts) return "—";
  try {
    return new Date(ts).toLocaleString("en-PK", { dateStyle: "short", timeStyle: "medium" });
  } catch {
    return ts;
  }
}

function fmtLatency(ms) {
  if (ms == null) return <span className="text-zinc-600">—</span>;
  const cls = ms < 500 ? "text-emerald-400" : ms < 2000 ? "text-yellow-400" : "text-red-400";
  return <span className={cls}>{ms} ms</span>;
}

function QueryCell({ text }) {
  const [expanded, setExpanded] = useState(false);
  if (!text) return <span className="text-zinc-600">—</span>;
  const long = text.length > 55;
  return (
    <span className="text-zinc-200">
      {expanded || !long ? text : `${text.slice(0, 55)}…`}
      {long && (
        <button
          onClick={() => setExpanded(e => !e)}
          className="ml-1.5 text-[10px] text-emerald-400 hover:text-emerald-300 underline underline-offset-2"
        >
          {expanded ? "less" : "more"}
        </button>
      )}
    </span>
  );
}

// ── Stat Card ──────────────────────────────────────────────────────────────
function StatCard({ icon, label, value, accent = false }) {
  return (
    <div className="bg-zinc-900 border border-zinc-800 rounded-2xl px-5 py-4 flex items-center gap-4 shadow-lg">
      <div className={`w-10 h-10 rounded-xl flex items-center justify-center text-xl ${accent ? "bg-emerald-500/15" : "bg-zinc-800"}`}>
        {icon}
      </div>
      <div>
        <p className="text-[11px] uppercase tracking-widest text-zinc-500 font-semibold">{label}</p>
        <p className={`text-xl font-bold mt-0.5 ${accent ? "text-emerald-400" : "text-zinc-100"}`}>{value}</p>
      </div>
    </div>
  );
}

// ── Select filter ──────────────────────────────────────────────────────────
function FilterSelect({ value, onChange, children, placeholder }) {
  return (
    <select
      value={value}
      onChange={e => onChange(e.target.value)}
      className="bg-zinc-900 border border-zinc-700 text-zinc-300 text-xs rounded-xl px-3 py-2 outline-none focus:border-emerald-500 focus:ring-1 focus:ring-emerald-500/30 transition-all cursor-pointer"
    >
      <option value="">{placeholder}</option>
      {children}
    </select>
  );
}

// ══════════════════════════════════════════════════════════════════════════
// MAIN COMPONENT
// ══════════════════════════════════════════════════════════════════════════
export default function AuditLog() {
  const router = useRouter();
  const { checkingAuth, isAdmin } = useAuth();
  const [sidebarCollapsed, setSidebarCollapsed] = useSidebarState();
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);

  const [logs, setLogs]               = useState([]);
  const [loading, setLoading]         = useState(true);
  const [deletingId, setDeletingId]   = useState(null);
  const [error, setError]             = useState(null);
  const [lastRefresh, setLastRefresh] = useState(null);

  // Filters
  const [filterAction, setFilterAction] = useState("");
  const [filterEngine, setFilterEngine] = useState("");
  const [filterCache,  setFilterCache]  = useState("");
  const [filterTool,   setFilterTool]   = useState("");
  const [searchQuery,  setSearchQuery]  = useState("");

  const fetchLogs = useCallback(async () => {
    try {
      setError(null);
      const data = await apiFetch("/admin/audit-log?limit=500");
      setLogs(Array.isArray(data) ? data : []);
      setLastRefresh(new Date());
    } catch (e) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { fetchLogs(); }, [fetchLogs]);

  const handleDeleteEntry = async (entryId) => {
    if (!entryId) return;
    try {
      setDeletingId(entryId);
      setError(null);
      await apiFetch(`/admin/audit-log/${encodeURIComponent(entryId)}`, { method: "DELETE" });
      setLogs((prev) => prev.filter((item) => item.entry_id !== entryId));
    } catch (e) {
      setError(e.message || "Failed to delete audit log entry.");
    } finally {
      setDeletingId(null);
    }
  };

  // Auto-refresh every 30 s
  useEffect(() => {
    const id = setInterval(fetchLogs, 30_000);
    return () => clearInterval(id);
  }, [fetchLogs]);

  // ── Redirect non-admins ──────────────────────────────────────────────────
  useEffect(() => {
    if (!checkingAuth && !isAdmin) router.replace("/Home");
  }, [checkingAuth, isAdmin, router]);

  // ── Derived filter options ───────────────────────────────────────────────
  const uniqueActions = [...new Set(logs.map(l => l.action).filter(Boolean))].sort();
  const uniqueEngines = [...new Set(logs.map(l => l.engine).filter(Boolean))].sort();
  const uniqueTools   = [...new Set(logs.map(l => l.mcp_tool).filter(x => x && x !== "—"))].sort();

  const visible = logs.filter(l => {
    if (filterAction && l.action       !== filterAction) return false;
    if (filterEngine && l.engine       !== filterEngine) return false;
    if (filterCache  && l.cache_status !== filterCache)  return false;
    if (filterTool   && l.mcp_tool     !== filterTool)   return false;
    if (searchQuery  && !l.query?.toLowerCase().includes(searchQuery.toLowerCase())) return false;
    return true;
  });

  const hasFilters = filterAction || filterEngine || filterCache || filterTool || searchQuery;

  // ── Summary stats ────────────────────────────────────────────────────────
  const totalCost   = visible.reduce((s, l) => s + (Number(l.cost_usd) || 0), 0);
  const totalTokens = visible.reduce((s, l) => s + (Number(l.input_tokens) || 0) + (Number(l.output_tokens) || 0), 0);
  const hitCount    = visible.filter(l => l.cache_status === "HIT").length;
  const hitRate     = visible.length ? Math.round((hitCount / visible.length) * 100) : 0;

  // ── Loading / auth guard ─────────────────────────────────────────────────
  if (checkingAuth) {
    return (
      <div className="min-h-screen bg-[#051424] flex items-center justify-center">
        <div className="text-center">
          <div className="h-8 w-8 animate-spin rounded-full border-4 border-zinc-700 border-t-emerald-500 mx-auto" />
          <p className="mt-4 text-zinc-400 text-sm">Checking authentication…</p>
        </div>
      </div>
    );
  }

  // ── Page ─────────────────────────────────────────────────────────────────
  return (
    <div className="min-h-screen bg-[#051424] text-[#d4e4fa] flex">

      {/* Sidebar */}
      <Sidebar
        sidebarCollapsed={sidebarCollapsed}
        setSidebarCollapsed={setSidebarCollapsed}
        mobileMenuOpen={mobileMenuOpen}
        setMobileMenuOpen={setMobileMenuOpen}
      />

      {/* Main layout */}
      <div
        className={`flex-1 transition-all duration-500 ease-[cubic-bezier(0.16,1,0.3,1)] ${
          sidebarCollapsed ? "md:ml-0" : "md:ml-[260px]"
        } min-h-screen flex flex-col`}
      >

        {/* Top bar */}
        <header className="sticky top-0 bg-[#051424]/90 backdrop-blur-md border-b border-[#3c4a42] px-4 md:px-8 py-3.5 flex items-center justify-between z-30">
          <div className="flex items-center gap-3">
            {sidebarCollapsed && (
              <button
                onClick={() => setSidebarCollapsed(false)}
                className="hidden md:flex items-center gap-2 px-3.5 py-1.5 rounded-xl bg-[#0d1c2d] border border-[#3c4a42] text-[#bbcabf] hover:text-[#4edea3] hover:border-[#10b981]/50 text-xs font-semibold transition-all cursor-pointer shadow-md"
                title="Expand Sidebar"
              >
                <svg className="w-4 h-4 text-[#4edea3]" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2.2} d="M13 5l7 7-7 7M5 5l7 7-7 7" />
                </svg>
                <span>Sidebar</span>
              </button>
            )}
            {/* Mobile brand */}
            <div className="flex items-center gap-3 md:hidden">
              <button onClick={() => setMobileMenuOpen(!mobileMenuOpen)} className="p-2 text-[#bbcabf] hover:text-white text-xl">☰</button>
              <span className="text-base font-bold text-[#4edea3]">InvPro</span>
            </div>
          </div>

          {/* Right: refresh */}
          <div className="flex items-center gap-3">
            {lastRefresh && (
              <span className="hidden sm:block text-xs text-zinc-500">
                Last refreshed {lastRefresh.toLocaleTimeString()}
              </span>
            )}
            <button
              onClick={fetchLogs}
              disabled={loading}
              className="bg-[#10b981] hover:bg-[#059669] disabled:opacity-50 text-white px-3.5 py-1.5 rounded-xl text-xs font-semibold flex items-center gap-1.5 transition-all shadow-md shadow-[#10b981]/20 cursor-pointer"
            >
              {loading ? (
                <><span className="inline-block h-3 w-3 animate-spin rounded-full border-2 border-white/30 border-t-white" /> Refreshing…</>
              ) : (
                <>↺ Refresh</>
              )}
            </button>
          </div>
        </header>

        {/* Content */}
        <main className="p-4 sm:p-6 lg:p-8 flex-1 max-w-[1600px] w-full mx-auto space-y-6">

          {/* Page heading */}
          <div>
            <p className="text-sm font-semibold text-emerald-400 uppercase tracking-widest mb-1">Admin Portal</p>
            <h1 className="text-3xl sm:text-4xl font-bold text-white">MCP Server Audit Log</h1>
            <p className="text-zinc-400 mt-1.5 text-sm">MCP tool calls · token usage · cost · cache hit/miss</p>
          </div>

          {/* Error */}
          {error && (
            <div className="rounded-xl border border-red-500/30 bg-red-500/10 px-5 py-4 text-red-400 flex items-center justify-between gap-3">
              <span>⚠ {error}</span>
              <button onClick={fetchLogs} className="rounded-lg bg-red-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-red-500 transition-colors">Retry</button>
            </div>
          )}

          {/* Stat cards */}
          <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
            <StatCard icon="📋" label="Entries Shown"  value={visible.length} />
            <StatCard icon="💰" label="Total Cost"     value={`$${totalCost.toFixed(6)}`} accent />
            <StatCard icon="🔢" label="Total Tokens"   value={totalTokens.toLocaleString()} />
            <StatCard icon="⚡" label="Cache Hit Rate" value={`${hitRate}%  (${hitCount} hits)`} accent={hitRate > 0} />
          </div>

          {/* Filters bar */}
          <div className="bg-zinc-900 border border-zinc-800 rounded-2xl px-5 py-4 flex flex-wrap gap-3 items-center shadow-lg">

            {/* Search */}
            <div className="relative">
              <span className="absolute left-3 top-1/2 -translate-y-1/2 text-zinc-500 text-xs">🔍</span>
              <input
                type="text"
                placeholder="Search query…"
                value={searchQuery}
                onChange={e => setSearchQuery(e.target.value)}
                className="bg-zinc-950 border border-zinc-700 text-zinc-200 text-xs rounded-xl pl-8 pr-3 py-2 w-44 outline-none focus:border-emerald-500 focus:ring-1 focus:ring-emerald-500/30 placeholder-zinc-600 transition-all"
              />
            </div>

            <FilterSelect value={filterAction} onChange={setFilterAction} placeholder="All Actions">
              {uniqueActions.map(a => <option key={a} value={a}>{a}</option>)}
            </FilterSelect>

            <FilterSelect value={filterEngine} onChange={setFilterEngine} placeholder="All Engines">
              {uniqueEngines.map(e => <option key={e} value={e}>{e}</option>)}
            </FilterSelect>

            <FilterSelect value={filterCache} onChange={setFilterCache} placeholder="Cache: All">
              <option value="HIT">HIT only</option>
              <option value="MISS">MISS only</option>
            </FilterSelect>

            <FilterSelect value={filterTool} onChange={setFilterTool} placeholder="All MCP Tools">
              {uniqueTools.map(t => <option key={t} value={t}>{t}</option>)}
            </FilterSelect>

            {hasFilters && (
              <button
                onClick={() => { setFilterAction(""); setFilterEngine(""); setFilterCache(""); setFilterTool(""); setSearchQuery(""); }}
                className="text-xs text-red-400 hover:text-red-300 font-medium underline underline-offset-2 transition-colors"
              >
                ✕ Clear filters
              </button>
            )}

            <span className="ml-auto text-xs text-zinc-500 hidden sm:block">
              {visible.length} of {logs.length} entries
            </span>
          </div>

          {/* Table */}
          {loading && !logs.length ? (
            <div className="bg-zinc-900 border border-zinc-800 rounded-2xl p-16 text-center shadow-xl">
              <div className="inline-block h-8 w-8 animate-spin rounded-full border-4 border-zinc-700 border-t-emerald-500" />
              <p className="mt-4 text-zinc-400">Loading audit log…</p>
            </div>
          ) : visible.length === 0 ? (
            <div className="bg-zinc-900 border border-zinc-800 rounded-2xl p-16 text-center shadow-xl">
              <div className="w-14 h-14 rounded-full bg-zinc-800 flex items-center justify-center mx-auto mb-4">
                <span className="text-2xl">📋</span>
              </div>
              <p className="text-zinc-400 font-medium">
                {logs.length ? "No entries match the current filters." : "No audit entries yet. Run a chat query to generate the first entry."}
              </p>
            </div>
          ) : (
            <div className="bg-zinc-900 border border-zinc-800 rounded-2xl shadow-2xl overflow-hidden">
              <div className="overflow-x-auto">
                <table className="w-full border-collapse text-left text-sm">

                  {/* Header */}
                  <thead>
                    <tr className="bg-zinc-800 text-zinc-400 text-[11px] uppercase tracking-widest font-semibold border-b border-zinc-700">
                      <th className="px-4 py-3 whitespace-nowrap">#</th>
                      <th className="px-4 py-3 whitespace-nowrap">Timestamp</th>
                      <th className="px-4 py-3 min-w-[200px]">Query</th>
                      <th className="px-4 py-3 whitespace-nowrap">Action</th>
                      <th className="px-4 py-3 whitespace-nowrap">MCP Tool</th>
                      <th className="px-4 py-3 whitespace-nowrap">Engine</th>
                      <th className="px-4 py-3 whitespace-nowrap">Cache</th>
                      <th className="px-4 py-3 text-right whitespace-nowrap">Tokens (↑in ↓out 💾cached)</th>
                      <th className="px-4 py-3 text-right whitespace-nowrap">Cost (USD)</th>
                      <th className="px-4 py-3 text-right whitespace-nowrap">Latency</th>
                      <th className="px-4 py-3 text-right whitespace-nowrap">Actions</th>
                    </tr>
                  </thead>

                  {/* Body */}
                  <tbody className="divide-y divide-zinc-800">
                    {visible.map((log, i) => (
                      <tr
                        key={log.entry_id || i}
                        className="hover:bg-zinc-800/60 transition-colors duration-150"
                      >
                        <td className="px-4 py-3 text-zinc-600 text-xs">{i + 1}</td>

                        <td className="px-4 py-3 whitespace-nowrap text-xs text-zinc-400">
                          {fmtTs(log.timestamp)}
                        </td>

                        <td className="px-4 py-3 max-w-[260px]">
                          <QueryCell text={log.query} />
                        </td>

                        <td className="px-4 py-3 whitespace-nowrap">
                          <Badge label={log.action} styleMap={ACTION_STYLES} />
                        </td>

                        <td className="px-4 py-3 whitespace-nowrap font-mono text-xs text-zinc-300">
                          {log.mcp_tool && log.mcp_tool !== "—"
                            ? log.mcp_tool
                            : <span className="text-zinc-700">—</span>}
                        </td>

                        <td className="px-4 py-3 whitespace-nowrap">
                          <Badge label={log.engine} styleMap={ENGINE_STYLES} />
                        </td>

                        <td className="px-4 py-3 whitespace-nowrap">
                          <Badge label={log.cache_status} styleMap={CACHE_STYLES} />
                        </td>

                        <td className="px-4 py-3 text-right whitespace-nowrap">
                          {log.engine === "cache"
                            ? <span className="text-xs text-pink-400 italic">served from cache</span>
                            : fmtTokens(log.input_tokens, log.output_tokens, log.cached_tokens)}
                        </td>

                        <td className="px-4 py-3 text-right whitespace-nowrap text-xs">
                          {log.engine === "cache"
                            ? <span className="text-emerald-400 font-semibold">FREE</span>
                            : fmtCost(log.cost_usd)}
                        </td>

                        <td className="px-4 py-3 text-right whitespace-nowrap text-xs">
                          {fmtLatency(log.latency_ms)}
                        </td>

                        <td className="px-4 py-3 text-right whitespace-nowrap">
                          <button
                            type="button"
                            disabled={!log.entry_id || deletingId === log.entry_id}
                            onClick={() => handleDeleteEntry(log.entry_id)}
                            className="px-2.5 py-1 rounded-lg bg-red-500/15 text-red-400 hover:bg-red-500/25 border border-red-500/25 text-xs font-medium disabled:opacity-50 transition-colors cursor-pointer"
                            title="Delete audit log entry"
                          >
                            {deletingId === log.entry_id ? "Deleting…" : "Delete"}
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              {/* Table footer */}
              <div className="border-t border-zinc-800 px-5 py-3 flex items-center justify-between">
                <span className="text-xs text-zinc-600">
                  Showing newest {visible.length} of {logs.length} entries
                </span>
                <span className="text-xs text-zinc-600">
                  Auto-refreshes every 30 seconds
                </span>
              </div>
            </div>
          )}

        </main>
      </div>
    </div>
  );
}
