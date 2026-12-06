import hashlib
import json
import subprocess
import uuid
from dataclasses import dataclass
from pathlib import Path

from app.context.indexer import IndexedFile, index_project_files
from app.db.database import get_db, utc_now_iso


@dataclass
class ProjectSnapshot:
    id: str
    project_id: str
    git_commit_sha: str | None
    is_dirty: bool
    merkle_root_sha256: str
    file_count: int
    file_hashes: dict[str, str]
    created_at: str


def _inspect_git_state(root: Path) -> tuple[str | None, bool]:
    try:
        head_proc = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=str(root),
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if head_proc.returncode != 0:
            return None, False
        commit_sha = head_proc.stdout.strip() or None

        status_proc = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=str(root),
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        is_dirty = bool(status_proc.stdout.strip())
        return commit_sha, is_dirty
    except Exception:
        return None, False


def compute_merkle_root(files: list[IndexedFile]) -> str:
    hasher = hashlib.sha256()
    for f in sorted(files, key=lambda item: item.rel_path):
        hasher.update(f"{f.rel_path}:{f.sha256}\n".encode("utf-8"))
    return hasher.hexdigest()


async def capture_project_snapshot(
    project_id: str,
    root_path: Path,
    extra_exclusions: list[str] | None = None,
    db_path: Path | None = None,
) -> ProjectSnapshot:
    files = index_project_files(root_path, extra_exclusions=extra_exclusions)
    merkle = compute_merkle_root(files)
    git_sha, is_dirty = _inspect_git_state(root_path)
    file_hashes = {f.rel_path: f.sha256 for f in files}
    snap_id = f"snap_{merkle[:8]}_{uuid.uuid4().hex[:6]}"
    now = utc_now_iso()

    conn = await get_db(db_path)
    try:
        await conn.execute(
            """
            INSERT INTO snapshots (
                id, project_id, git_commit_sha, is_dirty,
                merkle_root_sha256, file_count, file_hashes_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                snap_id,
                project_id,
                git_sha,
                1 if is_dirty else 0,
                merkle,
                len(files),
                json.dumps(file_hashes),
                now,
            ),
        )
        await conn.execute(
            "UPDATE projects SET active_snapshot_id = ? WHERE id = ?",
            (snap_id, project_id),
        )
        await conn.commit()
    finally:
        await conn.close()

    return ProjectSnapshot(
        id=snap_id,
        project_id=project_id,
        git_commit_sha=git_sha,
        is_dirty=is_dirty,
        merkle_root_sha256=merkle,
        file_count=len(files),
        file_hashes=file_hashes,
        created_at=now,
    )


async def check_snapshot_drift(
    snapshot_id: str,
    root_path: Path,
    target_rel_paths: list[str] | None = None,
    db_path: Path | None = None,
) -> list[str]:
    """
    Verifies whether files in root_path have changed since snapshot_id was captured.
    Returns list of drifted relative file paths (empty list = clean match).
    """
    conn = await get_db(db_path)
    try:
        cur = await conn.execute(
            "SELECT file_hashes_json FROM snapshots WHERE id = ?",
            (snapshot_id,),
        )
        row = await cur.fetchone()
    finally:
        await conn.close()

    if not row:
        return ["<unknown_snapshot>"]

    recorded: dict[str, str] = json.loads(row["file_hashes_json"])
    paths_to_check = target_rel_paths if target_rel_paths is not None else list(recorded.keys())
    drifted: list[str] = []

    for rel in paths_to_check:
        norm = rel.strip("/").replace("\\", "/")
        disk_file = (root_path / norm).resolve()
        old_hash = recorded.get(norm)
        if not disk_file.is_file():
            if old_hash is not None:
                drifted.append(norm)
            continue
        current_hash = hashlib.sha256(disk_file.read_bytes()).hexdigest()
        if old_hash is not None and current_hash != old_hash:
            drifted.append(norm)

    return drifted
