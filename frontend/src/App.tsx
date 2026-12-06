import { useCallback, useEffect, useState } from 'react';
import { api } from './api/client';
import { useRealtimeWs } from './api/useRealtimeWs';
import { DiffApprovalModal } from './components/approvals/DiffApprovalModal';
import { HeaderBar } from './components/layout/HeaderBar';
import { Sidebar } from './components/layout/Sidebar';
import { AgentWorkspacePage } from './pages/AgentWorkspacePage';
import { CollaborationPage } from './pages/CollaborationPage';
import { OverviewPage } from './pages/OverviewPage';
import { SettingsPage } from './pages/SettingsPage';
import { TaskManagerPage } from './pages/TaskManagerPage';
import type { ApprovalItem, NavSection, SystemOverview, TaskItem, WsEvent } from './types';

export default function App() {
  const [section, setSection] = useState<NavSection>('overview');
  const [overview, setOverview] = useState<SystemOverview | null>(null);
  const [tasks, setTasks] = useState<TaskItem[]>([]);
  const [approvals, setApprovals] = useState<ApprovalItem[]>([]);
  const [selectedTaskId, setSelectedTaskId] = useState<string | null>(null);
  const [approvalsOpen, setApprovalsOpen] = useState(false);
  const [refreshingSnap, setRefreshingSnap] = useState(false);
  const [collabRefreshTick, setCollabRefreshTick] = useState(0);

  // Live streaming buffers fed by WebSocket
  const [liveStreamByAgent, setLiveStreamByAgent] = useState<Record<string, string>>({});
  const [agentLiveStatus, setAgentLiveStatus] = useState<Record<string, string>>({});
  const [liveTaskStreams, setLiveTaskStreams] = useState<Record<string, string>>({});

  const refreshAll = useCallback(async () => {
    try {
      const [ov, tk, ap] = await Promise.all([
        api.getOverview(),
        api.listTasks(),
        api.listApprovals(),
      ]);
      setOverview(ov);
      setTasks(tk.tasks);
      setApprovals(ap.approvals);
      setCollabRefreshTick((t) => t + 1);
    } catch {
      // backend still starting up
    }
  }, []);

  useEffect(() => {
    refreshAll();
  }, [refreshAll]);

  const handleWsEvent = useCallback(
    (ev: WsEvent) => {
      const p = ev.payload;
      if (ev.type === 'agent_stream_delta') {
        const ag = String(p.agent_id || '');
        const taskId = String(p.task_id || '');
        const phase = String(p.phase || 'analysis');
        const delta = String(p.delta || '');
        if (ag) {
          setLiveStreamByAgent((prev) => ({ ...prev, [ag]: (prev[ag] || '') + delta }));
        }
        if (taskId && taskId !== 'null') {
          const key = `${taskId}:${ag}:${phase}`;
          setLiveTaskStreams((prev) => ({ ...prev, [key]: (prev[key] || '') + delta }));
        }
      } else if (ev.type === 'agent_status') {
        const ag = String(p.agent_id || '');
        const status = String(p.status || 'idle');
        const taskId = String(p.task_id || '');
        const phase = String(p.phase || 'analysis');
        if (ag) {
          setAgentLiveStatus((prev) => ({ ...prev, [ag]: status }));
          if (status !== 'streaming') {
            setLiveStreamByAgent((prev) => {
              const next = { ...prev };
              delete next[ag];
              return next;
            });
          }
        }
        if (taskId && status !== 'streaming') {
          const key = `${taskId}:${ag}:${phase}`;
          setLiveTaskStreams((prev) => {
            const next = { ...prev };
            delete next[key];
            return next;
          });
          setCollabRefreshTick((t) => t + 1);
        }
      } else if (
        ev.type === 'task_updated' ||
        ev.type === 'task_completed' ||
        ev.type === 'task_cancelled' ||
        ev.type === 'kill_switch_activated' ||
        ev.type === 'approval_updated' ||
        ev.type === 'settings_updated'
      ) {
        if (ev.type === 'kill_switch_activated') {
          setLiveStreamByAgent({});
          setLiveTaskStreams({});
          setAgentLiveStatus({});
        }
        refreshAll();
      }
    },
    [refreshAll]
  );

  const { wsConnected } = useRealtimeWs(handleWsEvent);

  const handleKillSwitch = async () => {
    await api.triggerKillSwitch();
    await refreshAll();
  };

  const handleToggleMockMode = async (next: boolean) => {
    await api.updateSystemSettings({ mock_mode: next });
    await refreshAll();
  };

  const handleRefreshSnapshot = async () => {
    if (!overview?.active_project) return;
    setRefreshingSnap(true);
    try {
      await api.refreshSnapshot(overview.active_project.id);
      await refreshAll();
    } finally {
      setRefreshingSnap(false);
    }
  };

  return (
    <div className="flex min-h-screen bg-[#0e0f12] text-[#eceef2]">
      <Sidebar
        activeSection={section}
        onSelectSection={setSection}
        overview={overview}
        wsConnected={wsConnected}
        onOpenApprovals={() => setApprovalsOpen(true)}
      />

      <div className="flex-1 flex flex-col min-w-0">
        <HeaderBar
          overview={overview}
          onKillSwitch={handleKillSwitch}
          onToggleMockMode={handleToggleMockMode}
          onRefreshSnapshot={handleRefreshSnapshot}
          refreshingSnapshot={refreshingSnap}
        />

        <main className="flex-1 p-6 max-w-[1520px] w-full mx-auto">
          {section === 'overview' && (
            <OverviewPage
              overview={overview}
              onNavigate={setSection}
              onRefresh={refreshAll}
              onOpenApprovals={() => setApprovalsOpen(true)}
            />
          )}

          {section === 'agents' && (
            <AgentWorkspacePage
              overview={overview}
              liveStreamByAgent={liveStreamByAgent}
              agentLiveStatus={agentLiveStatus}
            />
          )}

          {section === 'tasks' && (
            <TaskManagerPage
              overview={overview}
              tasks={tasks}
              onRefreshTasks={refreshAll}
              onInspectTask={(taskId) => {
                setSelectedTaskId(taskId);
                setSection('collaboration');
              }}
            />
          )}

          {section === 'collaboration' && (
            <CollaborationPage
              selectedTaskId={selectedTaskId}
              tasks={tasks}
              onSelectTask={setSelectedTaskId}
              liveTaskStreams={liveTaskStreams}
              refreshSignal={collabRefreshTick}
              onOpenApprovals={() => setApprovalsOpen(true)}
            />
          )}

          {section === 'settings' && (
            <SettingsPage overview={overview} onRefresh={refreshAll} />
          )}
        </main>
      </div>

      <DiffApprovalModal
        isOpen={approvalsOpen}
        approvals={approvals}
        onClose={() => setApprovalsOpen(false)}
        onUpdated={refreshAll}
      />
    </div>
  );
}
