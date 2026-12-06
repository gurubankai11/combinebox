import { useEffect, useState } from 'react';
import { Send, Cpu } from 'lucide-react';
import { api } from '../api/client';
import type { AgentMessage, SystemOverview } from '../types';

interface AgentWorkspacePageProps {
  overview: SystemOverview | null;
  liveStreamByAgent: Record<string, string>;
  agentLiveStatus: Record<string, string>;
}

export function AgentWorkspacePage({
  overview,
  liveStreamByAgent,
  agentLiveStatus,
}: AgentWorkspacePageProps) {
  const [selectedAgent, setSelectedAgent] = useState<'claude' | 'gemini' | 'openai' | 'orchestrator'>('claude');
  const [messages, setMessages] = useState<AgentMessage[]>([]);
  const [prompt, setPrompt] = useState('');
  const [sending, setSending] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const loadHistory = async (agentId: string) => {
    try {
      const res = await api.getAgentMessages(agentId);
      setMessages(res.messages);
    } catch {
      setMessages([]);
    }
  };

  useEffect(() => {
    loadHistory(selectedAgent);
  }, [selectedAgent, agentLiveStatus[selectedAgent]]);

  const handleSend = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!prompt.trim() || selectedAgent === 'orchestrator') return;
    setSending(true);
    setErr(null);
    const text = prompt.trim();
    setPrompt('');
    try {
      await api.sendDirectAgentChat(
        selectedAgent,
        text,
        overview?.active_project?.id || 'proj_default'
      );
      await loadHistory(selectedAgent);
    } catch (error) {
      setErr(error instanceof Error ? error.message : String(error));
    } finally {
      setSending(false);
    }
  };

  const agents = overview?.agents || [];
  const currentProfile = agents.find((a) => a.id === selectedAgent);

  return (
    <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
      {/* Left 4 Agent Panels Selector */}
      <div className="lg:col-span-4 space-y-3">
        {agents.map((ag) => {
          const active = ag.id === selectedAgent;
          const status = agentLiveStatus[ag.id] || 'idle';
          return (
            <button
              key={ag.id}
              type="button"
              onClick={() => setSelectedAgent(ag.id)}
              className={`w-full text-left rounded-xl border p-4 transition-colors cursor-pointer ${
                active
                  ? 'border-indigo-500/50 bg-[#191c24]'
                  : 'border-white/8 bg-[#15171c] hover:bg-[#191c22]'
              }`}
            >
              <div className="flex items-center justify-between">
                <span className="flex items-center gap-2.5 text-sm font-semibold">
                  <span
                    className="h-2.5 w-2.5 rounded-full"
                    style={{ backgroundColor: ag.accent_color }}
                  />
                  {ag.display_name}
                </span>
                <span
                  className={`rounded-full px-2 py-0.5 text-[10px] uppercase font-medium ${
                    status === 'streaming'
                      ? 'bg-indigo-500/20 text-indigo-300 animate-pulse'
                      : 'bg-white/8 text-[#8b919d]'
                  }`}
                >
                  {status}
                </span>
              </div>
              <p className="mt-1 text-xs text-[#cfd3dc]">{ag.role_title}</p>
              {ag.id === 'orchestrator' && (
                <p className="mt-1.5 text-[10px] text-violet-300/80">
                  Local Python Execution Coordinator (not a remote Antigravity IDE bridge)
                </p>
              )}
            </button>
          );
        })}
      </div>

      {/* Right Individual Conversation History & Direct Chat */}
      <div className="lg:col-span-8 flex flex-col h-[74vh] rounded-xl border border-white/8 bg-[#15171c] overflow-hidden">
        <div className="border-b border-white/8 px-5 py-3.5 flex items-center justify-between">
          <div>
            <h3 className="text-sm font-semibold text-[#eceef2]">
              {currentProfile?.display_name} — {currentProfile?.role_title}
            </h3>
            <p className="text-[11px] text-[#8b919d]">
              Independent conversation context &amp; task-level outputs for this agent
            </p>
          </div>
          <Cpu className="h-4 w-4 text-[#8b919d]" />
        </div>

        <div className="flex-1 overflow-y-auto p-5 space-y-4">
          {messages.length === 0 && !liveStreamByAgent[selectedAgent] ? (
            <p className="text-center text-xs text-[#8b919d] py-16">
              No messages recorded for {currentProfile?.display_name} yet. Send a direct prompt below or run a coordinated task.
            </p>
          ) : (
            messages.map((m) => (
              <div
                key={m.id}
                className={`rounded-xl border p-4 text-xs leading-relaxed ${
                  m.role === 'user'
                    ? 'border-indigo-500/30 bg-indigo-500/10 ml-10'
                    : 'border-white/8 bg-[#191c23] mr-4'
                }`}
              >
                <div className="flex flex-wrap items-center justify-between gap-2 mb-2 text-[10px] text-[#8b919d]">
                  <span className="uppercase font-semibold text-[#cfd3dc]">
                    {m.role === 'user' ? 'You (Direct)' : `${m.agent_id} • ${m.phase}`}
                  </span>
                  <span>
                    {m.snapshot_id ? `Snap: ${m.snapshot_id} • ` : ''}
                    {m.output_tokens > 0 ? `${m.input_tokens}/${m.output_tokens} tok • $${m.estimated_cost_usd.toFixed(5)}` : ''}
                  </span>
                </div>
                <div className="whitespace-pre-wrap text-[#e4e7ee]">{m.content}</div>
              </div>
            ))
          )}

          {liveStreamByAgent[selectedAgent] && (
            <div className="rounded-xl border border-indigo-500/40 bg-[#191c24] p-4 text-xs">
              <div className="mb-1.5 text-[10px] font-semibold uppercase text-indigo-300">
                Streaming Live...
              </div>
              <div className="whitespace-pre-wrap text-[#eceef2]">
                {liveStreamByAgent[selectedAgent]}
              </div>
            </div>
          )}
        </div>

        {err && (
          <div className="bg-rose-500/15 border-t border-rose-500/30 px-4 py-2 text-xs text-rose-200">
            {err}
          </div>
        )}

        {selectedAgent !== 'orchestrator' ? (
          <form onSubmit={handleSend} className="border-t border-white/8 p-3.5 flex gap-2.5">
            <input
              type="text"
              value={prompt}
              onChange={(e) => setPrompt(e.target.value)}
              placeholder={`Message ${currentProfile?.display_name} directly (uses isolated agent history + shared project snapshot)...`}
              className="flex-1 rounded-lg border border-white/10 bg-[#0e0f12] px-3.5 py-2 text-xs text-[#eceef2] focus:border-indigo-500 focus:outline-none"
            />
            <button
              type="submit"
              disabled={sending || !prompt.trim()}
              className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-2 text-xs font-medium text-white hover:bg-indigo-500 disabled:opacity-50 cursor-pointer"
            >
              <Send className="h-3.5 w-3.5" />
              {sending ? 'Sending...' : 'Send'}
            </button>
          </form>
        ) : (
          <div className="border-t border-white/8 p-3.5 text-[11px] text-[#8b919d]">
            The Local Lead Orchestrator synthesizes multi-agent tasks automatically in Task Manager.
          </div>
        )}
      </div>
    </div>
  );
}
