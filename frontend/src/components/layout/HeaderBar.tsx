import { OctagonX, RefreshCw, Sparkles, FolderGit2 } from 'lucide-react';
import type { SystemOverview } from '../../types';

interface HeaderBarProps {
  overview: SystemOverview | null;
  onKillSwitch: () => void;
  onToggleMockMode: (next: boolean) => void;
  onRefreshSnapshot: () => void;
  refreshingSnapshot: boolean;
}

export function HeaderBar({
  overview,
  onKillSwitch,
  onToggleMockMode,
  onRefreshSnapshot,
  refreshingSnapshot,
}: HeaderBarProps) {
  const mockOn = overview?.mock_mode ?? false;
  const activeCount = overview?.active_running_tasks ?? 0;
  const snap = overview?.active_snapshot;
  const proj = overview?.active_project;

  const permLabels: Record<number, string> = {
    1: 'L1: Read',
    2: 'L2: Analyze',
    3: 'L3: Propose',
    4: 'L4: Approved Exec',
  };

  return (
    <header className="sticky top-0 z-30 flex flex-wrap items-center justify-between gap-3 border-b border-white/8 bg-[#0e0f12]/90 backdrop-blur-md px-6 py-3.5">
      {/* Active Workspace & Snapshot Provenance */}
      <div className="flex flex-wrap items-center gap-3 text-xs">
        <div className="flex items-center gap-2 rounded-lg border border-white/8 bg-[#15171c] px-3 py-1.5">
          <FolderGit2 className="h-3.5 w-3.5 text-indigo-400" />
          <span className="font-medium text-[#eceef2]">
            {proj ? proj.name : 'No Project'}
          </span>
          {proj && (
            <span className="rounded bg-white/8 px-1.5 py-0.5 text-[10px] text-[#a2a8b4]">
              {permLabels[proj.permission_level] || `L${proj.permission_level}`}
            </span>
          )}
        </div>

        <div className="flex items-center gap-2 rounded-lg border border-white/8 bg-[#15171c] px-3 py-1.5 text-[11px]">
          <span className="text-[#8b919d]">Snapshot:</span>
          <span className="font-mono text-indigo-300">
            {snap ? `${snap.merkle_root_sha256.slice(0, 10)} (${snap.file_count} files)` : 'unindexed'}
          </span>
          <button
            type="button"
            onClick={onRefreshSnapshot}
            disabled={refreshingSnapshot || !proj}
            title="Re-index project & capture fresh Merkle snapshot"
            className="ml-1 text-[#8b919d] hover:text-[#eceef2] disabled:opacity-40 cursor-pointer"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${refreshingSnapshot ? 'animate-spin' : ''}`} />
          </button>
        </div>
      </div>

      {/* Right Controls: Mock Mode Toggle + Global Kill Switch */}
      <div className="flex items-center gap-3">
        <button
          type="button"
          onClick={() => onToggleMockMode(!mockOn)}
          className={`flex items-center gap-2 rounded-lg border px-3 py-1.5 text-xs font-medium transition-colors cursor-pointer ${
            mockOn
              ? 'border-emerald-500/40 bg-emerald-500/15 text-emerald-300'
              : 'border-white/10 bg-[#15171c] text-[#8b919d] hover:text-[#eceef2]'
          }`}
        >
          <Sparkles className="h-3.5 w-3.5" />
          <span>Mock Mode: {mockOn ? 'ON ($0)' : 'OFF'}</span>
        </button>

        <button
          type="button"
          onClick={onKillSwitch}
          className={`flex items-center gap-2 rounded-lg border px-3.5 py-1.5 text-xs font-semibold tracking-wide uppercase transition-all cursor-pointer ${
            activeCount > 0
              ? 'border-rose-500 bg-rose-600 text-white shadow-lg shadow-rose-950/50 hover:bg-rose-500'
              : 'border-rose-500/40 bg-rose-500/10 text-rose-300 hover:bg-rose-600 hover:text-white'
          }`}
        >
          <OctagonX className="h-4 w-4" />
          <span>Stop All{activeCount > 0 ? ` (${activeCount})` : ''}</span>
        </button>
      </div>
    </header>
  );
}
