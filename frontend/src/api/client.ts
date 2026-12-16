import type {
  AgentMessage,
  ApprovalItem,
  DiagnosticResult,
  SystemOverview,
  TaskItem,
} from '../types';

const API_BASE = (import.meta.env.VITE_API_BASE || '').replace(/\/$/, '');

async function requestJson<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${url}`, {
    headers: { 'Content-Type': 'application/json', ...(init?.headers || {}) },
    ...init,
  });
  if (!res.ok) {
    let errText = `HTTP ${res.status}`;
    try {
      const body = await res.json();
      errText = body.detail || body.error || errText;
    } catch {
      // ignore json parse failure
    }
    throw new Error(errText);
  }
  return res.json() as Promise<T>;
}

export const api = {
  getOverview: () => requestJson<SystemOverview>('/api/system/overview'),

  triggerKillSwitch: () =>
    requestJson<{ killed_task_ids: string[]; killed_count: number }>('/api/system/kill-switch', {
      method: 'POST',
    }),

  updateSystemSettings: (patch: {
    mock_mode?: boolean;
    daily_cost_limit_usd?: number;
    max_turns_per_task?: number;
    default_permission_level?: number;
  }) =>
    requestJson('/api/system/settings', {
      method: 'PATCH',
      body: JSON.stringify(patch),
    }),

  saveProviderKey: (provider: string, apiKey: string) =>
    requestJson<{
      provider: string;
      auto_rerouted?: boolean;
      configured: boolean;
      storage: string;
      selected_model?: string;
    }>(
      `/api/providers/${provider}/key`,
      {
        method: 'PUT',
        body: JSON.stringify({ api_key: apiKey }),
      }
    ),

  autoImportKeys: (rawText: string) =>
    requestJson<{
      imported: Array<{
        provider: string;
        configured: boolean;
        storage: string;
        selected_model: string;
        healthy: boolean;
        message: string;
      }>;
    }>('/api/providers/auto-import', {
      method: 'POST',
      body: JSON.stringify({ raw_text: rawText }),
    }),

  deleteProviderKey: (provider: string) =>
    requestJson(`/api/providers/${provider}/key`, { method: 'DELETE' }),

  updateProviderConfig: (
    provider: string,
    body: { selected_model?: string; enabled?: boolean }
  ) =>
    requestJson(`/api/providers/${provider}`, {
      method: 'PATCH',
      body: JSON.stringify(body),
    }),

  getProviderModels: (provider: string) =>
    requestJson<{ provider: string; selected_model: string; models: string[] }>(
      `/api/providers/${provider}/models`
    ),

  diagnoseProvider: (provider: string, forceLive = false) =>
    requestJson<DiagnosticResult>(
      `/api/providers/${provider}/diagnose?force_live=${forceLive}`,
      { method: 'POST' }
    ),

  selectProject: (body: {
    root_path: string;
    name?: string;
    permission_level: number;
  }) =>
    requestJson('/api/projects/select', {
      method: 'POST',
      body: JSON.stringify(body),
    }),

  refreshSnapshot: (projectId: string) =>
    requestJson<{
      snapshot: {
        id: string;
        git_commit_sha: string | null;
        is_dirty: boolean;
        merkle_root_sha256: string;
        file_count: number;
      };
      indexed_files: Array<{ rel_path: string; size_bytes: number; sha256: string }>;
    }>(`/api/projects/${projectId}/snapshot`, { method: 'POST' }),

  recommendAgents: (title: string, description: string, mode: string) => {
    const params = new URLSearchParams({ title, description, mode });
    return requestJson<{
      classification: string;
      ready_agents: string[];
      recommended_agents: Array<'claude' | 'gemini' | 'openai'>;
    }>(`/api/tasks/recommend-agents?${params.toString()}`);
  },

  listTasks: () => requestJson<{ tasks: TaskItem[] }>('/api/tasks'),

  getTaskDetail: (taskId: string) =>
    requestJson<{
      task: TaskItem;
      messages: AgentMessage[];
      approvals: ApprovalItem[];
    }>(`/api/tasks/${taskId}`),

  createTask: (body: {
    title: string;
    description: string;
    project_id: string;
    selection_mode: 'manual' | 'auto';
    selected_agents: Array<'claude' | 'gemini' | 'openai'>;
    mode: 'independent' | 'peer_review' | 'managed';
    permission_level: number;
    max_turns: number;
  }) =>
    requestJson<{
      task_id: string;
      status: string;
      classification: string;
      selected_agents: string[];
    }>('/api/tasks', {
      method: 'POST',
      body: JSON.stringify(body),
    }),

  cancelTask: (taskId: string) =>
    requestJson(`/api/tasks/${taskId}/cancel`, { method: 'POST' }),

  getAgentMessages: (agentId: string) =>
    requestJson<{ agent_id: string; messages: AgentMessage[] }>(
      `/api/tasks/agents/${agentId}/messages`
    ),

  sendDirectAgentChat: (agentId: string, prompt: string, projectId = 'proj_default') =>
    requestJson(`/api/tasks/agents/${agentId}/chat`, {
      method: 'POST',
      body: JSON.stringify({ prompt, project_id: projectId }),
    }),

  listApprovals: () => requestJson<{ approvals: ApprovalItem[] }>('/api/approvals'),

  approvePatch: (approvalId: string, forceDespiteDrift = false) =>
    requestJson(`/api/approvals/${approvalId}/approve`, {
      method: 'POST',
      body: JSON.stringify({ force_despite_drift: forceDespiteDrift }),
    }),

  rejectPatch: (approvalId: string) =>
    requestJson(`/api/approvals/${approvalId}/reject`, { method: 'POST' }),

  rollbackPatch: (approvalId: string) =>
    requestJson(`/api/approvals/${approvalId}/rollback`, { method: 'POST' }),

  runTestCommand: (command: string[], projectId = 'proj_default') =>
    requestJson<{ command: string[]; exit_code: number; stdout: string; stderr: string }>(
      '/api/approvals/run-test-command',
      {
        method: 'POST',
        body: JSON.stringify({ command, project_id: projectId }),
      }
    ),
};
