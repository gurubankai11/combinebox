import asyncio
from pathlib import Path
import pytest

from app.cost.tracker import BudgetExceededError, check_daily_budget, record_usage
from app.db.database import get_db, init_db
from app.providers.anthropic_provider import AnthropicProvider
from app.providers.base import ChatMessage, ProviderNormalizedError
from app.providers.manager import ProviderManager
from app.providers.mock_provider import MockProvider
from app.safety.key_vault import KeyVault, detect_provider_from_key, extract_keys_from_text


def test_auto_detect_and_extract_all_three_provider_keys():
    assert detect_provider_from_key("sk-ant-api03-abcdef1234567890") == "anthropic"
    assert detect_provider_from_key("AIzaSyFakeTestKeyForUnitTestOnly123456") == "gemini"
    assert detect_provider_from_key("sk-proj-OpenAITestKey1234567890abcdef") == "openai"

    pasted_blob = """
    sk-ant-api03-abcdef1234567890
    GEMINI_API_KEY=AIzaSyFakeTestKeyForUnitTestOnly123456
    sk-proj-OpenAITestKey1234567890abcdef
    """
    extracted = extract_keys_from_text(pasted_blob)
    assert extracted["anthropic"].startswith("sk-ant-")
    assert extracted["gemini"].startswith("AIza")
    assert extracted["openai"].startswith("sk-proj-")


async def test_key_vault_never_exposes_raw_secret():
    vault = KeyVault(use_memory_backend=True)
    vault.set_key("anthropic", "sk-ant-super-secret-value-123456")

    public = vault.get_public_status("anthropic")
    assert public["configured"] is True
    assert "sk-ant" not in str(public)
    assert "super-secret" not in str(public)


async def test_independent_provider_startup_with_zero_or_one_key(tmp_path: Path):
    db_file = tmp_path / "indep.db"
    await init_db(db_file)

    vault = KeyVault(use_memory_backend=True)
    mgr = ProviderManager(vault=vault)

    # 0 keys configured, mock off -> app lists states cleanly without error
    states_zero = await mgr.list_provider_states(db_file)
    assert len(states_zero) == 3
    assert all(s["ready"] is False for s in states_zero)

    # 1 key configured (only Gemini) -> Gemini ready, others independently unconfigured
    vault.set_key("gemini", "AIzaSyFakeTestKeyForUnitTestOnly123456")
    states_one = await mgr.list_provider_states(db_file)
    by_name = {s["provider"]: s for s in states_one}
    assert by_name["gemini"]["ready"] is True
    assert by_name["anthropic"]["ready"] is False
    assert by_name["openai"]["ready"] is False

    # Enabling Mock Mode makes all enabled providers ready at $0 cost
    await mgr.set_mock_mode(True, db_file)
    states_mock = await mgr.list_provider_states(db_file)
    assert all(s["ready"] is True for s in states_mock)


async def test_mock_provider_streams_and_respects_kill_switch_abort():
    mock = MockProvider(target_provider="anthropic", chunk_delay=0.005)
    abort = asyncio.Event()

    collected: list[str] = []
    with pytest.raises(ProviderNormalizedError) as exc_info:
        async for chunk in mock.stream_message(
            messages=[ChatMessage(role="user", content="Review backend architecture")],
            system_prompt="You are Senior Software Architect",
            model="claude-sonnet-4-20250514",
            abort_event=abort,
        ):
            collected.append(chunk.delta)
            if len(collected) >= 3:
                abort.set()

    assert exc_info.value.category == "cancelled"
    assert len(collected) >= 3


async def test_unconfigured_live_provider_diagnostics_returns_clean_status():
    vault = KeyVault(use_memory_backend=True)
    prov = AnthropicProvider(vault=vault)
    diag = await prov.check_connection("claude-sonnet-4-20250514")
    assert diag.configured is False
    assert diag.healthy is False
    assert diag.error_category == "auth"


async def test_daily_budget_guard_blocks_overspend_except_mock(tmp_path: Path):
    db_file = tmp_path / "budget.db"
    await init_db(db_file)

    conn = await get_db(db_file)
    await conn.execute(
        "UPDATE system_settings SET value_json = '0.01' WHERE key = 'daily_cost_limit_usd'"
    )
    await conn.commit()
    await conn.close()

    # Log real usage exceeding $0.01
    await record_usage(
        provider="anthropic",
        model="claude-opus-4-20250514",
        task_id=None,
        input_tokens=1000,
        output_tokens=1000,
        is_mock=False,
        db_path=db_file,
    )

    with pytest.raises(BudgetExceededError):
        await check_daily_budget(is_mock=False, db_path=db_file)

    # Mock mode must still pass!
    await check_daily_budget(is_mock=True, db_path=db_file)
