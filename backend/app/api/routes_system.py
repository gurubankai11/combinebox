import json
from fastapi import APIRouter
from pydantic import BaseModel, Field

from app.agents.profiles import AGENT_PROFILES
from app.agents.registry import execution_registry
from app.api.ws import ws_manager
from app.config import HARD_PROTECTED_PATHS, settings
from app.cost.tracker import get_usage_summary
from app.db.database import get_db, utc_now_iso
from app.providers.manager import provider_manager

router = APIRouter(prefix="/api/system", tags=["system"])


class SystemSettingsUpdate(BaseModel):
    mock_mode: bool | None = None
    daily_cost_limit_usd: float | None = Field(default=None, ge=0.0)
    max_turns_per_task: int | None = Field(default=None, ge=1, le=20)
    default_permission_level: int | None = Field(default=None, ge=1, le=4)


@router.get("/overview")
async def get_system_overview():
    providers = await provider_manager.list_provider_states()
    usage = await get_usage_summary()
    mock_mode = await provider_manager.is_mock_mode_enabled()

    conn = await get_db()
    try:
        cur_tasks = await conn.execute(
            """
            SELECT status, COUNT(*) AS cnt
            FROM tasks
            GROUP BY status
            """
        )
        counts = {r["status"]: r["cnt"] for r in await cur_tasks.fetchall()}

        cur_proj = await conn.execute("SELECT * FROM projects ORDER BY created_at ASC LIMIT 1")
        proj = await cur_proj.fetchone()

        snap_info = None
        if proj and proj["active_snapshot_id"]:
            cur_snap = await conn.execute(
                "SELECT id, git_commit_sha, is_dirty, merkle_root_sha256, file_count, created_at FROM snapshots WHERE id = ?",
                (proj["active_snapshot_id"],),
            )
            sr = await cur_snap.fetchone()
            if sr:
                snap_info = dict(sr)

        cur_appr = await conn.execute(
            "SELECT COUNT(*) AS cnt FROM approvals WHERE status = 'pending'"
        )
        appr_row = await cur_appr.fetchone()
        pending_approvals = int(appr_row["cnt"]) if appr_row else 0

        cur_cfg = await conn.execute("SELECT key, value_json FROM system_settings")
        sys_cfg = {r["key"]: json.loads(r["value_json"]) for r in await cur_cfg.fetchall()}
    finally:
        await conn.close()

    return {
        "app_name": settings.app_name,
        "version": settings.app_version,
        "engine_distinction": {
            "coordinator": "Local Python Workspace Execution Engine",
            "claims_native_antigravity_ide_control": False,
            "protected_paths": list(HARD_PROTECTED_PATHS),
        },
        "mock_mode": mock_mode,
        "active_running_tasks": execution_registry.active_count(),
        "active_task_ids": execution_registry.active_task_ids(),
        "pending_approvals": pending_approvals,
        "task_counts": {
            "running": counts.get("running", 0),
            "completed": counts.get("completed", 0),
            "awaiting_approval": counts.get("awaiting_approval", 0),
            "failed": counts.get("failed", 0) + counts.get("cancelled", 0) + counts.get("killed", 0),
        },
        "active_project": dict(proj) if proj else None,
        "active_snapshot": snap_info,
        "providers": providers,
        "agents": [
            {
                "id": p.id,
                "display_name": p.display_name,
                "role_title": p.role_title,
                "provider": p.provider,
                "accent_color": p.accent_color,
                "responsibilities": list(p.responsibilities),
            }
            for p in AGENT_PROFILES.values()
        ],
        "usage": usage,
        "settings": sys_cfg,
    }


@router.post("/kill-switch")
async def trigger_kill_switch():
    """Global Kill Switch (Refinement #7) — immediately cancels all running agent streams."""
    return await execution_registry.trigger_global_kill_switch()


@router.patch("/settings")
async def update_system_settings(body: SystemSettingsUpdate):
    updates = body.model_dump(exclude_none=True)
    conn = await get_db()
    try:
        now = utc_now_iso()
        for key, val in updates.items():
            await conn.execute(
                """
                INSERT INTO system_settings (key, value_json, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json, updated_at = excluded.updated_at
                """,
                (key, json.dumps(val), now),
            )
        await conn.commit()
    finally:
        await conn.close()

    await ws_manager.broadcast("settings_updated", updates)
    return {"status": "updated", "settings": updates}
