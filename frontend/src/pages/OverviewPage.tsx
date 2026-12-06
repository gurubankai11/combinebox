import { useState } from 'react';
import {
  AlertCircle,
  CheckCircle2,
  DollarSign,
  FolderOpen,
  Layers,
  Play,
  Shield,
} from 'lucide-react';
import { api } from '../api/client';
import type { NavSection, SystemOverview } from '../types';

interface OverviewPageProps {
  overview: SystemOverview | null;
  onNavigate: (sec: NavSection) => void;
  onRefresh: () => void;
  onOpenApprovals: () => void;
}

export function OverviewPage({
  overview,
  onNavigate,
  onRefresh,
  onOpenApprovals,
}: OverviewPageProps) {
  const [projectPath, setProjectPath] = useState(
    overview?.active_project?.root_path || 'C:/newexperiment'
  );
  const [permLevel, setPermLevel] = useState<number>(
    overview?.active_project?.permission_level || 2
  );
  const [savingProj, setSavingProj] = useState(false);
  const [projMsg, setProjMsg] = useState<string | null>(null);
  const [cmdOutput, setCmdOutput] = useState<string | null>(null);
  const [runningCmd, setRunningCmd] = useState(false);

  const handleSelectProject = async (e: React.FormEvent) => {
    e.preventDefault();
    setSavingProj(true);
    setProjMsg(null);
    try {
      await api.selectProject({
        root_path: projectPath,
        permission_level: permLevel,
      });
      setProjMsg('Workspace indexed & snapshot updated.');
      onRefresh();
    } catch (err) {
      setProjMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setSavingProj(false);
    }
  };

  const handleRunSafeCheck = async (tokens: string[]) => {
    setRunningCmd(true);
    setCmdOutput(null);
    try {
      const res = await api.runTestCommand(
        tokens,
        overview?.active_project?.id || 'proj_default'
      );
      setCmdOutput(
        `$ ${res.command.join(' ')} (exit ${res.exit_code})\n${res.stdout}${res.stderr}`
      );
    } catch (err) {
      setCmdOutput(err instanceof Error ? err.message : String(err));
    } finally {
      setRunningCmd(false);
    }
  };

  const counts = overview?.task_counts || {
    running: 0,
    completed: 0,
    awaiting_approval: 0,
    failed: 0,
  };
  const usage = overview?.usage;

  return (
    <div className="space-y-6">
      {/* Top KPI Strip */}
      <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-4">
        <div className="rounded-xl border border-white/8 bg-[#15171c] p-4">
          <div className="flex items-center justify-between text-xs text-[#8b919d]">
            <span>Active Tasks</span>
            <Layers className="h-4 w-4 text-indigo-400" />
          </div>
          <p className="mt-2 text-2xl font-semibold text-[#eceef2]">
            {overview?.active_running_tasks ?? 0}
          </p>
          <p className="mt-1 text-[11px] text-[#8b919d]">
            {counts.awaiting_approval} awaiting human approval
          </p>
        </div>

        <div className="rounded-xl border border-white/8 bg-[#15171c] p-4">
          <div className="flex items-center justify-between text-xs text-[#8b919d]">
            <span>Completed Tasks</span>
            <CheckCircle2 className="h-4 w-4 text-emerald-400" />
          </div>
          <p className="mt-2 text-2xl font-semibold text-emerald-300">
            {counts.completed}
          </p>
          <p className="mt-1 text-[11px] text-[#8b919d]">
            Consolidated multi-agent reports
          </p>
        </div>

        <div className="rounded-xl border border-white/8 bg-[#15171c] p-4">
          <div className="flex items-center justify-between text-xs text-[#8b919d]">
            <span>Failed / Halted</span>
            <AlertCircle className="h-4 w-4 text-amber-400" />
          </div>
          <p className="mt-2 text-2xl font-semibold text-amber-300">
            {counts.failed}
          </p>
          <p className="mt-1 text-[11px] text-[#8b919d]">
            {usage?.failed_requests ?? 0} failed API calls
          </p>
        </div>

        <div className="rounded-xl border border-white/8 bg-[#15171c] p-4">
          <div className="flex items-center justify-between text-xs text-[#8b919d]">
            <span>Estimated Daily Spend</span>
            <DollarSign className="h-4 w-4 text-sky-400" />
          </div>
          <p className="mt-2 text-2xl font-semibold text-[#eceef2]">
            ${(usage?.daily_estimated_usd ?? 0).toFixed(4)}
          </p>
          <p className="mt-1 text-[11px] text-[#8b919d]">
            Cap: ${(usage?.daily_limit_usd ?? 10).toFixed(2)} / day (Est.)
          </p>
        </div>
      </div>

      {/* Connected AI Providers & Four Agent Roles */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
        <div className="lg:col-span-7 rounded-xl border border-white/8 bg-[#15171c] p-5 space-y-4">
          <div className="flex items-center justify-between">
            <div>
              <h3 className="text-sm font-semibold text-[#eceef2]">
                AI Dev Team Roster &amp; Provider Readiness
              </h3>
              <p className="text-xs text-[#8b919d]">
                Each provider operates independently — configure 1, 2, or all 3 keys, or use Mock Mode.
              </p>
            </div>
            <button
              type="button"
              onClick={() => onNavigate('settings')}
              className="rounded-lg border border-white/10 bg-[#1c1f26] px-3 py-1.5 text-xs text-[#cfd3dc] hover:bg-white/10 cursor-pointer"
            >
              Configure Keys
            </button>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            {(overview?.agents || []).map((ag) => {
              const prov = overview?.providers.find((p) => p.provider === ag.provider);
              const isLocal = ag.provider === 'local_engine';
              const ready = isLocal ? true : Boolean(prov?.ready);

              return (
                <div
                  key={ag.id}
                  className="rounded-xl border border-white/8 bg-[#191c23] p-4 flex flex-col justify-between gap-3"
                >
                  <div>
                    <div className="flex items-center justify-between gap-2">
                      <span className="flex items-center gap-2 text-sm font-semibold">
                        <span
                          className="h-2.5 w-2.5 rounded-full"
                          style={{ backgroundColor: ag.accent_color }}
                        />
                        {ag.display_name}
                      </span>
                      <span
                        className={`rounded-full px-2 py-0.5 text-[10px] font-medium ${
                          ready
                            ? 'bg-emerald-500/15 text-emerald-300'
                            : 'bg-white/8 text-[#8b919d]'
                        }`}
                      >
                        {isLocal
                          ? 'Active Local Engine'
                          : prov?.configured
                            ? `Ready (${prov.storage})`
                            : prov?.mock_active
                              ? 'Mock Ready ($0)'
                              : 'Unconfigured'}
                      </span>
                    </div>
                    <p className="mt-1 text-xs text-indigo-300/90">{ag.role_title}</p>
                    {prov && (
                      <p className="mt-1 font-mono text-[11px] text-[#8b919d]">
                        Model: {prov.selected_model}
                      </p>
                    )}
                  </div>
                  <ul className="space-y-1 border-t border-white/6 pt-2.5 text-[11px] text-[#9ba1ae]">
                    {ag.responsibilities.slice(0, 2).map((r, idx) => (
                      <li key={idx}>• {r}</li>
                    ))}
                  </ul>
                </div>
              );
            })}
          </div>
        </div>

        {/* Shared Project Workspace & Permission Gate */}
        <div className="lg:col-span-5 rounded-xl border border-white/8 bg-[#15171c] p-5 space-y-4">
          <div className="flex items-center gap-2">
            <FolderOpen className="h-4 w-4 text-indigo-400" />
            <h3 className="text-sm font-semibold text-[#eceef2]">
              Shared Project Context &amp; Safety Level
            </h3>
          </div>

          <form onSubmit={handleSelectProject} className="space-y-3 text-xs">
            <div>
              <label className="block text-[#8b919d] mb-1">Active Project Directory</label>
              <input
                type="text"
                value={projectPath}
                onChange={(e) => setProjectPath(e.target.value)}
                className="w-full rounded-lg border border-white/10 bg-[#0e0f12] px-3 py-2 font-mono text-xs text-[#eceef2] focus:border-indigo-500 focus:outline-none"
              />
            </div>

            <div>
              <label className="block text-[#8b919d] mb-1">Workspace Permission Level</label>
              <select
                value={permLevel}
                onChange={(e) => setPermLevel(Number(e.target.value))}
                className="w-full rounded-lg border border-white/10 bg-[#0e0f12] px-3 py-2 text-xs text-[#eceef2] focus:border-indigo-500 focus:outline-none"
              >
                <option value={1}>Level 1 — READ (Inspect non-secret files)</option>
                <option value={2}>Level 2 — ANALYZE (Recommendations only)</option>
                <option value={3}>Level 3 — PROPOSE (Stage diffs in isolated worktrees)</option>
                <option value={4}>Level 4 — APPROVED EXECUTION (Human-approved apply &amp; tests)</option>
              </select>
            </div>

            <div className="flex items-center gap-2 pt-1">
              <button
                type="submit"
                disabled={savingProj}
                className="rounded-lg bg-indigo-600 px-4 py-2 text-xs font-medium text-white hover:bg-indigo-500 disabled:opacity-50 cursor-pointer"
              >
                {savingProj ? 'Indexing...' : 'Update Workspace & Snapshot'}
              </button>
              <button
                type="button"
                onClick={onOpenApprovals}
                className="rounded-lg border border-white/10 bg-[#1c1f26] px-3 py-2 text-xs text-[#cfd3dc] hover:bg-white/10 cursor-pointer"
              >
                Review Diffs ({overview?.pending_approvals ?? 0})
              </button>
            </div>
            {projMsg && <p className="text-[11px] text-emerald-300">{projMsg}</p>}
          </form>

          <div className="border-t border-white/8 pt-3 space-y-2">
            <div className="flex items-center gap-2 text-xs font-medium text-[#cfd3dc]">
              <Shield className="h-3.5 w-3.5 text-emerald-400" />
              <span>Allowlisted Verification Runner (Requires Level 4)</span>
            </div>
            <div className="flex flex-wrap gap-2">
              <button
                type="button"
                disabled={runningCmd}
                onClick={() => handleRunSafeCheck(['git', 'status'])}
                className="inline-flex items-center gap-1.5 rounded bg-white/8 px-2.5 py-1 text-[11px] hover:bg-white/12 cursor-pointer"
              >
                <Play className="h-3 w-3" /> git status
              </button>
              <button
                type="button"
                disabled={runningCmd}
                onClick={() => handleRunSafeCheck(['pytest', '-q'])}
                className="inline-flex items-center gap-1.5 rounded bg-white/8 px-2.5 py-1 text-[11px] hover:bg-white/12 cursor-pointer"
              >
                <Play className="h-3 w-3" /> pytest -q
              </button>
            </div>
            {cmdOutput && (
              <pre className="max-h-32 overflow-auto rounded-lg bg-[#0b0c0f] p-2.5 font-mono text-[10px] text-[#a9afbc]">
                {cmdOutput}
              </pre>
            )}
          </div>
        </div>
      </div>

      {/* Provider Cost & Token Ledger */}
      <div className="rounded-xl border border-white/8 bg-[#15171c] p-5">
        <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
          <h3 className="text-sm font-semibold text-[#eceef2]">
            Estimated Token &amp; API Usage Breakdown
          </h3>
          <span className="text-[11px] text-[#8b919d]">
            {usage?.is_estimated_billing_disclaimer}
          </span>
        </div>
        {(usage?.by_provider.length ?? 0) === 0 ? (
          <p className="text-xs text-[#8b919d]">
            No model calls recorded yet. Launch a task in Task Manager (Mock Mode is $0.00).
          </p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-white/8 text-[#8b919d]">
                <tr>
                  <th className="py-2">Provider</th>
                  <th className="py-2">Requests</th>
                  <th className="py-2">Input Tokens</th>
                  <th className="py-2">Output Tokens</th>
                  <th className="py-2">Estimated USD</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-white/6">
                {usage?.by_provider.map((row) => (
                  <tr key={row.provider}>
                    <td className="py-2.5 font-medium capitalize">{row.provider}</td>
                    <td className="py-2.5">{row.requests}</td>
                    <td className="py-2.5 font-mono">{row.input_tokens.toLocaleString()}</td>
                    <td className="py-2.5 font-mono">{row.output_tokens.toLocaleString()}</td>
                    <td className="py-2.5 font-mono">${row.estimated_cost_usd.toFixed(5)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
