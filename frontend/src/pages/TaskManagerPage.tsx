import { useEffect, useState } from 'react';
import { Eye, Play, Sparkles, XCircle } from 'lucide-react';
import { api } from '../api/client';
import type { SystemOverview, TaskItem } from '../types';

interface TaskManagerPageProps {
  overview: SystemOverview | null;
  tasks: TaskItem[];
  onRefreshTasks: () => void;
  onInspectTask: (taskId: string) => void;
}

const ALL_MODEL_AGENTS: Array<{ id: 'claude' | 'gemini' | 'openai'; label: string; role: string }> = [
  { id: 'claude', label: 'Claude', role: 'Senior Architect' },
  { id: 'gemini', label: 'Gemini', role: 'Frontend & Design' },
  { id: 'openai', label: 'OpenAI', role: 'QA & Problem Solver' },
];

export function TaskManagerPage({
  overview,
  tasks,
  onRefreshTasks,
  onInspectTask,
}: TaskManagerPageProps) {
  const [title, setTitle] = useState('');
  const [description, setDescription] = useState('');
  const [selectionMode, setSelectionMode] = useState<'manual' | 'auto'>('manual');
  const [selectedAgents, setSelectedAgents] = useState<Array<'claude' | 'gemini' | 'openai'>>([
    'claude',
    'gemini',
    'openai',
  ]);
  const [mode, setMode] = useState<'independent' | 'peer_review' | 'managed'>('independent');
  const [permLevel, setPermLevel] = useState<number>(
    overview?.active_project?.permission_level || 2
  );
  const [maxTurns, setMaxTurns] = useState<number>(6);
  const [recommendedInfo, setRecommendedInfo] = useState<{
    classification: string;
    recommended: string[];
  } | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  useEffect(() => {
    const timer = window.setTimeout(async () => {
      if (!title.trim() && !description.trim()) {
        setRecommendedInfo(null);
        return;
      }
      try {
        const rec = await api.recommendAgents(title, description, mode);
        setRecommendedInfo({
          classification: rec.classification,
          recommended: rec.recommended_agents,
        });
      } catch {
        // ignore preview failure
      }
    }, 300);
    return () => window.clearTimeout(timer);
  }, [title, description, mode]);

  const toggleAgentCheckbox = (id: 'claude' | 'gemini' | 'openai') => {
    setSelectedAgents((prev) =>
      prev.includes(id) ? prev.filter((a) => a !== id) : [...prev, id]
    );
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setSubmitting(true);
    setErrorMsg(null);
    try {
      const created = await api.createTask({
        title,
        description,
        project_id: overview?.active_project?.id || 'proj_default',
        selection_mode: selectionMode,
        selected_agents: selectedAgents,
        mode,
        permission_level: permLevel,
        max_turns: maxTurns,
      });
      setTitle('');
      setDescription('');
      onRefreshTasks();
      onInspectTask(created.task_id);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setSubmitting(false);
    }
  };

  const providerMap = {
    claude: overview?.providers.find((p) => p.provider === 'anthropic'),
    gemini: overview?.providers.find((p) => p.provider === 'gemini'),
    openai: overview?.providers.find((p) => p.provider === 'openai'),
  };

  return (
    <div className="grid grid-cols-1 xl:grid-cols-12 gap-6">
      {/* Task Creation Studio */}
      <div className="xl:col-span-5 rounded-xl border border-white/8 bg-[#15171c] p-5">
        <h3 className="text-sm font-semibold text-[#eceef2]">Create Coordinated Task</h3>
        <p className="mt-1 text-xs text-[#8b919d]">
          Select Claude, Gemini, OpenAI, or any subset — or let the cost-aware router choose.
        </p>

        <form onSubmit={handleSubmit} className="mt-4 space-y-4 text-xs">
          <div>
            <label className="block text-[#9ba1ae] mb-1">Task Title</label>
            <input
              type="text"
              required
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              placeholder="e.g., Audit authentication architecture & propose unit tests"
              className="w-full rounded-lg border border-white/10 bg-[#0e0f12] px-3 py-2 text-[#eceef2] focus:border-indigo-500 focus:outline-none"
            />
          </div>

          <div>
            <label className="block text-[#9ba1ae] mb-1">Detailed Instructions</label>
            <textarea
              rows={4}
              required
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              placeholder="Describe the feature, bug, or architectural question. At Level 3+, agents can emit isolated worktree file diffs..."
              className="w-full rounded-lg border border-white/10 bg-[#0e0f12] px-3 py-2 text-[#eceef2] focus:border-indigo-500 focus:outline-none"
            />
          </div>

          {recommendedInfo && (
            <div className="flex items-center justify-between rounded-lg border border-indigo-500/25 bg-indigo-500/8 px-3 py-2 text-[11px]">
              <span className="flex items-center gap-1.5 text-indigo-200">
                <Sparkles className="h-3.5 w-3.5" />
                Detected: <strong>{recommendedInfo.classification}</strong> → Recommended:{' '}
                <strong>{recommendedInfo.recommended.join(', ') || 'none'}</strong>
              </span>
              {selectionMode === 'manual' && recommendedInfo.recommended.length > 0 && (
                <button
                  type="button"
                  onClick={() =>
                    setSelectedAgents(
                      recommendedInfo.recommended as Array<'claude' | 'gemini' | 'openai'>
                    )
                  }
                  className="underline text-indigo-300 hover:text-white cursor-pointer"
                >
                  Apply
                </button>
              )}
            </div>
          )}

          {/* Agent Selection Mode & Combinatorial Checkboxes */}
          <div>
            <div className="flex items-center justify-between mb-2">
              <label className="text-[#9ba1ae]">Agent Assignment</label>
              <div className="inline-flex rounded-lg border border-white/10 bg-[#0e0f12] p-0.5 text-[11px]">
                <button
                  type="button"
                  onClick={() => setSelectionMode('manual')}
                  className={`rounded-md px-2.5 py-1 cursor-pointer ${
                    selectionMode === 'manual' ? 'bg-indigo-600 text-white' : 'text-[#8b919d]'
                  }`}
                >
                  Manual Subset
                </button>
                <button
                  type="button"
                  onClick={() => setSelectionMode('auto')}
                  className={`rounded-md px-2.5 py-1 cursor-pointer ${
                    selectionMode === 'auto' ? 'bg-indigo-600 text-white' : 'text-[#8b919d]'
                  }`}
                >
                  Auto-Route
                </button>
              </div>
            </div>

            {selectionMode === 'manual' && (
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
                {ALL_MODEL_AGENTS.map((ag) => {
                  const checked = selectedAgents.includes(ag.id);
                  const isReady = Boolean(providerMap[ag.id]?.ready);
                  return (
                    <label
                      key={ag.id}
                      className={`flex items-start gap-2 rounded-lg border p-2.5 cursor-pointer transition-colors ${
                        checked
                          ? 'border-indigo-500/50 bg-indigo-500/12'
                          : 'border-white/8 bg-[#0e0f12]'
                      } ${!isReady ? 'opacity-55' : ''}`}
                    >
                      <input
                        type="checkbox"
                        checked={checked}
                        onChange={() => toggleAgentCheckbox(ag.id)}
                        className="mt-0.5 accent-indigo-500"
                      />
                      <div>
                        <div className="font-semibold text-[#eceef2]">{ag.label}</div>
                        <div className="text-[10px] text-[#8b919d]">{ag.role}</div>
                        {!isReady && (
                          <div className="text-[9px] text-amber-300">Needs Key / Mock</div>
                        )}
                      </div>
                    </label>
                  );
                })}
              </div>
            )}
          </div>

          {/* Collaboration Mode & Safety Level */}
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div>
              <label className="block text-[#9ba1ae] mb-1">Collaboration Mode</label>
              <select
                value={mode}
                onChange={(e) => setMode(e.target.value as 'independent' | 'peer_review' | 'managed')}
                className="w-full rounded-lg border border-white/10 bg-[#0e0f12] px-3 py-2 text-[#eceef2]"
              >
                <option value="independent">Mode A — Independent Analysis</option>
                <option value="peer_review">Mode B — Peer Review</option>
                <option value="managed">Mode C — Managed Development</option>
              </select>
            </div>

            <div>
              <label className="block text-[#9ba1ae] mb-1">Permission Level</label>
              <select
                value={permLevel}
                onChange={(e) => setPermLevel(Number(e.target.value))}
                className="w-full rounded-lg border border-white/10 bg-[#0e0f12] px-3 py-2 text-[#eceef2]"
              >
                <option value={1}>L1: Read Context</option>
                <option value={2}>L2: Analyze Only</option>
                <option value={3}>L3: Propose Worktree Diffs</option>
                <option value={4}>L4: Approved Execution</option>
              </select>
            </div>
          </div>

          <div>
            <label className="block text-[#9ba1ae] mb-1">
              Max Agent Turns per Task ({maxTurns})
            </label>
            <input
              type="range"
              min={1}
              max={10}
              value={maxTurns}
              onChange={(e) => setMaxTurns(Number(e.target.value))}
              className="w-full accent-indigo-500"
            />
          </div>

          {errorMsg && (
            <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 p-2.5 text-rose-200">
              {errorMsg}
            </div>
          )}

          <button
            type="submit"
            disabled={submitting}
            className="w-full inline-flex items-center justify-center gap-2 rounded-lg bg-indigo-600 py-2.5 text-xs font-semibold text-white hover:bg-indigo-500 disabled:opacity-50 cursor-pointer"
          >
            <Play className="h-3.5 w-3.5" />
            {submitting ? 'Dispatching...' : 'Launch Multi-Agent Task'}
          </button>
        </form>
      </div>

      {/* Task Execution Queue & History */}
      <div className="xl:col-span-7 rounded-xl border border-white/8 bg-[#15171c] p-5">
        <div className="flex items-center justify-between mb-4">
          <h3 className="text-sm font-semibold text-[#eceef2]">Task Queue &amp; History</h3>
          <span className="text-xs text-[#8b919d]">{tasks.length} tasks</span>
        </div>

        {tasks.length === 0 ? (
          <p className="text-center text-xs text-[#8b919d] py-16">
            No tasks created yet. Configure and launch your first task on the left!
          </p>
        ) : (
          <div className="space-y-3">
            {tasks.map((t) => (
              <div
                key={t.id}
                className="rounded-xl border border-white/8 bg-[#191c23] p-4 flex flex-col sm:flex-row sm:items-center justify-between gap-4"
              >
                <div className="space-y-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="text-sm font-semibold text-[#eceef2]">{t.title}</span>
                    <span
                      className={`rounded-full px-2 py-0.5 text-[10px] font-medium uppercase ${
                        t.status === 'running'
                          ? 'bg-indigo-500/20 text-indigo-300 animate-pulse'
                          : t.status === 'completed'
                            ? 'bg-emerald-500/20 text-emerald-300'
                            : t.status === 'awaiting_approval'
                              ? 'bg-amber-500/20 text-amber-300'
                              : 'bg-rose-500/20 text-rose-300'
                      }`}
                    >
                      {t.status}
                    </span>
                    {Boolean(t.mock_mode) && (
                      <span className="rounded bg-white/8 px-1.5 py-0.5 text-[10px] text-emerald-300">
                        Mock
                      </span>
                    )}
                  </div>

                  <p className="text-xs text-[#8b919d] line-clamp-1">{t.description}</p>

                  <div className="flex flex-wrap items-center gap-3 text-[11px] text-[#9ba1ae]">
                    <span>Mode: <strong className="text-[#cfd3dc]">{t.mode}</strong></span>
                    <span>Agents: <strong className="text-[#cfd3dc]">{t.selected_agents.join(', ')}</strong></span>
                    <span>Est: <code className="text-[#cfd3dc]">${t.estimated_cost_usd.toFixed(5)}</code></span>
                    {t.snapshot_id && (
                      <span className="font-mono text-[10px] text-indigo-300">{t.snapshot_id}</span>
                    )}
                  </div>
                </div>

                <div className="flex items-center gap-2 shrink-0">
                  {t.status === 'running' && (
                    <button
                      type="button"
                      onClick={async () => {
                        await api.cancelTask(t.id);
                        onRefreshTasks();
                      }}
                      className="inline-flex items-center gap-1 rounded-lg border border-rose-500/40 bg-rose-500/10 px-2.5 py-1.5 text-xs text-rose-300 hover:bg-rose-500/20 cursor-pointer"
                    >
                      <XCircle className="h-3.5 w-3.5" />
                      Cancel
                    </button>
                  )}
                  <button
                    type="button"
                    onClick={() => onInspectTask(t.id)}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-white/10 bg-[#222630] px-3 py-1.5 text-xs font-medium text-[#eceef2] hover:bg-indigo-600 cursor-pointer"
                  >
                    <Eye className="h-3.5 w-3.5" />
                    Collaboration View
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
