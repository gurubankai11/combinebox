import { useState } from 'react';
import { AlertTriangle, Check, RotateCcw, ShieldAlert, X } from 'lucide-react';
import { api } from '../../api/client';
import type { ApprovalItem } from '../../types';

interface DiffApprovalModalProps {
  isOpen: boolean;
  approvals: ApprovalItem[];
  onClose: () => void;
  onUpdated: () => void;
}

export function DiffApprovalModal({
  isOpen,
  approvals,
  onClose,
  onUpdated,
}: DiffApprovalModalProps) {
  const [busyId, setBusyId] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  if (!isOpen) return null;

  const handleApprove = async (id: string, force = false) => {
    setBusyId(id);
    setErrorMsg(null);
    try {
      await api.approvePatch(id, force);
      onUpdated();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setBusyId(null);
    }
  };

  const handleReject = async (id: string) => {
    setBusyId(id);
    setErrorMsg(null);
    try {
      await api.rejectPatch(id);
      onUpdated();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setBusyId(null);
    }
  };

  const handleRollback = async (id: string) => {
    setBusyId(id);
    setErrorMsg(null);
    try {
      await api.rollbackPatch(id);
      onUpdated();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setBusyId(null);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-xs">
      <div className="flex max-h-[88vh] w-full max-w-4xl flex-col rounded-xl border border-white/12 bg-[#13151a] shadow-2xl">
        <div className="flex items-center justify-between border-b border-white/8 px-6 py-4">
          <div className="flex items-center gap-2.5">
            <ShieldAlert className="h-5 w-5 text-amber-400" />
            <div>
              <h2 className="text-sm font-semibold text-[#eceef2]">
                Human Code Integration Gate &amp; Checkpoints
              </h2>
              <p className="text-[11px] text-[#8b919d]">
                Quarantined in isolated per-agent Git worktrees until explicitly approved.
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1.5 text-[#8b919d] hover:bg-white/8 hover:text-white cursor-pointer"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="flex-1 overflow-y-auto p-6 space-y-5">
          {errorMsg && (
            <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 p-3 text-xs text-rose-200 flex items-center justify-between gap-3">
              <span>{errorMsg}</span>
            </div>
          )}

          {approvals.length === 0 ? (
            <p className="text-center text-xs text-[#8b919d] py-12">
              No code integration proposals recorded yet. Run a task at Permission Level 3 (Propose) or Level 4 to stage isolated diffs.
            </p>
          ) : (
            approvals.map((item) => (
              <div
                key={item.id}
                className="rounded-xl border border-white/10 bg-[#191c23] overflow-hidden"
              >
                <div className="flex flex-wrap items-center justify-between gap-3 border-b border-white/8 px-4 py-3 text-xs">
                  <div className="flex flex-wrap items-center gap-2.5">
                    <span className="font-mono text-[11px] text-indigo-300">{item.id}</span>
                    <span className="rounded bg-white/8 px-2 py-0.5 uppercase text-[10px] font-semibold">
                      Agent: {item.agent_id}
                    </span>
                    <span className="text-[#8b919d]">
                      Snapshot: <code className="text-[#cfd3dc]">{item.snapshot_id || 'n/a'}</code>
                    </span>
                    <span
                      className={`rounded-full px-2 py-0.5 text-[10px] font-medium ${
                        item.status === 'pending'
                          ? 'bg-amber-500/20 text-amber-300'
                          : item.status === 'approved'
                            ? 'bg-emerald-500/20 text-emerald-300'
                            : 'bg-white/10 text-[#8b919d]'
                      }`}
                    >
                      {item.status}
                    </span>
                  </div>

                  <div className="flex items-center gap-2">
                    {item.status === 'pending' && (
                      <>
                        <button
                          type="button"
                          disabled={busyId === item.id}
                          onClick={() => handleApprove(item.id, false)}
                          className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-emerald-500 disabled:opacity-50 cursor-pointer"
                        >
                          <Check className="h-3.5 w-3.5" />
                          Approve &amp; Integrate
                        </button>
                        {item.drift_warning && (
                          <button
                            type="button"
                            disabled={busyId === item.id}
                            onClick={() => handleApprove(item.id, true)}
                            className="inline-flex items-center gap-1.5 rounded-lg border border-amber-500/50 bg-amber-500/15 px-3 py-1.5 text-xs font-medium text-amber-200 hover:bg-amber-500/25 cursor-pointer"
                          >
                            Force Apply
                          </button>
                        )}
                        <button
                          type="button"
                          disabled={busyId === item.id}
                          onClick={() => handleReject(item.id)}
                          className="inline-flex items-center gap-1.5 rounded-lg border border-white/12 px-3 py-1.5 text-xs text-[#cfd3dc] hover:bg-white/8 cursor-pointer"
                        >
                          Reject
                        </button>
                      </>
                    )}

                    {item.status === 'approved' && item.checkpoint_ref && (
                      <button
                        type="button"
                        disabled={busyId === item.id}
                        onClick={() => handleRollback(item.id)}
                        className="inline-flex items-center gap-1.5 rounded-lg border border-amber-500/40 bg-amber-500/10 px-3 py-1.5 text-xs font-medium text-amber-200 hover:bg-amber-500/20 cursor-pointer"
                      >
                        <RotateCcw className="h-3.5 w-3.5" />
                        Rollback to Checkpoint
                      </button>
                    )}
                  </div>
                </div>

                {item.drift_warning && (
                  <div className="flex items-center gap-2 bg-amber-500/10 px-4 py-2 text-xs text-amber-200 border-b border-amber-500/20">
                    <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
                    <span>{item.drift_warning}</span>
                  </div>
                )}

                <pre className="max-h-72 overflow-auto p-4 text-[11px] font-mono leading-relaxed bg-[#0c0d10]">
                  {(item.diff_preview || '(new file / empty diff)').split('\n').map((line, idx) => {
                    const cls = line.startsWith('+')
                      ? 'text-emerald-300 bg-emerald-500/8'
                      : line.startsWith('-')
                        ? 'text-rose-300 bg-rose-500/8'
                        : line.startsWith('@@')
                          ? 'text-indigo-300'
                          : 'text-[#a9afbc]';
                    return (
                      <div key={idx} className={`px-1 ${cls}`}>
                        {line}
                      </div>
                    );
                  })}
                </pre>
              </div>
            ))
          )}
        </div>
      </div>
    </div>
  );
}
