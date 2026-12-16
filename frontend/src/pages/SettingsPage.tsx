import { useEffect, useState } from 'react';
import {
  Check,
  Eye,
  EyeOff,
  KeyRound,
  ShieldCheck,
  Sparkles,
  Stethoscope,
  Trash2,
} from 'lucide-react';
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

function splitKeysLocallyByProvider(rawText: string): Record<string, string> {
  const found: Record<string, string> = {};
  const anth = rawText.match(/sk-ant-[A-Za-z0-9_-]{12,}/);
  if (anth) found.anthropic = anth[0];
  const gem = rawText.match(/(?:AIza[A-Za-z0-9_-]{20,}|AQ\.[A-Za-z0-9_-]{20,})/);
  if (gem) found.gemini = gem[0];
  const oai = rawText.match(/sk-(?!ant-)[A-Za-z0-9_-]{16,}/);
  if (oai) found.openai = oai[0];
  return found;
}

export function SettingsPage({ overview, onRefresh }: SettingsPageProps) {
  const [bulkKeys, setBulkKeys] = useState('');
  const [showBulkKeys, setShowBulkKeys] = useState(false);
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
  const [visibleKeys, setVisibleKeys] = useState<Record<string, boolean>>({});
  const [revealHint, setRevealHint] = useState<Record<string, string>>({});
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
    setBulkKeys(trimmed);
    const localSplit = splitKeysLocallyByProvider(trimmed);
    if (Object.keys(localSplit).length > 0) {
      setKeyInputs((prev) => ({ ...prev, ...localSplit }));
    }

    setBulkImporting(true);
    setBulkError(null);
    try {
      const res = await api.autoImportKeys(trimmed);
      setBulkReport(res.imported);
      // Sync selected models & diagnostics to cards immediately
      for (const item of res.imported) {
        setCustomModel((prev) => ({ ...prev, [item.provider]: item.selected_model }));
      }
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
    setRevealHint((prev) => ({ ...prev, [provider]: '' }));
    try {
      const saved = await api.saveProviderKey(provider, val);
      const targetProv = saved.provider || provider;
      // Keep pasted key in input state (masked by default, toggleable via Eye icon)
      setKeyInputs((prev) => ({
        ...prev,
        ...(targetProv !== provider ? { [provider]: '' } : {}),
        [targetProv]: val,
      }));
      const diag = await api.diagnoseProvider(targetProv, true);
      setDiagResults((prev) => ({ ...prev, [targetProv]: diag }));
      if (diag.selected_model) {
        setCustomModel((prev) => ({ ...prev, [targetProv]: diag.selected_model }));
      }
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
      if (res.selected_model) {
        setCustomModel((prev) => ({ ...prev, [provider]: res.selected_model }));
      }
      refreshAllModelLists();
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
      {/* Smart One-Paste Multi-Key Auto-Detector (Masked by Default + Show/Hide Toggle) */}
      <div className="rounded-xl border border-indigo-500/35 bg-gradient-to-br from-indigo-500/12 via-[#15171c] to-[#15171c] p-5 space-y-3 text-xs">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Sparkles className="h-4 w-4 text-indigo-400" />
            <h3 className="text-sm font-semibold text-[#eceef2]">
              Smart Paste — Auto-Detect All API Keys &amp; Models
            </h3>
          </div>
          <div className="flex items-center gap-2">
            {bulkKeys.length > 0 && (
              <button
                type="button"
                onClick={() => setShowBulkKeys((v) => !v)}
                className="inline-flex items-center gap-1 rounded-md border border-white/12 bg-[#0e0f12] px-2.5 py-1 text-[11px] text-[#eceef2] hover:bg-white/10 cursor-pointer"
              >
                {showBulkKeys ? (
                  <>
                    <EyeOff className="h-3.5 w-3.5 text-amber-300" />
                    Hide Pasted Keys
                  </>
                ) : (
                  <>
                    <Eye className="h-3.5 w-3.5 text-indigo-300" />
                    Show Pasted Keys
                  </>
                )}
              </button>
            )}
            {bulkKeys.length > 0 && (
              <button
                type="button"
                onClick={() => {
                  setBulkKeys('');
                  setBulkError(null);
                }}
                className="rounded-md border border-white/10 bg-[#0e0f12] px-2 py-1 text-[11px] text-[#8b919d] hover:text-white cursor-pointer"
              >
                Clear Box
              </button>
            )}
          </div>
        </div>

        <p className="text-[#9ba1ae]">
          Paste <strong>1, 2, or all 3 API keys together</strong> below (Claude <code>sk-ant-...</code>, Gemini <code>AIza...</code> / <code>AQ....</code>, OpenAI <code>sk-...</code>). Keys stay masked (`••••`) by default — use Backspace/Delete freely or click <strong>Show Pasted Keys</strong> anytime.
        </p>

        <div className="flex flex-col sm:flex-row gap-3">
          <input
            type="text"
            name="smart_paste_multi_api_tokens"
            autoComplete="off"
            spellCheck={false}
            data-1p-ignore="true"
            data-lpignore="true"
            data-form-type="other"
            value={bulkKeys}
            onChange={(e) => {
              setBulkKeys(e.target.value);
              if (!e.target.value.trim()) {
                setBulkError(null);
              }
            }}
            onPaste={(e) => {
              const pasted = e.clipboardData.getData('text').trim();
              if (!pasted) return;
              e.preventDefault();
              const el = e.currentTarget;
              const start = el.selectionStart ?? 0;
              const end = el.selectionEnd ?? bulkKeys.length;
              const normalized = pasted.replace(/[\r\n]+/g, '  ');
              const nextVal =
                start !== end
                  ? (bulkKeys.slice(0, start) + normalized + bulkKeys.slice(end)).trim()
                  : normalized;
              setBulkKeys(nextVal);
              if (
                nextVal.includes('sk-') ||
                nextVal.includes('AIza') ||
                nextVal.includes('AQ.')
              ) {
                void runBulkAutoImport(nextVal);
              }
            }}
            placeholder="Paste any or all API keys here (Backspace/Delete works normally, click Show Pasted Keys to view)..."
            className={`flex-1 rounded-lg border border-white/12 bg-[#0e0f12] px-3.5 py-2.5 font-mono text-xs text-[#eceef2] focus:border-indigo-500 focus:outline-none ${
              bulkKeys.length > 0 && !showBulkKeys ? 'masked-api-input' : ''
            }`}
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
          const currentInput = keyInputs[p.provider] || '';
          const isVisible = Boolean(visibleKeys[p.provider]);
          const savedLen = p.key_length || 28;
          const serverDots = '•'.repeat(Math.min(Math.max(savedLen, 18), 34));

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
                      <strong>Encrypted Key Active</strong> ({p.key_length ? `${p.key_length} chars` : 'saved'}). Use the eye icon to view keys pasted in this session.
                    </span>
                  </div>
                )}

                {/* Masked Input with Show/Hide Eye Toggle */}
                <div className="space-y-1.5">
                  <label className="block text-[#9ba1ae]">
                    {p.configured ? 'Stored / Pasted API Key' : 'Paste API Key (auto-saves on paste)'}
                  </label>
                  <div className="flex gap-1.5">
                    <div className="relative flex-1">
                      <input
                        type="text"
                        name={`api_token_${p.provider}_secret`}
                        autoComplete="off"
                        spellCheck={false}
                        data-1p-ignore="true"
                        data-lpignore="true"
                        data-form-type="other"
                        value={currentInput}
                        onChange={(e) => {
                          setRevealHint((prev) => ({ ...prev, [p.provider]: '' }));
                          setKeyInputs((prev) => ({ ...prev, [p.provider]: e.target.value }));
                        }}
                        onPaste={(e) => {
                          const pasted = e.clipboardData.getData('text').trim();
                          if (pasted.length >= 16) {
                            e.preventDefault();
                            void handleSaveKey(p.provider, pasted);
                          }
                        }}
                        placeholder={
                          p.configured
                            ? `${serverDots} (saved)`
                            : `Paste ${meta.prefixHint} key...`
                        }
                        className={`w-full rounded-lg border border-white/10 bg-[#0e0f12] pl-3 pr-8 py-1.5 font-mono text-xs text-[#eceef2] focus:border-indigo-500 focus:outline-none ${
                          currentInput.length > 0 && !isVisible ? 'masked-api-input' : ''
                        }`}
                      />
                      <button
                        type="button"
                        title={isVisible ? 'Hide API key' : 'Show pasted API key'}
                        onClick={() => {
                          if (!currentInput && p.configured) {
                            setRevealHint((prev) => ({
                              ...prev,
                              [p.provider]:
                                'Encrypted in server vault (never sent back after F5). Paste key again to view/replace.',
                            }));
                            return;
                          }
                          setRevealHint((prev) => ({ ...prev, [p.provider]: '' }));
                          setVisibleKeys((prev) => ({
                            ...prev,
                            [p.provider]: !prev[p.provider],
                          }));
                        }}
                        className="absolute right-2 top-1/2 -translate-y-1/2 text-[#8b919d] hover:text-[#eceef2] cursor-pointer"
                      >
                        {isVisible && currentInput ? (
                          <EyeOff className="h-3.5 w-3.5 text-amber-300" />
                        ) : (
                          <Eye className="h-3.5 w-3.5" />
                        )}
                      </button>
                    </div>
                    <button
                      type="button"
                      disabled={busyProvider === p.provider || !currentInput.trim()}
                      onClick={() => void handleSaveKey(p.provider)}
                      className="inline-flex items-center gap-1 rounded-lg bg-indigo-600 px-2.5 py-1.5 text-white hover:bg-indigo-500 disabled:opacity-45 cursor-pointer"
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
                          setKeyInputs((prev) => ({ ...prev, [p.provider]: '' }));
                          onRefresh();
                        }}
                        className="rounded-lg border border-rose-500/30 p-1.5 text-rose-300 hover:bg-rose-500/15 cursor-pointer"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    )}
                  </div>
                  {revealHint[p.provider] && (
                    <p className="text-[10px] text-amber-300">{revealHint[p.provider]}</p>
                  )}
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
