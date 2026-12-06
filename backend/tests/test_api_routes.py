import subprocess
from pathlib import Path
import anthropic
import httpx
import openai
from fastapi.testclient import TestClient

from app.config import settings
from app.main import app
from app.providers.anthropic_provider import AnthropicProvider
from app.providers.gemini_provider import GoogleGeminiProvider
from app.providers.manager import provider_manager
from app.providers.openai_provider import OpenAIProvider
from app.safety import key_vault as key_vault_module
from app.safety.key_vault import KeyVault
from app.safety.worktree_manager import worktree_manager


def _init_temp_git_repo(repo_dir: Path) -> None:
    repo_dir.mkdir(parents=True, exist_ok=True)
    (repo_dir / "README.md").write_text("# Demo Workspace\nInitial line\n", encoding="utf-8")
    subprocess.run(["git", "init"], cwd=str(repo_dir), check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "test@local.dev"], cwd=str(repo_dir), check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Test User"], cwd=str(repo_dir), check=True, capture_output=True)
    subprocess.run(["git", "add", "-A"], cwd=str(repo_dir), check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "Initial commit"], cwd=str(repo_dir), check=True, capture_output=True)


def test_full_end_to_end_api_workflow_and_zero_key_exposure(tmp_path: Path, monkeypatch):
    # Isolate DB, worktrees, and KeyVault so host state is untouched
    isolated_db = tmp_path / "e2e_api.db"
    isolated_wt = tmp_path / "worktrees"
    mem_vault = KeyVault(use_memory_backend=True)

    monkeypatch.setattr(settings, "database_path", isolated_db)
    monkeypatch.setattr(worktree_manager, "_staging_root", isolated_wt)
    monkeypatch.setattr(key_vault_module, "key_vault", mem_vault)
    from app.api import routes_providers
    monkeypatch.setattr(routes_providers, "key_vault", mem_vault)
    monkeypatch.setattr(provider_manager, "_vault", mem_vault)

    sample_repo = tmp_path / "demo_repo"
    _init_temp_git_repo(sample_repo)

    with TestClient(app) as client:
        # 1. Overview & strict Antigravity IDE distinction + protected paths
        ov = client.get("/api/system/overview")
        assert ov.status_code == 200
        ov_data = ov.json()
        assert ov_data["engine_distinction"]["claims_native_antigravity_ide_control"] is False
        assert any("frames" in p.lower() for p in ov_data["engine_distinction"]["protected_paths"])
        assert len(ov_data["agents"]) == 4

        # 2. Write-only API key storage — raw secret must NEVER leak in GET responses
        fake_secret = "sk-ant-api03-TESTONLYSECRET9876543210"
        save_res = client.put("/api/providers/anthropic/key", json={"api_key": fake_secret})
        assert save_res.status_code == 200
        assert fake_secret not in save_res.text

        prov_res = client.get("/api/providers")
        assert prov_res.status_code == 200
        assert fake_secret not in prov_res.text
        ov_after_key = client.get("/api/system/overview")
        assert fake_secret not in ov_after_key.text

        del_res = client.delete("/api/providers/anthropic/key")
        assert del_res.status_code == 200
        assert del_res.json()["configured"] is False

        # 3. Enable zero-cost Mock Mode via Settings API
        patch_cfg = client.patch(
            "/api/system/settings",
            json={"mock_mode": True, "daily_cost_limit_usd": 15.0, "max_turns_per_task": 8},
        )
        assert patch_cfg.status_code == 200

        # 4. Run 4-step provider diagnostics in Mock Mode
        diag_res = client.post("/api/providers/gemini/diagnose")
        assert diag_res.status_code == 200
        diag_json = diag_res.json()
        assert diag_json["healthy"] is True
        assert len(diag_json["steps"]) == 4

        # 5. Register temp Git project & capture SHA-256 Merkle snapshot
        proj_res = client.post(
            "/api/projects/select",
            json={"root_path": str(sample_repo), "name": "Demo Repo", "permission_level": 4},
        )
        assert proj_res.status_code == 200
        proj_id = proj_res.json()["project_id"]
        assert proj_res.json()["snapshot"]["file_count"] >= 1

        # 6. Execute Mode C (Managed Development) task at Level 3 (PROPOSE) synchronously in Mock Mode
        task_res = client.post(
            "/api/tasks",
            json={
                "title": "Build Modular Status Widget",
                "description": "Design architecture, frontend component, and QA checks for status widget",
                "project_id": proj_id,
                "selection_mode": "manual",
                "selected_agents": ["claude", "gemini", "openai"],
                "mode": "managed",
                "permission_level": 3,
                "max_turns": 8,
                "run_async": False,
            },
        )
        assert task_res.status_code == 200
        t_data = task_res.json()
        assert t_data["status"] == "awaiting_approval"
        task_id = t_data["task_id"]

        # Verify main project was NOT modified prior to human approval
        proposals_dir = sample_repo / "proposals"
        assert not proposals_dir.exists()

        # 7. Fetch task detail & pending approval diff
        detail = client.get(f"/api/tasks/{task_id}")
        assert detail.status_code == 200
        approvals = detail.json()["approvals"]
        assert len(approvals) >= 1
        first_appr_id = approvals[0]["id"]
        assert approvals[0]["status"] == "pending"
        assert len(approvals[0]["files_changed"]) >= 1
        assert "---" in approvals[0]["diff_preview"] or "+++" in approvals[0]["diff_preview"]

        # 8. Human approves integration -> file appears in workspace, then rolls back cleanly
        appr_ok = client.post(f"/api/approvals/{first_appr_id}/approve", json={"force_despite_drift": False})
        assert appr_ok.status_code == 200
        assert appr_ok.json()["status"] == "approved"
        assert proposals_dir.exists()

        rb_ok = client.post(f"/api/approvals/{first_appr_id}/rollback")
        assert rb_ok.status_code == 200
        assert rb_ok.json()["status"] == "rolled_back"

        # 9. Direct 1-on-1 agent chat in Mock Mode + WebSocket connection check + Global Kill Switch
        chat_res = client.post(
            "/api/tasks/agents/claude/chat",
            json={"prompt": "Summarize key architectural boundaries.", "project_id": proj_id},
        )
        assert chat_res.status_code == 200
        assert "Fact" in chat_res.json()["content"] or len(chat_res.json()["content"]) > 20

        with client.websocket_connect("/ws") as ws:
            kill_res = client.post("/api/system/kill-switch")
            assert kill_res.status_code == 200
            msg = ws.receive_json()
            assert msg["type"] == "kill_switch_activated"


