import { useEffect, useState } from 'react';
import { Check, KeyRound, Stethoscope, Trash2 } from 'lucide-react';
import { api } from '../api/client';
import type { DiagnosticResult, SystemOverview } from '../types';

interface SettingsPageProps {
  overview: SystemOverview | null;
  onRefresh: () => void;
}

const PROVIDER_META: Record<string, { title: string; envName: string }> = {
  anthropic: { title: 'Anthropic Claude', envName: 'ANTHROPIC_API_KEY' },
  gemini: { title: 'Google Gemini', envName: 'GEMINI_API_KEY' },
  openai: { title: 'OpenAI ChatGPT', envName: 'OPENAI_API_KEY' },
};

export function SettingsPage({ overview, onRefresh }: SettingsPageProps) {
  const [keyInputs, setKeyInputs] = useState<Record<string, string>>({});
  const [modelChoices, setModelChoices] = useState<Record<string, string[]>>({});
  const [customModel, setCustomModel] = useState<Record<string, string>>({});
  const [diagResults, setDiagResults] = useState<Record<string, DiagnosticResult>>({});
  const [busyProvider, setBusyProvider] = useState<string | null>(null);

  const [dailyCap, setDailyCap] = useState<string>(
    String(overview?.settings.daily_cost_limit_usd ?? 10)
  );
  const [maxTurns, setMaxTurns] = useState<string>(
    String(overview?.settings.max_turns_per_task ?? 6)
  );
  const [savedNotice, setSavedNotice] = useState<string | null>(null);

  useEffect(() => {
    ['anthropic', 'gemini', 'openai'].forEach((prov) => {
      api
        .getProviderModels(prov)
        .then((res) => {
          setModelChoices((prev) => ({ ...prev, [prov]: res.models }));
          setCustomModel((prev) => ({ ...prev, [prov]: res.selected_model }));
        })
        .catch(() => {});
    });
  }, []);

  const handleSaveKey = async (provider: string) => {
    const val = (keyInputs[provider] || '').trim();
    if (!val) return;
    setBusyProvider(provider);
    try {
      await api.saveProviderKey(provider, val);
      setKeyInputs((prev) => ({ ...prev, [provider]: '' }));
      onRefresh();
    } finally {
      setBusyProvider(null);
    }
  };

  const handleDiagnose = async (provider: string) => {
    setBusyProvider(provider);
    try {
      const res = await api.diagnoseProvider(provider, false);
      setDiagResults((prev) => ({ ...prev, [provider]: res }));
      onRefresh();
    } finally {
      setBusyProvider(null);
    }
  };

  const handleSaveModel = async (provider: string, modelId: string) => {
    if (!modelId.trim()) return;
    setBusyProvider(provider);
    try {
      await api.updateProviderConfig(provider, { selected_model: modelId.trim() });
      setCustomModel((prev) => ({ ...prev, [provider]: modelId.trim() }));
      onRefresh();
    } finally {
      setBusyProvider(null);
    }
  };

  const handleSaveLimits = async (e: React.FormEvent) => {
    e.preventDefault();
    await api.updateSystemSettings({
      daily_cost_limit_usd: Number(dailyCap),
      max_turns_per_task: Number(maxTurns),
    });
    setSavedNotice('Cost & orchestration guardrails saved.');
    onRefresh();
    window.setTimeout(() => setSavedNotice(null), 2500);
  };

  return (
    <div className="space-y-6">
      {/* Secure Provider Vault & Connection Diagnostics */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-5">
        {(overview?.providers || []).map((p) => {
          const meta = PROVIDER_META[p.provider];
          const diag = diagResults[p.provider];
          const models = modelChoices[p.provider] || [p.selected_model];

          return (
            <div
              key={p.provider}
              className="rounded-xl border border-white/8 bg-[#15171c] p-5 flex flex-col justify-between space-y-4 text-xs"
            >
              <div className="space-y-3">
                <div className="flex items-center justify-between">
                  <div>
                    <h3 className="text-sm font-semibold text-[#eceef2]">{meta.title}</h3>
                    <p className="text-[11px] text-[#8b919d]">{meta.envName}</p>
                  </div>
                  <span
                    className={`rounded-full px-2 py-0.5 text-[10px] font-medium ${
                      p.configured
                        ? 'bg-emerald-500/20 text-emerald-300'
                        : 'bg-white/8 text-[#8b919d]'
                    }`}
                  >
                    {p.configured ? `Stored (${p.storage})` : 'No Key Saved'}
                  </span>
                </div>

                {/* Write-only OS Keyring Input */}
                <div className="space-y-1.5">
                  <label className="block text-[#9ba1ae]">
                    API Key (Write-only → Windows Keyring)
                  </label>
                  <div className="flex gap-2">
                    <input
                      type="password"
                      autoComplete="off"
                      value={keyInputs[p.provider] || ''}
                      onChange={(e) =>
                        setKeyInputs((prev) => ({ ...prev, [p.provider]: e.target.value }))
                      }
                      placeholder={p.configured ? '•••••••••••••••• (enter new to replace)' : 'Paste API key...'}
                      className="flex-1 rounded-lg border border-white/10 bg-[#0e0f12] px-3 py-1.5 text-xs text-[#eceef2] focus:border-indigo-500 focus:outline-none"
                    />
                    <button
                      type="button"
                      disabled={busyProvider === p.provider || !(keyInputs[p.provider] || '').trim()}
                      onClick={() => handleSaveKey(p.provider)}
                      className="inline-flex items-center gap-1 rounded-lg bg-indigo-600 px-3 py-1.5 text-white hover:bg-indigo-500 disabled:opacity-45 cursor-pointer"
                    >
                      <KeyRound className="h-3.5 w-3.5" />
                      Save
                    </button>
                    {p.configured && (
                      <button
                        type="button"
                        title="Remove stored key"
                        onClick={async () => {
                          await api.deleteProviderKey(p.provider);
                          onRefresh();
                        }}
                        className="rounded-lg border border-rose-500/30 p-1.5 text-rose-300 hover:bg-rose-500/15 cursor-pointer"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    )}
                  </div>
                </div>

                {/* Configurable Model Picker + Custom Model ID */}
                <div className="space-y-1.5">
                  <label className="block text-[#9ba1ae]">Selected Model Identifier</label>
                  <select
                    value={customModel[p.provider] || p.selected_model}
                    onChange={(e) => handleSaveModel(p.provider, e.target.value)}
                    className="w-full rounded-lg border border-white/10 bg-[#0e0f12] px-3 py-1.5 font-mono text-xs text-[#eceef2]"
                  >
                    {models.map((m) => (
                      <option key={m} value={m}>
                        {m}
                      </option>
                    ))}
                  </select>
                  <div className="flex gap-2 pt-1">
                    <input
                      type="text"
                      value={customModel[p.provider] || ''}
                      onChange={(e) =>
                        setCustomModel((prev) => ({ ...prev, [p.provider]: e.target.value }))
                      }
                      placeholder="Or enter any custom model ID..."
                      className="flex-1 rounded-lg border border-white/10 bg-[#0e0f12] px-2.5 py-1 font-mono text-[11px] text-[#eceef2]"
                    />
                    <button
                      type="button"
                      onClick={() => handleSaveModel(p.provider, customModel[p.provider] || '')}
                      className="rounded-lg border border-white/10 bg-[#1c1f26] px-2.5 py-1 text-[11px] hover:bg-white/10 cursor-pointer"
                    >
                      Set ID
                    </button>
                  </div>
                </div>
              </div>

              {/* 4-Step Connection Diagnostics */}
              <div className="border-t border-white/8 pt-3 space-y-2.5">
                <button
                  type="button"
                  disabled={busyProvider === p.provider}
                  onClick={() => handleDiagnose(p.provider)}
                  className="w-full inline-flex items-center justify-center gap-1.5 rounded-lg border border-white/12 bg-[#1c1f26] py-2 font-medium text-[#eceef2] hover:bg-white/10 cursor-pointer"
                >
                  <Stethoscope className="h-3.5 w-3.5 text-indigo-400" />
                  {busyProvider === p.provider ? 'Testing Connection...' : 'Run 4-Step Diagnostics'}
                </button>

                {diag && (
                  <div className="rounded-lg bg-[#0e0f12] p-3 space-y-1.5 text-[11px]">
                    <div
                      className={`font-semibold ${
                        diag.healthy ? 'text-emerald-400' : 'text-amber-300'
                      }`}
                    >
                      {diag.message}
                    </div>
                    {diag.steps.map((st, idx) => (
                      <div key={idx} className="flex items-center justify-between text-[#9ba1ae]">
                        <span>{st.step}</span>
                        <span className={st.ok ? 'text-emerald-400' : 'text-rose-400'}>
                          {st.ok ? 'PASS' : 'FAIL'}
                        </span>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </div>
          );
        })}
      </div>

      {/* Cost & Execution Limits */}
      <form
        onSubmit={handleSaveLimits}
        className="rounded-xl border border-white/8 bg-[#15171c] p-5 space-y-4 text-xs max-w-2xl"
      >
        <h3 className="text-sm font-semibold text-[#eceef2]">
          Cost Controls &amp; Loop Prevention Limits
        </h3>
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
          <div>
            <label className="block text-[#9ba1ae] mb-1">Daily Estimated Spend Cap ($ USD)</label>
            <input
              type="number"
              step="0.5"
              min="0"
              value={dailyCap}
              onChange={(e) => setDailyCap(e.target.value)}
              className="w-full rounded-lg border border-white/10 bg-[#0e0f12] px-3 py-2 text-[#eceef2]"
            />
          </div>
          <div>
            <label className="block text-[#9ba1ae] mb-1">Max Agent Turns per Task</label>
            <input
              type="number"
              min="1"
              max="20"
              value={maxTurns}
              onChange={(e) => setMaxTurns(e.target.value)}
              className="w-full rounded-lg border border-white/10 bg-[#0e0f12] px-3 py-2 text-[#eceef2]"
            />
          </div>
        </div>

        <div className="flex items-center gap-3">
          <button
            type="submit"
            className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-2 font-medium text-white hover:bg-indigo-500 cursor-pointer"
          >
            <Check className="h-3.5 w-3.5" />
            Save Guardrails
          </button>
          {savedNotice && <span className="text-emerald-400">{savedNotice}</span>}
        </div>
      </form>
    </div>
  );
}
