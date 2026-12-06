import json
import subprocess
from pathlib import Path
import pytest

from app.context.snapshot import capture_project_snapshot
from app.db.database import get_db, init_db, utc_now_iso
from app.safety.permissions import (
    PermissionDeniedError,
    ProtectedPathError,
    validate_allowlisted_command,
    validate_safe_relative_path,
)
from app.safety.worktree_manager import (
    GitWorktreeManager,
    ProposedFileChange,
    detect_cross_agent_file_conflicts,
)


def test_protected_paths_and_command_allowlist():
    # Hard lock on frames/ and .env and path traversal
    with pytest.raises(ProtectedPathError):
        validate_safe_relative_path("frames/frame_0001.webp")
    with pytest.raises(ProtectedPathError):
        validate_safe_relative_path("../outside.py")
    with pytest.raises(ProtectedPathError):
        validate_safe_relative_path(".env.production")

    assert validate_safe_relative_path("src/utils/helper.ts") == "src/utils/helper.ts"

    # Command allowlist blocks arbitrary shell/destructive commands
    assert validate_allowlisted_command(["pytest", "-q"]) == ["pytest", "-q"]
    with pytest.raises(PermissionDeniedError):
        validate_allowlisted_command(["rm", "-rf", "/"])
    with pytest.raises(PermissionDeniedError):
        validate_allowlisted_command(["pytest", "; whoami"])


async def test_isolated_git_worktrees_conflict_detection_approval_and_rollback(tmp_path: Path):
    db_file = tmp_path / "git_safety.db"
    await init_db(db_file)

    # Create real Git repository as target project
    repo = tmp_path / "target_repo"
    repo.mkdir()
    (repo / "app.py").write_text("VALUE = 1\n", encoding="utf-8")
    (repo / "frames").mkdir()
    (repo / "frames" / "frame_0001.webp").write_bytes(b"WEBP_ORIGINAL_BYTES")

    subprocess.run(["git", "init"], cwd=str(repo), capture_output=True, check=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=str(repo), check=True)
    subprocess.run(["git", "config", "user.name", "Test User"], cwd=str(repo), check=True)
    subprocess.run(["git", "add", "app.py"], cwd=str(repo), check=True)
    subprocess.run(["git", "commit", "-m", "initial"], cwd=str(repo), capture_output=True, check=True)

    conn = await get_db(db_file)
    await conn.execute(
        "INSERT INTO projects (id, name, root_path, permission_level, excluded_patterns, created_at) VALUES ('p1', 'Repo', ?, 4, '[]', ?)",
        (str(repo), utc_now_iso()),
    )
    await conn.execute(
        """
        INSERT INTO tasks (id, project_id, title, description, status, created_at, updated_at)
        VALUES ('t1', 'p1', 'Propose Feature', 'Edit app.py', 'running', ?, ?)
        """,
        (utc_now_iso(), utc_now_iso()),
    )
    await conn.commit()
    await conn.close()

    snap = await capture_project_snapshot("p1", repo, db_path=db_file)
    wt_mgr = GitWorktreeManager(staging_root=tmp_path / "wt_staging")

    claude_props = [ProposedFileChange("app.py", "VALUE = 2\n# Claude Proposal\n")]
    openai_props = [ProposedFileChange("app.py", "VALUE = 3\n# OpenAI Proposal\n")]

    # Conflict detection flags divergent proposals on same file
    conflicts = detect_cross_agent_file_conflicts({"claude": claude_props, "openai": openai_props})
    assert len(conflicts) == 1
    assert conflicts[0]["file"] == "app.py"

    # Both stage concurrently into separate isolated worktrees; main repo app.py stays UNCHANGED!
    staged_claude = await wt_mgr.stage_agent_proposals("t1", "claude", snap.id, repo, claude_props, db_path=db_file)
    staged_openai = await wt_mgr.stage_agent_proposals("t1", "openai", snap.id, repo, openai_props, db_path=db_file)

    assert staged_claude is not None and staged_openai is not None
    assert staged_claude["worktree_path"] != staged_openai["worktree_path"]
    assert (repo / "app.py").read_text(encoding="utf-8") == "VALUE = 1\n"

    # Human approves Claude's patch -> checkpoint created & integrated into main repo
    appr_id = str(staged_claude["approval_id"])
    approved = await wt_mgr.approve_and_integrate(appr_id, repo, db_path=db_file)
    assert approved["status"] == "approved"
    assert (repo / "app.py").read_text(encoding="utf-8") == "VALUE = 2\n# Claude Proposal\n"

    # 1-Click Rollback restores original VALUE = 1
    rolled = await wt_mgr.rollback_checkpoint(appr_id, repo, db_path=db_file)
    assert rolled["status"] == "rolled_back"
    assert (repo / "app.py").read_text(encoding="utf-8") == "VALUE = 1\n"

    # Protected frames/ remained 100% untouched
    assert (repo / "frames" / "frame_0001.webp").read_bytes() == b"WEBP_ORIGINAL_BYTES"
