import json
from pathlib import Path
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.api.ws import ws_manager
from app.db.database import get_db
from app.safety.permissions import PermissionDeniedError
from app.safety.worktree_manager import worktree_manager

router = APIRouter(prefix="/api/approvals", tags=["approvals"])


class ApprovePatchRequest(BaseModel):
    force_despite_drift: bool = False


class RunCommandRequest(BaseModel):
    command: list[str]
    project_id: str = "proj_default"


async def _resolve_project_root_for_approval(approval_id: str) -> Path:
    conn = await get_db()
    try:
        cur = await conn.execute(
            """
            SELECT p.root_path
            FROM approvals a
            JOIN tasks t ON a.task_id = t.id
            LEFT JOIN projects p ON t.project_id = p.id
            WHERE a.id = ?
            """,
            (approval_id,),
        )
        row = await cur.fetchone()
    finally:
        await conn.close()
    if not row or not row["root_path"]:
        raise HTTPException(status_code=404, detail="Associated project root not found.")
    return Path(row["root_path"])


@router.get("")
async def list_approvals():
    conn = await get_db()
    try:
        cur = await conn.execute("SELECT * FROM approvals ORDER BY created_at DESC LIMIT 50")
        items = []
        for r in await cur.fetchall():
            d = dict(r)
            d["files_changed"] = [f["path"] for f in json.loads(d.pop("files_changed_json", "[]"))]
            items.append(d)
    finally:
        await conn.close()
    return {"approvals": items}


@router.post("/{approval_id}/approve")
async def approve_patch(approval_id: str, body: ApprovePatchRequest):
    root = await _resolve_project_root_for_approval(approval_id)
    try:
        result = await worktree_manager.approve_and_integrate(
            approval_id=approval_id,
            project_root=root,
            force_despite_drift=body.force_despite_drift,
        )
        await ws_manager.broadcast("approval_updated", result)
        return result
    except PermissionDeniedError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/{approval_id}/reject")
async def reject_patch(approval_id: str):
    res = await worktree_manager.reject_approval(approval_id)
    await ws_manager.broadcast("approval_updated", res)
    return res


@router.post("/{approval_id}/rollback")
async def rollback_patch(approval_id: str):
    root = await _resolve_project_root_for_approval(approval_id)
    try:
        res = await worktree_manager.rollback_checkpoint(approval_id, root)
        await ws_manager.broadcast("approval_updated", res)
        return res
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/run-test-command")
async def execute_approved_test_command(body: RunCommandRequest):
    conn = await get_db()
    try:
        cur = await conn.execute("SELECT root_path, permission_level FROM projects WHERE id = ?", (body.project_id,))
        proj = await cur.fetchone()
    finally:
        await conn.close()

    if not proj:
        raise HTTPException(status_code=404, detail="Project not found.")
    if int(proj["permission_level"]) < 4:
        raise HTTPException(
            status_code=403,
            detail="Project Permission Level must be set to Level 4 (Approved Execution) to run test commands.",
        )

    try:
        return worktree_manager.run_approved_test_command(Path(proj["root_path"]), body.command)
    except PermissionDeniedError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
