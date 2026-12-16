export type NavSection = 'overview' | 'agents' | 'tasks' | 'collaboration' | 'settings';

export interface ProviderState {
  provider: 'anthropic' | 'gemini' | 'openai';
  configured: boolean;
  storage: string;
  key_length?: number;
  enabled: boolean;
  ready: boolean;
  mock_active: boolean;
  selected_model: string;
  last_diag_status: string;
  last_diag_latency_ms: number | null;
  last_diag_message: string;
}

export interface AgentProfile {
  id: 'claude' | 'gemini' | 'openai' | 'orchestrator';
  display_name: string;
  role_title: string;
  provider: string;
  accent_color: string;
  responsibilities: string[];
}

export interface ActiveProject {
  id: string;
  name: string;
  root_path: string;
  permission_level: number;
  excluded_patterns: string;
  active_snapshot_id: string | null;
  created_at: string;
}

export interface ActiveSnapshot {
  id: string;
  git_commit_sha: string | null;
  is_dirty: number;
  merkle_root_sha256: string;
  file_count: number;
  created_at: string;
}

export interface UsageByProvider {
  provider: string;
  requests: number;
  input_tokens: number;
  output_tokens: number;
  estimated_cost_usd: number;
}

export interface UsageSummary {
  is_estimated_billing_disclaimer: string;
  daily_estimated_usd: number;
  daily_limit_usd: number;
  total_estimated_usd: number;
  total_requests: number;
  failed_requests: number;
  by_provider: UsageByProvider[];
}

export interface SystemOverview {
  app_name: string;
  version: string;
  engine_distinction: {
    coordinator: string;
    claims_native_antigravity_ide_control: boolean;
    protected_paths: string[];
  };
  mock_mode: boolean;
  active_running_tasks: number;
  active_task_ids: string[];
  pending_approvals: number;
  task_counts: {
    running: number;
    completed: number;
    awaiting_approval: number;
    failed: number;
  };
  active_project: ActiveProject | null;
  active_snapshot: ActiveSnapshot | null;
  providers: ProviderState[];
  agents: AgentProfile[];
  usage: UsageSummary;
  settings: {
    mock_mode?: boolean;
    daily_cost_limit_usd?: number;
    max_turns_per_task?: number;
    default_permission_level?: number;
  };
}

export interface TaskItem {
  id: string;
  project_id: string | null;
  snapshot_id: string | null;
  title: string;
  description: string;
  classification: string;
  selection_mode: 'manual' | 'auto';
  mode: 'independent' | 'peer_review' | 'managed';
  permission_level: number;
  status: string;
  selected_agents: Array<'claude' | 'gemini' | 'openai'>;
  max_turns: number;
  mock_mode: number;
  consolidated_output: string | null;
  conflicts: Array<{
    type: string;
    file: string;
    agents: string[];
    summary: string;
  }>;
  estimated_cost_usd: number;
  created_at: string;
  updated_at: string;
}

export interface AgentMessage {
  id: string;
  task_id: string | null;
  agent_id: string;
  snapshot_id: string | null;
  phase: string;
  role: string;
  content: string;
  turn_index: number;
  input_tokens: number;
  output_tokens: number;
  estimated_cost_usd: number;
  duration_ms: number;
  created_at: string;
}

export interface ApprovalItem {
  id: string;
  task_id: string;
  snapshot_id: string | null;
  agent_id: string;
  action_type: string;
  worktree_run_id: string | null;
  files_changed?: string[];
  diff_preview: string;
  command: string | null;
  checkpoint_ref: string | null;
  drift_warning: string | null;
  status: 'pending' | 'approved' | 'rejected' | 'rolled_back';
  created_at: string;
  resolved_at: string | null;
}

export interface DiagnosticResult {
  provider: string;
  configured: boolean;
  storage: string;
  healthy: boolean;
  selected_model: string;
  latency_ms: number | null;
  error_category: string | null;
  message: string;
  steps: Array<{ step: string; ok: boolean; detail: string }>;
}

export interface WsEvent {
  type: string;
  payload: Record<string, unknown>;
}
