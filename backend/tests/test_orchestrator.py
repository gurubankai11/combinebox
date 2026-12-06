import asyncio
import json
from pathlib import Path

from app.agents.orchestrator import (
    MultiAgentOrchestrator,
    classify_task,
    recommend_agents_for_classification,
)
from app.agents.registry import ExecutionRegistry
from app.db.database import get_db, init_db, utc_now_iso
from app.providers.manager import ProviderManager
from app.providers.mock_provider import MockProvider
from app.safety.key_vault import KeyVault
from app.safety.worktree_manager import GitWorktreeManager


def test_task_classifier_and_cost_aware_routing():
    assert classify_task("Fix responsive CSS navbar", "Tailwind layout broken on mobile") == "frontend_ui"
    assert classify_task("Add pytest unit tests", "Fix race condition bug") == "qa_bugfix"
    assert classify_task("Refactor database schema", "Review security architecture") == "architecture"

    # Single-domain Independent mode selects ONLY the single relevant specialist
    ready = ["claude", "gemini", "openai"]
    assert recommend_agents_for_classification("frontend_ui", "independent", ready) == ["gemini"]
    assert recommend_agents_for_classification("qa_bugfix", "independent", ready) == ["openai"]
    assert recommend_agents_for_classification("architecture", "independent", ready) == ["claude"]

    # Works when only 1 provider is configured
    assert recommend_agents_for_classification("frontend_ui", "independent", ["openai"]) == ["openai"]


async def test_parallel_and_peer_review_modes_with_subset_selection(tmp_path: Path):
    db_file = tmp_path / "orch.db"
    await init_db(db_file)

    proj_dir = tmp_path / "sample_proj"
    proj_dir.mkdir()
    (proj_dir / "README.md").write_text("# Sample App\n", encoding="utf-8")

    conn = await get_db(db_file)
    await conn.execute(
        "INSERT INTO projects (id, name, root_path, permission_level, excluded_patterns, created_at) VALUES (?, ?, ?, 2, '[]', ?)",
        ("proj_sample", "Sample", str(proj_dir), utc_now_iso()),
    )
    # Create Mode B Peer Review task with ONLY [claude, openai] subset selected
    await conn.execute(
        """
        INSERT INTO tasks (
            id, project_id, title, description, classification,
            selection_mode, mode, permission_level, status,
            selected_agents_json, max_turns, mock_mode, created_at, updated_at
        ) VALUES (?, 'proj_sample', 'Review Auth Flow', 'Check auth security and edge cases', 'architecture',
                  'manual', 'peer_review', 2, 'pending', ?, 6, 1, ?, ?)
        """,
        ("task_peer_1", json.dumps(["claude", "openai"]), utc_now_iso(), utc_now_iso()),
    )
    await conn.commit()
    await conn.close()

    vault = KeyVault(use_memory_backend=True)
    mgr = ProviderManager(vault=vault)
    reg = ExecutionRegistry()
    wt = GitWorktreeManager(staging_root=tmp_path / "worktrees")
    orch = MultiAgentOrchestrator(prov_mgr=mgr, exec_reg=reg, wt_mgr=wt)

    res = await orch.execute_task("task_peer_1", db_path=db_file)
    assert res["status"] == "completed"
    assert res["snapshot_id"] is not None
    assert "Claude" in str(res["consolidated_output"])
    assert "OpenAI" in str(res["consolidated_output"])
    # Gemini was NOT selected and must NOT appear
    assert "Gemini" not in str(res["consolidated_output"])


async def test_global_kill_switch_stops_active_streams_immediately(tmp_path: Path):
    db_file = tmp_path / "kill.db"
    await init_db(db_file)

    conn = await get_db(db_file)
    await conn.execute(
        """
        INSERT INTO tasks (
            id, project_id, title, description, classification,
            selection_mode, mode, permission_level, status,
            selected_agents_json, max_turns, mock_mode, created_at, updated_at
        ) VALUES ('task_slow', NULL, 'Long Task', 'Analyze everything', 'fullstack',
                  'manual', 'independent', 1, 'pending', '["claude", "gemini"]', 6, 1, ?, ?)
        """,
        (utc_now_iso(), utc_now_iso()),
    )
    await conn.commit()
    await conn.close()

    vault = KeyVault(use_memory_backend=True)
    mgr = ProviderManager(vault=vault)
    # Slow down mock chunks so we can hit the Global Kill Switch mid-stream
    mgr._mock_adapters["anthropic"] = MockProvider("anthropic", chunk_delay=0.08)
    mgr._mock_adapters["gemini"] = MockProvider("gemini", chunk_delay=0.08)

    reg = ExecutionRegistry()
    orch = MultiAgentOrchestrator(prov_mgr=mgr, exec_reg=reg)

    bg_task = asyncio.create_task(orch.execute_task("task_slow", db_path=db_file))
    await asyncio.sleep(0.12)
    assert reg.active_count() == 1

    kill_res = await reg.trigger_global_kill_switch(db_path=db_file)
    assert "task_slow" in kill_res["killed_task_ids"]

    try:
        await bg_task
    except BaseException:  # CancelledError is a BaseException in Python 3.8+
        pass

    conn = await get_db(db_file)
    cur = await conn.execute("SELECT status FROM tasks WHERE id = 'task_slow'")
    row = await cur.fetchone()
    await conn.close()
    assert row["status"] == "killed"
