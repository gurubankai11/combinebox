import difflib
import json
import re
import shutil
import subprocess
import uuid
from dataclasses import dataclass
from pathlib import Path

from app.config import settings
from app.context.snapshot import check_snapshot_drift
from app.db.database import get_db, utc_now_iso
from app.safety.permissions import (
    PermissionDeniedError,
    validate_allowlisted_command,
    validate_safe_relative_path,
)

# Agents propose files using fenced blocks: ```file:path/to/file.ext\n<content>\n```
_PROPOSED_FILE_RE = re.compile(
    r"```file:([^\r\n`]+)\r?\n([\s\S]*?)```"
)


@dataclass
class ProposedFileChange:
    rel_path: str
    new_content: str


def extract_proposed_files(markdown_text: str) -> list[ProposedFileChange]:
    proposals: list[ProposedFileChange] = []
    for match in _PROPOSED_FILE_RE.finditer(markdown_text):
        raw_path = match.group(1).strip()
        body = match.group(2)
        safe_rel = validate_safe_relative_path(raw_path)
        proposals.append(ProposedFileChange(rel_path=safe_rel, new_content=body))
    return proposals


def _is_git_repo(root: Path) -> bool:
    proc = subprocess.run(
        ["git", "rev-parse", "--is-inside-work-tree"],
        cwd=str(root),
        capture_output=True,
        text=True,
        timeout=5,
        check=False,
    )
    return proc.returncode == 0 and proc.stdout.strip() == "true"


def compute_unified_diff(root: Path, proposals: list[ProposedFileChange]) -> str:
    diffs: list[str] = []
    for prop in proposals:
        orig_file = (root / prop.rel_path).resolve()
        old_lines: list[str] = []
        if orig_file.is_file():
            old_lines = orig_file.read_text(encoding="utf-8", errors="ignore").splitlines(keepends=True)
        new_lines = prop.new_content.splitlines(keepends=True)
        diff_iter = difflib.unified_diff(
            old_lines,
            new_lines,
            fromfile=f"a/{prop.rel_path}",
            tofile=f"b/{prop.rel_path}",
        )
        diffs.append("".join(diff_iter))
    return "\n".join(d for d in diffs if d)


def detect_cross_agent_file_conflicts(
    agent_proposals: dict[str, list[ProposedFileChange]]
) -> list[dict[str, object]]:
    """Detects when two concurrent agents propose divergent contents for the same file."""
    file_to_agents: dict[str, list[tuple[str, str]]] = {}
    for agent_id, changes in agent_proposals.items():
        for ch in changes:
            file_to_agents.setdefault(ch.rel_path, []).append((agent_id, ch.new_content))

    conflicts: list[dict[str, object]] = []
    for rel_path, entries in file_to_agents.items():
        if len(entries) > 1:
            unique_contents = {c for _, c in entries}
            if len(unique_contents) > 1:
                conflicts.append(
                    {
                        "type": "divergent_file_proposal",
                        "file": rel_path,
                        "agents": [a for a, _ in entries],
                        "summary": f"Agents {', '.join(a for a, _ in entries)} proposed different implementations for '{rel_path}'.",
                    }
                )
    return conflicts


