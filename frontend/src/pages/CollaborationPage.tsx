import { useEffect, useState } from 'react';
import { AlertTriangle, CheckCircle2, FileDiff } from 'lucide-react';
import { api } from '../api/client';
import type { AgentMessage, ApprovalItem, TaskItem } from '../types';

interface CollaborationPageProps {
  selectedTaskId: string | null;
  tasks: TaskItem[];
  onSelectTask: (id: string) => void;
  liveTaskStreams: Record<string, string>;
  refreshSignal: number;
  onOpenApprovals: () => void;
}

export function CollaborationPage({
  selectedTaskId,
  tasks,
  onSelectTask,
  liveTaskStreams,
  refreshSignal,
  onOpenApprovals,
}: CollaborationPageProps) {
  const activeId = selectedTaskId || (tasks[0]?.id ?? null);
  const [detail, setDetail] = useState<{
    task: TaskItem;
    messages: AgentMessage[];
    approvals: ApprovalItem[];
  } | null>(null);

  useEffect(() => {
    if (!activeId) {
      setDetail(null);
      return;
    }
    api
      .getTaskDetail(activeId)
      .then(setDetail)
      .catch(() => setDetail(null));
  }, [activeId, refreshSignal]);

  if (!activeId || !detail) {
    return (
      <div className="rounded-xl border border-white/8 bg-[#15171c] p-12 text-center text-xs text-[#8b919d]">
        Select or launch a task in Task Manager to inspect multi-agent responses, peer reviews, conflicts, and consolidated recommendations.
      </div>
    );
  }

  const { task, messages, approvals } = detail;
  const primaryMessages = messages.filter(
    (m) => m.agent_id !== 'orchestrator' && m.phase !== 'peer_review'
  );
  const peerReviews = messages.filter((m) => m.phase === 'peer_review');

  return (
    <div className="space-y-6">
      {/* Task Selector & Snapshot Provenance Header */}
      <div className="flex flex-wrap items-center justify-between gap-4 rounded-xl border border-white/8 bg-[#15171c] p-4">
        <div className="flex flex-wrap items-center gap-3">
          <select
            value={activeId}
            onChange={(e) => onSelectTask(e.target.value)}
            className="rounded-lg border border-white/10 bg-[#0e0f12] px-3 py-1.5 text-xs font-medium text-[#eceef2]"
          >
            {tasks.map((t) => (
              <option key={t.id} value={t.id}>
                {t.title} ({t.status})
              </option>
            ))}
          </select>
          <span className="rounded bg-white/8 px-2 py-1 text-[11px] text-[#cfd3dc]">
            Mode: {task.mode}
          </span>
          {task.snapshot_id && (
            <span className="font-mono text-[11px] text-indigo-300">
              Snapshot: {task.snapshot_id}
            </span>
          )}
        </div>

        {approvals.length > 0 && (
          <button
            type="button"
            onClick={onOpenApprovals}
            className="inline-flex items-center gap-1.5 rounded-lg bg-amber-500/20 border border-amber-500/40 px-3 py-1.5 text-xs font-medium text-amber-200 hover:bg-amber-500/30 cursor-pointer"
          >
            <FileDiff className="h-3.5 w-3.5" />
            Review {approvals.length} Staged Worktree Diff(s)
          </button>
        )}
      </div>

      {/* Conflict Alert Banner */}
      {task.conflicts.length > 0 && (
        <div className="rounded-xl border border-amber-500/40 bg-amber-500/10 p-4 space-y-1.5">
          <div className="flex items-center gap-2 text-xs font-semibold text-amber-200">
            <AlertTriangle className="h-4 w-4" />
            <span>Conflicting Agent Proposals Detected</span>
          </div>
          {task.conflicts.map((c, idx) => (
            <p key={idx} className="text-xs text-amber-100/90">
              • <code>{c.file}</code>: {c.summary}
            </p>
          ))}
        </div>
      )}

      {/* Live Streaming Buffers (While Task is Running) */}
      {Object.keys(liveTaskStreams)
        .filter((k) => k.startsWith(`${task.id}:`))
        .map((streamKey) => {
          const [, agId, phase] = streamKey.split(':');
          return (
            <div
              key={streamKey}
              className="rounded-xl border border-indigo-500/40 bg-[#181b24] p-4 text-xs"
            >
              <div className="mb-2 text-[10px] font-semibold uppercase text-indigo-300 animate-pulse">
                Live Stream • {agId} ({phase})
              </div>
              <div className="whitespace-pre-wrap text-[#eceef2]">
                {liveTaskStreams[streamKey]}
              </div>
            </div>
          );
        })}

      {/* Primary Agent Responses */}
      <div>
        <h3 className="mb-3 text-xs font-semibold uppercase tracking-wider text-[#8b919d]">
          Specialist Agent Analyses ({primaryMessages.length})
        </h3>
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
          {primaryMessages.map((m) => (
            <div
              key={m.id}
              className="rounded-xl border border-white/8 bg-[#15171c] p-5 text-xs space-y-2.5"
            >
              <div className="flex items-center justify-between border-b border-white/8 pb-2">
                <span className="font-semibold uppercase text-indigo-300">
                  {m.agent_id} • {m.phase}
                </span>
                <span className="text-[10px] text-[#8b919d]">
                  {m.duration_ms.toFixed(0)} ms • ${m.estimated_cost_usd.toFixed(5)}
                </span>
              </div>
              <div className="whitespace-pre-wrap leading-relaxed text-[#e2e5ec]">
                {m.content}
              </div>
            </div>
          ))}
        </div>
      </div>

      {/* Agent-to-Agent Peer Reviews (Mode B) */}
      {peerReviews.length > 0 && (
        <div>
          <h3 className="mb-3 text-xs font-semibold uppercase tracking-wider text-[#8b919d]">
            Cross-Agent Peer Reviews ({peerReviews.length})
          </h3>
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            {peerReviews.map((m) => (
              <div
                key={m.id}
                className="rounded-xl border border-sky-500/25 bg-[#151821] p-5 text-xs space-y-2.5"
              >
                <div className="flex items-center justify-between border-b border-white/8 pb-2">
                  <span className="font-semibold uppercase text-sky-300">
                    Reviewer: {m.agent_id}
                  </span>
                  <span className="text-[10px] text-[#8b919d]">
                    {m.duration_ms.toFixed(0)} ms
                  </span>
                </div>
                <div className="whitespace-pre-wrap leading-relaxed text-[#e2e5ec]">
                  {m.content}
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Final Consolidated Answer */}
      {task.consolidated_output && (
        <div className="rounded-xl border border-emerald-500/30 bg-[#131918] p-6 text-xs space-y-3">
          <div className="flex items-center gap-2 text-emerald-300 font-semibold text-sm">
            <CheckCircle2 className="h-4 w-4" />
            <span>Final Consolidated Recommendation (Local Lead Orchestrator)</span>
          </div>
          <div className="whitespace-pre-wrap leading-relaxed text-[#e6ecea]">
            {task.consolidated_output}
          </div>
        </div>
      )}
    </div>
  );
}
