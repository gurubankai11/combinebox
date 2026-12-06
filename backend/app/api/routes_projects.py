import json
import uuid
from dataclasses import asdict
from pathlib import Path
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.config import DEFAULT_EXCLUDED_DIRS, HARD_PROTECTED_PATHS
from app.context.indexer import index_project_files
from app.context.snapshot import capture_project_snapshot
from app.db.database import get_db, utc_now_iso

router = APIRouter(prefix="/api/projects", tags=["projects"])


class SelectProjectRequest(BaseModel):
    root_path: str
    name: str | None = None
    permission_level: int = Field(default=2, ge=1, le=4)
    excluded_patterns: list[str] | None = None


@router.get("")
async def list_projects():
    conn = await get_db()
    try:
        cur = await conn.execute("SELECT * FROM projects ORDER BY created_at DESC")
        rows = [dict(r) for r in await cur.fetchall()]
    finally:
        await conn.close()
    return {"projects": rows, "hard_protected_paths": list(HARD_PROTECTED_PATHS)}


@router.post("/select")
async def select_or_register_project(body: SelectProjectRequest):
    root = Path(body.root_path).resolve()
    if not root.exists() or not root.is_dir():
        raise HTTPException(status_code=400, detail=f"Directory does not exist: {body.root_path}")

    exclusions = list(set(DEFAULT_EXCLUDED_DIRS).union(body.excluded_patterns or []))
    proj_name = body.name or root.name or "Workspace"
    now = utc_now_iso()

    conn = await get_db()
    try:
        cur = await conn.execute("SELECT id FROM projects WHERE root_path = ?", (str(root),))
        existing = await cur.fetchone()
        if existing:
            proj_id = str(existing["id"])
            await conn.execute(
                "UPDATE projects SET name = ?, permission_level = ?, excluded_patterns = ? WHERE id = ?",
                (proj_name, body.permission_level, json.dumps(exclusions), proj_id),
            )
        else:
            proj_id = f"proj_{uuid.uuid4().hex[:8]}"
            await conn.execute(
                """
                INSERT INTO projects (id, name, root_path, permission_level, excluded_patterns, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (proj_id, proj_name, str(root), body.permission_level, json.dumps(exclusions), now),
            )
        await conn.commit()
    finally:
        await conn.close()

    snap = await capture_project_snapshot(proj_id, root, extra_exclusions=exclusions)
    return {"project_id": proj_id, "root_path": str(root), "snapshot": asdict(snap)}


@router.post("/{project_id}/snapshot")
async def refresh_project_snapshot(project_id: str):
    conn = await get_db()
    try:
        cur = await conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,))
        proj = await cur.fetchone()
    finally:
        await conn.close()

    if not proj:
        raise HTTPException(status_code=404, detail="Project not found.")

    root = Path(proj["root_path"])
    exclusions = json.loads(proj["excluded_patterns"])
    snap = await capture_project_snapshot(project_id, root, extra_exclusions=exclusions)
    files = index_project_files(root, extra_exclusions=exclusions)
    return {
        "snapshot": {
            "id": snap.id,
            "git_commit_sha": snap.git_commit_sha,
            "is_dirty": snap.is_dirty,
            "merkle_root_sha256": snap.merkle_root_sha256,
            "file_count": snap.file_count,
            "created_at": snap.created_at,
        },
        "indexed_files": [asdict(f) for f in files[:200]],
    }
