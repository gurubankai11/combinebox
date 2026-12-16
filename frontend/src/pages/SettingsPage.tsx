import { useEffect, useState } from 'react';
import { Check, KeyRound, ShieldCheck, Sparkles, Stethoscope, Trash2 } from 'lucide-react';
import { api } from '../api/client';
import type { DiagnosticResult, SystemOverview } from '../types';

interface SettingsPageProps {
  overview: SystemOverview | null;
  onRefresh: () => void;
}

const PROVIDER_META: Record<string, { title: string; envName: string; prefixHint: string }> = {
  anthropic: { title: 'Anthropic Claude', envName: 'ANTHROPIC_API_KEY', prefixHint: 'sk-ant-...' },
  gemini: { title: 'Google Gemini', envName: 'GEMINI_API_KEY', prefixHint: 'AIza... / AQ....' },
  openai: { title: 'OpenAI ChatGPT', envName: 'OPENAI_API_KEY', prefixHint: 'sk-...' },
};

export function SettingsPage({ overview, onRefresh }: SettingsPageProps) {
  const [bulkKeys, setBulkKeys] = useState('');
  const [bulkImporting, setBulkImporting] = useState(false);
  const [bulkReport, setBulkReport] = useState<
    Array<{
      provider: string;
      selected_model: string;
      healthy: boolean;
      message: string;
      storage: string;
    }>
  >([]);
  const [bulkError, setBulkError] = useState<string | null>(null);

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

  const refreshAllModelLists = () => {
    ['anthropic', 'gemini', 'openai'].forEach((prov) => {
      api
        .getProviderModels(prov)
        .then((res) => {
          setModelChoices((prev) => ({ ...prev, [prov]: res.models }));
          setCustomModel((prev) => ({ ...prev, [prov]: res.selected_model }));
        })
        .catch(() => {});
    });
  };

  useEffect(() => {
    refreshAllModelLists();
  }, []);

  const runBulkAutoImport = async (textToImport: string) => {
    const trimmed = textToImport.trim();
    if (!trimmed) return;
    setBulkImporting(true);
    setBulkError(null);
    try {
      const res = await api.autoImportKeys(trimmed);
      setBulkReport(res.imported);
      setBulkKeys('');
      refreshAllModelLists();
      onRefresh();
    } catch (err) {
      setBulkError(err instanceof Error ? err.message : String(err));
    } finally {
      setBulkImporting(false);
    }
  };

  const handleSaveKey = async (provider: string, rawOverride?: string) => {
    const val = (rawOverride ?? keyInputs[provider] ?? '').trim();
    if (!val) return;
    setBusyProvider(provider);
    try {
      const saved = await api.saveProviderKey(provider, val);
      const targetProv = saved.provider || provider;
      setKeyInputs((prev) => ({ ...prev, [provider]: '', [targetProv]: '' }));
      const diag = await api.diagnoseProvider(targetProv, true);
      setDiagResults((prev) => ({ ...prev, [targetProv]: diag }));
      refreshAllModelLists();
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
      {/* Smart One-Paste Multi-Key Auto-Detector */}
      <div className="rounded-xl border border-indigo-500/35 bg-gradient-to-br from-indigo-500/12 via-[#15171c] to-[#15171c] p-5 space-y-3 text-xs">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Sparkles className="h-4 w-4 text-indigo-400" />
            <h3 className="text-sm font-semibold text-[#eceef2]">
              Smart Paste — Auto-Detect All API Keys &amp; Models
            </h3>
          </div>
          <span className="text-[11px] text-indigo-300">
            Auto-detects Claude (<code>sk-ant-...</code>), Gemini (<code>AIza...</code>), and OpenAI (<code>sk-...</code>)
          </span>
        </div>

        <p className="text-[#9ba1ae]">
          Paste <strong>1, 2, or all 3 API keys together</strong> below. As soon as you paste, it automatically identifies each provider, saves them to the encrypted vault, selects the best working model for your account, and verifies live connectivity.
        </p>

        <div className="flex flex-col sm:flex-row gap-3">
          <textarea
            rows={2}
            value={bulkKeys}
            onChange={(e) => setBulkKeys(e.target.value)}
            onPaste={(e) => {
              const pasted = e.clipboardData.getData('text');
              if (
                pasted &&
                (pasted.includes('sk-') || pasted.includes('AIza') || pasted.includes('AQ.'))
              ) {
                e.preventDefault();
                void runBulkAutoImport(pasted);
              }
            }}
            placeholder="Paste any or all API keys here (one per line, space-separated, or .env format)..."
            className="flex-1 rounded-lg border border-white/12 bg-[#0e0f12] px-3 py-2 font-mono text-xs text-[#eceef2] focus:border-indigo-500 focus:outline-none"
          />
          <button
            type="button"
            disabled={bulkImporting || !bulkKeys.trim()}
            onClick={() => void runBulkAutoImport(bulkKeys)}
            className="shrink-0 inline-flex items-center justify-center gap-2 rounded-lg bg-indigo-600 px-4 py-2.5 font-semibold text-white hover:bg-indigo-500 disabled:opacity-45 cursor-pointer"
          >
            <Sparkles className="h-3.5 w-3.5" />
            {bulkImporting ? 'Auto-Detecting & Verifying...' : 'Auto-Detect & Connect'}
          </button>
        </div>

        {bulkError && (
          <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 p-2.5 text-rose-200">
            {bulkError}
          </div>
        )}

        {bulkReport.length > 0 && (
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-2.5 pt-1">
            {bulkReport.map((item) => (
              <div
                key={item.provider}
                className={`rounded-lg border p-2.5 ${
                  item.healthy
                    ? 'border-emerald-500/35 bg-emerald-500/10 text-emerald-200'
                    : 'border-amber-500/35 bg-amber-500/10 text-amber-200'
                }`}
              >
                <div className="font-semibold capitalize">
                  {item.provider} → <span className="font-mono">{item.selected_model}</span>
                </div>
                <div className="mt-0.5 text-[11px] opacity-90">{item.message}</div>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Individual Provider Cards */}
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
                    <p className="text-[11px] text-[#8b919d]">
                      {meta.envName} ({meta.prefixHint})
                    </p>
                  </div>
                  <span
                    className={`rounded-full px-2.5 py-0.5 text-[10px] font-semibold ${
                      p.configured
                        ? 'bg-emerald-500/20 text-emerald-300 border border-emerald-500/30'
                        : 'bg-white/8 text-[#8b919d]'
                    }`}
                  >
                    {p.configured ? `✓ Active (${p.storage})` : 'No Key Saved'}
                  </span>
                </div>

                {p.configured && (
                  <div className="flex items-center gap-2 rounded-lg border border-emerald-500/30 bg-emerald-500/10 px-3 py-2 text-[11px] text-emerald-200">
                    <ShieldCheck className="h-4 w-4 shrink-0 text-emerald-400" />
                    <span>
                      <strong>Key Saved &amp; Active.</strong> Input stays blank on F5 refresh so your secret is never exposed to the browser.
                    </span>
                  </div>
                )}

                {/* Auto-saving Write-only Key Input */}
                <div className="space-y-1.5">
                  <label className="block text-[#9ba1ae]">
                    {p.configured ? 'Replace Stored API Key (auto-saves on paste)' : 'Paste API Key (auto-saves on paste)'}
                  </label>
                  <div className="flex gap-2">
                    <input
                      type="text"
                      name={`api_token_${p.provider}_secret`}
                      autoComplete="off"
                      spellCheck={false}
                      data-1p-ignore="true"
                      data-lpignore="true"
                      data-form-type="other"
                      value={keyInputs[p.provider] || ''}
                      onChange={(e) =>
                        setKeyInputs((prev) => ({ ...prev, [p.provider]: e.target.value }))
                      }
                      onPaste={(e) => {
                        const pasted = e.clipboardData.getData('text').trim();
                        if (pasted.length >= 16) {
                          e.preventDefault();
                          void handleSaveKey(p.provider, pasted);
                        }
                      }}
                      placeholder={
                        p.configured
                          ? 'Key already saved — paste new key to replace'
                          : `Paste ${meta.prefixHint} key...`
                      }
                      className={`flex-1 rounded-lg border border-white/10 bg-[#0e0f12] px-3 py-1.5 text-xs text-[#eceef2] focus:border-indigo-500 focus:outline-none ${
                        (keyInputs[p.provider] || '').length > 0 ? 'masked-api-input' : ''
                      }`}
                    />
                    <button
                      type="button"
                      disabled={busyProvider === p.provider || !(keyInputs[p.provider] || '').trim()}
                      onClick={() => void handleSaveKey(p.provider)}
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
                    onChange={(e) => void handleSaveModel(p.provider, e.target.value)}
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
                      onClick={() => void handleSaveModel(p.provider, customModel[p.provider] || '')}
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
                  onClick={() => void handleDiagnose(p.provider)}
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
