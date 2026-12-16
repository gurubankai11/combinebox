import json
from datetime import datetime, timezone
from pathlib import Path
import aiosqlite

from app.config import settings, DEFAULT_EXCLUDED_DIRS

SCHEMA_SQL = """
PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS system_settings (
    key TEXT PRIMARY KEY,
    value_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS provider_configs (
    provider TEXT PRIMARY KEY,
    selected_model TEXT NOT NULL,
    enabled INTEGER NOT NULL DEFAULT 1,
    last_diag_status TEXT NOT NULL DEFAULT 'untested',
    last_diag_latency_ms REAL,
    last_diag_message TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS projects (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    root_path TEXT NOT NULL UNIQUE,
    permission_level INTEGER NOT NULL DEFAULT 2,
    excluded_patterns TEXT NOT NULL,
    active_snapshot_id TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS snapshots (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    git_commit_sha TEXT,
    is_dirty INTEGER NOT NULL DEFAULT 0,
    merkle_root_sha256 TEXT NOT NULL,
    file_count INTEGER NOT NULL DEFAULT 0,
    file_hashes_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS tasks (
    id TEXT PRIMARY KEY,
    project_id TEXT REFERENCES projects(id) ON DELETE SET NULL,
    snapshot_id TEXT REFERENCES snapshots(id) ON DELETE SET NULL,
    title TEXT NOT NULL,
    description TEXT NOT NULL,
    classification TEXT NOT NULL DEFAULT 'general',
    selection_mode TEXT NOT NULL DEFAULT 'manual',
    mode TEXT NOT NULL DEFAULT 'independent',
    permission_level INTEGER NOT NULL DEFAULT 2,
    status TEXT NOT NULL DEFAULT 'pending',
    selected_agents_json TEXT NOT NULL DEFAULT '[]',
    max_turns INTEGER NOT NULL DEFAULT 6,
    mock_mode INTEGER NOT NULL DEFAULT 0,
    consolidated_output TEXT,
    conflicts_json TEXT NOT NULL DEFAULT '[]',
    estimated_cost_usd REAL NOT NULL DEFAULT 0.0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS agent_messages (
    id TEXT PRIMARY KEY,
    task_id TEXT REFERENCES tasks(id) ON DELETE CASCADE,
    agent_id TEXT NOT NULL,
    snapshot_id TEXT,
    phase TEXT NOT NULL DEFAULT 'analysis',
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    structured_json TEXT,
    turn_index INTEGER NOT NULL DEFAULT 0,
    input_tokens INTEGER NOT NULL DEFAULT 0,
    output_tokens INTEGER NOT NULL DEFAULT 0,
    estimated_cost_usd REAL NOT NULL DEFAULT 0.0,
    duration_ms REAL NOT NULL DEFAULT 0.0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS worktree_runs (
    id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
    agent_id TEXT NOT NULL,
    snapshot_id TEXT,
    branch_name TEXT NOT NULL,
    worktree_path TEXT NOT NULL,
    base_commit_sha TEXT,
    diff_text TEXT NOT NULL DEFAULT '',
    files_changed_json TEXT NOT NULL DEFAULT '[]',
    has_conflicts INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'isolated',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS approvals (
    id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
    snapshot_id TEXT,
    agent_id TEXT NOT NULL,
    action_type TEXT NOT NULL,
    worktree_run_id TEXT REFERENCES worktree_runs(id) ON DELETE SET NULL,
    files_changed_json TEXT NOT NULL DEFAULT '[]',
    diff_preview TEXT NOT NULL DEFAULT '',
    command TEXT,
    checkpoint_ref TEXT,
    drift_warning TEXT,
    status TEXT NOT NULL DEFAULT 'pending',
    created_at TEXT NOT NULL,
    resolved_at TEXT
);

CREATE TABLE IF NOT EXISTS usage_logs (
    id TEXT PRIMARY KEY,
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    task_id TEXT REFERENCES tasks(id) ON DELETE SET NULL,
    is_mock INTEGER NOT NULL DEFAULT 0,
    input_tokens INTEGER NOT NULL DEFAULT 0,
    output_tokens INTEGER NOT NULL DEFAULT 0,
    estimated_cost_usd REAL NOT NULL DEFAULT 0.0,
    status TEXT NOT NULL DEFAULT 'success',
    created_at TEXT NOT NULL
);
"""


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


async def init_db(db_path: Path | None = None) -> None:
    path = db_path or settings.database_path
    now = utc_now_iso()
    async with aiosqlite.connect(path) as db:
        await db.executescript(SCHEMA_SQL)

        # Seed default provider model configurations (no API keys stored here)
        defaults = [
            ("anthropic", settings.anthropic_default_model),
            ("gemini", settings.gemini_default_model),
            ("openai", settings.openai_default_model),
        ]
        for provider, model in defaults:
            await db.execute(
                """
                INSERT OR IGNORE INTO provider_configs (provider, selected_model, enabled, updated_at)
                VALUES (?, ?, 1, ?)
                """,
                (provider, model, now),
            )

        # Seed default runtime settings
        default_settings = {
            "mock_mode": settings.use_mock_providers,
            "daily_cost_limit_usd": settings.daily_cost_limit_usd,
            "max_turns_per_task": settings.max_turns_per_task,
            "default_permission_level": settings.default_permission_level,
        }
        for key, val in default_settings.items():
            await db.execute(
                """
                INSERT OR IGNORE INTO system_settings (key, value_json, updated_at)
                VALUES (?, ?, ?)
                """,
                (key, json.dumps(val), now),
            )

        # Seed default workspace project (fallback to current working directory on Linux/cloud containers)
        ws_root = settings.default_workspace
        if not ws_root.exists():
            ws_root = Path.cwd()
        ws_root = ws_root.resolve()
        if ws_root.exists():
            await db.execute(
                """
                INSERT OR IGNORE INTO projects (id, name, root_path, permission_level, excluded_patterns, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    "proj_default",
                    ws_root.name or "Workspace",
                    str(ws_root),
                    settings.default_permission_level,
                    json.dumps(list(DEFAULT_EXCLUDED_DIRS)),
                    now,
                ),
            )

        await db.commit()


async def get_db(db_path: Path | None = None) -> aiosqlite.Connection:
    path = db_path or settings.database_path
    conn = await aiosqlite.connect(path)
    conn.row_factory = aiosqlite.Row
    await conn.execute("PRAGMA foreign_keys = ON;")
    return conn
