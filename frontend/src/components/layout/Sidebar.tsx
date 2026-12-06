import {
  Activity,
  Bot,
  GitBranch,
  Layers,
  Settings,
  ShieldCheck,
  Terminal,
} from 'lucide-react';
import type { NavSection, SystemOverview } from '../../types';

interface SidebarProps {
  activeSection: NavSection;
  onSelectSection: (sec: NavSection) => void;
  overview: SystemOverview | null;
  wsConnected: boolean;
  onOpenApprovals: () => void;
}

export function Sidebar({
  activeSection,
  onSelectSection,
  overview,
  wsConnected,
  onOpenApprovals,
}: SidebarProps) {
  const navItems: Array<{ id: NavSection; label: string; icon: typeof Activity; badge?: number }> = [
    { id: 'overview', label: 'Overview', icon: Activity },
    { id: 'agents', label: 'Agent Workspace', icon: Bot },
    {
      id: 'tasks',
      label: 'Task Manager',
      icon: Layers,
      badge: overview?.active_running_tasks || 0,
    },
    { id: 'collaboration', label: 'Collaboration View', icon: GitBranch },
    { id: 'settings', label: 'Settings & Keys', icon: Settings },
  ];

  const pendingApprovals = overview?.pending_approvals ?? 0;

  return (
    <aside className="w-64 shrink-0 border-r border-white/8 bg-[#13151a] p-4 flex flex-col justify-between">
      <div>
        <div className="flex items-center gap-3 px-2 pb-5 border-b border-white/8">
          <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-indigo-500/15 border border-indigo-500/30 text-indigo-300">
            <Terminal className="h-4 w-4" />
          </div>
          <div>
            <h1 className="text-sm font-semibold tracking-tight text-[#eceef2]">
              AI Dev Team
            </h1>
            <p className="text-[11px] text-[#8b919d]">Multi-Agent Orchestrator</p>
          </div>
        </div>

        <nav className="mt-4 flex flex-col gap-1">
          {navItems.map((item) => {
            const Icon = item.icon;
            const active = activeSection === item.id;
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => onSelectSection(item.id)}
                className={`flex items-center justify-between rounded-lg px-3 py-2.5 text-xs font-medium transition-colors cursor-pointer ${
                  active
                    ? 'bg-indigo-500/15 text-indigo-300 border border-indigo-500/30'
                    : 'text-[#8b919d] hover:bg-white/5 hover:text-[#eceef2] border border-transparent'
                }`}
              >
                <span className="flex items-center gap-2.5">
                  <Icon className="h-4 w-4" />
                  <span>{item.label}</span>
                </span>
                {item.badge ? (
                  <span className="rounded-full bg-indigo-500/25 px-2 py-0.5 text-[10px] text-indigo-200">
                    {item.badge}
                  </span>
                ) : null}
              </button>
            );
          })}
        </nav>

        <button
          type="button"
          onClick={onOpenApprovals}
          className={`mt-5 w-full flex items-center justify-between rounded-lg border px-3 py-2.5 text-xs font-medium transition-colors cursor-pointer ${
            pendingApprovals > 0
              ? 'border-amber-500/40 bg-amber-500/10 text-amber-200 hover:bg-amber-500/15'
              : 'border-white/8 bg-[#191c23] text-[#8b919d] hover:text-[#eceef2]'
          }`}
        >
          <span className="flex items-center gap-2">
            <ShieldCheck className="h-4 w-4" />
            <span>Human Approvals</span>
          </span>
          <span className="rounded-full bg-black/30 px-2 py-0.5 text-[10px]">
            {pendingApprovals}
          </span>
        </button>
      </div>

      <div className="space-y-2.5">
        <div className="rounded-lg border border-white/8 bg-[#191c23] p-3 text-[11px] space-y-1.5">
          <div className="flex items-center justify-between">
            <span className="text-[#8b919d]">WebSocket Stream</span>
            <span
              className={`inline-flex items-center gap-1.5 font-medium ${
                wsConnected ? 'text-emerald-400' : 'text-amber-400'
              }`}
            >
              <span className="h-1.5 w-1.5 rounded-full bg-current" />
              {wsConnected ? 'Live' : 'Reconnecting'}
            </span>
          </div>
          <div className="flex items-center justify-between">
            <span className="text-[#8b919d]">Protected Dir</span>
            <span className="font-mono text-[10px] text-emerald-300/90">
              frames/ locked
            </span>
          </div>
          <p className="pt-1 border-t border-white/6 text-[10px] text-[#757b88] leading-relaxed">
            Local Python Engine — independent of external Antigravity IDE UI.
          </p>
        </div>
      </div>
    </aside>
  );
}