class GitWorktreeManager:
    """
    Stages code-generation proposals in isolated per-agent Git worktrees (or isolated staging
    directories when the target workspace is not yet a Git repository).
    Never writes to the main workspace without explicit human approval + checkpoint creation.
    """

    def __init__(self, staging_root: Path | None = None) -> None:
        self._staging_root = staging_root or settings.worktree_staging_root

    async def stage_agent_proposals(
        self,
        task_id: str,
        agent_id: str,
        snapshot_id: str | None,
        project_root: Path,
        proposals: list[ProposedFileChange],
        db_path: Path | None = None,
    ) -> dict[str, object] | None:
        if not proposals:
            return None

        run_id = f"wt_{uuid.uuid4().hex[:10]}"
        branch_name = f"orch/{task_id}/{agent_id}"
        wt_dir = (self._staging_root / task_id / agent_id).resolve()
        if wt_dir.exists():
            shutil.rmtree(wt_dir, ignore_errors=True)
        wt_dir.parent.mkdir(parents=True, exist_ok=True)

        base_sha: str | None = None
        if _is_git_repo(project_root):
            head_proc = subprocess.run(
                ["git", "rev-parse", "HEAD"],
                cwd=str(project_root),
                capture_output=True,
                text=True,
                check=False,
            )
            if head_proc.returncode == 0 and head_proc.stdout.strip():
                base_sha = head_proc.stdout.strip()
                subprocess.run(
                    ["git", "worktree", "add", "--detach", str(wt_dir), base_sha],
                    cwd=str(project_root),
                    capture_output=True,
                    text=True,
                    check=False,
                )

        # Ensure isolated directory exists even for non-Git workspaces or unborn HEAD
        wt_dir.mkdir(parents=True, exist_ok=True)

        # Write proposed files ONLY inside the isolated worktree/staging directory
        files_payload: list[dict[str, str]] = []
        for prop in proposals:
            safe_rel = validate_safe_relative_path(prop.rel_path)
            dest = (wt_dir / safe_rel).resolve()
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(prop.new_content, encoding="utf-8")
            files_payload.append({"path": safe_rel, "content": prop.new_content})

        diff_text = compute_unified_diff(project_root, proposals)
        now = utc_now_iso()
        approval_id = f"appr_{uuid.uuid4().hex[:10]}"

        conn = await get_db(db_path)
        try:
            await conn.execute(
                """
                INSERT INTO worktree_runs (
                    id, task_id, agent_id, snapshot_id, branch_name, worktree_path,
                    base_commit_sha, diff_text, files_changed_json, has_conflicts, status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 'staged', ?)
                """,
                (
                    run_id,
                    task_id,
                    agent_id,
                    snapshot_id,
                    branch_name,
                    str(wt_dir),
                    base_sha,
                    diff_text,
                    json.dumps(files_payload),
                    now,
                ),
            )
            await conn.execute(
                """
                INSERT INTO approvals (
                    id, task_id, snapshot_id, agent_id, action_type, worktree_run_id,
                    files_changed_json, diff_preview, status, created_at
                ) VALUES (?, ?, ?, ?, 'apply_patch', ?, ?, ?, 'pending', ?)
                """,
                (
                    approval_id,
                    task_id,
                    snapshot_id,
                    agent_id,
                    run_id,
                    json.dumps(files_payload),
                    diff_text,
                    now,
                ),
            )
            await conn.commit()
        finally:
            await conn.close()

        return {
            "approval_id": approval_id,
            "worktree_run_id": run_id,
            "agent_id": agent_id,
            "worktree_path": str(wt_dir),
            "files": [f["path"] for f in files_payload],
            "diff_preview": diff_text,
        }

    async def approve_and_integrate(
        self,
        approval_id: str,
        project_root: Path,
        force_despite_drift: bool = False,
        db_path: Path | None = None,
    ) -> dict[str, object]:
        conn = await get_db(db_path)
        try:
            cur = await conn.execute("SELECT * FROM approvals WHERE id = ?", (approval_id,))
            row = await cur.fetchone()
            if not row:
                raise ValueError(f"Approval '{approval_id}' not found.")
            if row["status"] != "pending":
                raise ValueError(f"Approval '{approval_id}' is already '{row['status']}'.")

            files_payload: list[dict[str, str]] = json.loads(row["files_changed_json"])
            target_paths = [validate_safe_relative_path(item["path"]) for item in files_payload]

            # Verify snapshot drift before touching main workspace (Refinement #5)
            snapshot_id = row["snapshot_id"]
            if snapshot_id and not force_despite_drift:
                drifted = await check_snapshot_drift(
                    snapshot_id=snapshot_id,
                    root_path=project_root,
                    target_rel_paths=target_paths,
                    db_path=db_path,
                )
                if drifted:
                    warn = f"Snapshot drift detected on: {', '.join(drifted)}"
                    await conn.execute(
                        "UPDATE approvals SET drift_warning = ? WHERE id = ?",
                        (warn, approval_id),
                    )
                    await conn.commit()
                    raise PermissionDeniedError(
                        f"{warn}. Refresh context or confirm force integration."
                    )

            # Create reversible pre-integration checkpoint backup (plus Git tag if Git repo)
            ckpt_dir = (self._staging_root.parent / "checkpoints" / approval_id).resolve()
            ckpt_dir.mkdir(parents=True, exist_ok=True)
            manifest: list[dict[str, object]] = []

            for rel in target_paths:
                dest = (project_root / rel).resolve()
                existed = dest.is_file()
                backup_file = ckpt_dir / rel
                if existed:
                    backup_file.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(dest, backup_file)
                manifest.append({"path": rel, "existed": existed})

            (ckpt_dir / "_manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

            if _is_git_repo(project_root):
                subprocess.run(
                    ["git", "tag", "-f", f"orch-checkpoint-{approval_id}"],
                    cwd=str(project_root),
                    capture_output=True,
                    check=False,
                )

            # Apply approved files to main project
            for item in files_payload:
                rel = validate_safe_relative_path(item["path"])
                dest = (project_root / rel).resolve()
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_text(item["content"], encoding="utf-8")

            now = utc_now_iso()
            await conn.execute(
                """
                UPDATE approvals
                SET status = 'approved', checkpoint_ref = ?, resolved_at = ?
                WHERE id = ?
                """,
                (str(ckpt_dir), now, approval_id),
            )
            await conn.commit()
            return {
                "approval_id": approval_id,
                "status": "approved",
                "integrated_files": target_paths,
                "checkpoint_ref": str(ckpt_dir),
            }
        finally:
            await conn.close()

    async def reject_approval(self, approval_id: str, db_path: Path | None = None) -> dict[str, str]:
        conn = await get_db(db_path)
        try:
            await conn.execute(
                "UPDATE approvals SET status = 'rejected', resolved_at = ? WHERE id = ?",
                (utc_now_iso(), approval_id),
            )
            await conn.commit()
            return {"approval_id": approval_id, "status": "rejected"}
        finally:
            await conn.close()

    async def rollback_checkpoint(
        self, approval_id: str, project_root: Path, db_path: Path | None = None
    ) -> dict[str, object]:
        conn = await get_db(db_path)
        try:
            cur = await conn.execute("SELECT * FROM approvals WHERE id = ?", (approval_id,))
            row = await cur.fetchone()
            if not row or not row["checkpoint_ref"]:
                raise ValueError(f"No checkpoint found for approval '{approval_id}'.")

            ckpt_dir = Path(row["checkpoint_ref"])
            manifest_file = ckpt_dir / "_manifest.json"
            if not manifest_file.is_file():
                raise ValueError("Checkpoint manifest missing on disk.")

            manifest: list[dict[str, object]] = json.loads(
                manifest_file.read_text(encoding="utf-8")
            )
            restored: list[str] = []
            for item in manifest:
                rel = validate_safe_relative_path(str(item["path"]))
                dest = (project_root / rel).resolve()
                if item["existed"]:
                    shutil.copy2(ckpt_dir / rel, dest)
                elif dest.is_file():
                    dest.unlink()
                restored.append(rel)

            await conn.execute(
                "UPDATE approvals SET status = 'rolled_back', resolved_at = ? WHERE id = ?",
                (utc_now_iso(), approval_id),
            )
            await conn.commit()
            return {
                "approval_id": approval_id,
                "status": "rolled_back",
                "restored_files": restored,
            }
        finally:
            await conn.close()

    def run_approved_test_command(self, project_root: Path, cmd_tokens: list[str]) -> dict[str, object]:
        safe_cmd = validate_allowlisted_command(cmd_tokens)
        proc = subprocess.run(
            safe_cmd,
            cwd=str(project_root),
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        return {
            "command": safe_cmd,
            "exit_code": proc.returncode,
            "stdout": proc.stdout[-8000:],
            "stderr": proc.stderr[-8000:],
        }


worktree_manager = GitWorktreeManager()