def test_provider_adapter_camelcase_aliases_and_http_error_normalization():
    vault = KeyVault(use_memory_backend=True)
    anth = AnthropicProvider(vault=vault)
    gem = GoogleGeminiProvider(vault=vault)
    oai = OpenAIProvider(vault=vault)

    # Verify required camelCase interface methods exist on all three official adapters
    for adapter in (anth, gem, oai):
        for method_name in (
            "sendMessage",
            "streamMessage",
            "checkConnection",
            "getAvailableModels",
            "handleProviderError",
        ):
            assert callable(getattr(adapter, method_name))

    # Simulate 429 RateLimitError and 401 AuthenticationError on Anthropic & OpenAI SDK exceptions
    dummy_req = httpx.Request("POST", "https://api.example.com/v1/messages")
    resp_429 = httpx.Response(429, request=dummy_req, json={"error": {"message": "Rate limit exceeded"}})
    resp_401 = httpx.Response(401, request=dummy_req, json={"error": {"message": "Invalid API key sk-ant-api03-SECRET1234567890"}})

    anth_429 = anth.handleProviderError(
        anthropic.RateLimitError("Rate limit exceeded", response=resp_429, body=None)
    )
    assert anth_429.category == "rate_limit"
    assert anth_429.retryable is True
    assert anth_429.status_code == 429

    anth_401 = anth.handleProviderError(
        anthropic.AuthenticationError("Invalid API key sk-ant-api03-SECRET1234567890", response=resp_401, body=None)
    )
    assert anth_401.category == "auth"
    assert anth_401.retryable is False
    assert "SECRET1234567890" not in str(anth_401)

    oai_429 = oai.handleProviderError(
        openai.RateLimitError("Quota exceeded", response=resp_429, body=None)
    )
    assert oai_429.category == "rate_limit"
    assert oai_429.retryable is True
