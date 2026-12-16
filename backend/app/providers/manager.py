import json
import re
from pathlib import Path

from app.db.database import get_db, utc_now_iso
from app.providers.anthropic_provider import AnthropicProvider
from app.providers.base import ProviderAdapter, ProviderDiagnosticResult
from app.providers.gemini_provider import GoogleGeminiProvider
from app.providers.mock_provider import MockProvider
from app.providers.openai_provider import OpenAIProvider
from app.safety.key_vault import KeyVault, SUPPORTED_PROVIDERS, key_vault

_SUGGESTED_MODEL_RE = re.compile(r"models/([A-Za-z0-9._\-]+)")

PREFERRED_MODELS: dict[str, list[str]] = {
    "gemini": [
        "gemini-3.5-flash-lite",
        "gemini-3.5-flash",
        "gemini-3.5-pro",
        "gemini-3-flash-preview",
        "gemini-3-flash",
        "gemini-2.5-flash-lite",
        "gemini-2.5-flash",
        "gemini-2.0-flash",
    ],
    "openai": [
        "gpt-4o-mini",
        "gpt-4o",
        "gpt-4.1-mini",
        "gpt-4.1",
        "o3-mini",
    ],
    "anthropic": [
        "claude-sonnet-4-20250514",
        "claude-3-7-sonnet-latest",
        "claude-3-5-sonnet-latest",
        "claude-3-5-haiku-latest",
    ],
}


class ProviderManager:
    """
    Independent provider registry (Refinement #11).
    Works seamlessly with 0, 1, 2, or 3 providers configured, or in Mock Mode.
    """

    def __init__(self, vault: KeyVault | None = None) -> None:
        self._vault = vault or key_vault
        self._real_adapters: dict[str, ProviderAdapter] = {
            "anthropic": AnthropicProvider(self._vault),
            "gemini": GoogleGeminiProvider(self._vault),
            "openai": OpenAIProvider(self._vault),
        }
        self._mock_adapters: dict[str, ProviderAdapter] = {
            p: MockProvider(target_provider=p) for p in SUPPORTED_PROVIDERS
        }

    def get_adapter(self, provider: str, use_mock: bool = False) -> ProviderAdapter:
        provider = provider.lower().strip()
        if provider not in SUPPORTED_PROVIDERS:
            raise ValueError(f"Unknown provider: {provider}")
        if use_mock:
            return self._mock_adapters[provider]
        return self._real_adapters[provider]

    async def is_mock_mode_enabled(self, db_path: Path | None = None) -> bool:
        conn = await get_db(db_path)
        try:
            cur = await conn.execute(
                "SELECT value_json FROM system_settings WHERE key = 'mock_mode'"
            )
            row = await cur.fetchone()
            return bool(json.loads(row["value_json"])) if row else False
        finally:
            await conn.close()

    async def set_mock_mode(self, enabled: bool, db_path: Path | None = None) -> None:
        conn = await get_db(db_path)
        try:
            await conn.execute(
                """
                INSERT INTO system_settings (key, value_json, updated_at)
                VALUES ('mock_mode', ?, ?)
                ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json, updated_at = excluded.updated_at
                """,
                (json.dumps(bool(enabled)), utc_now_iso()),
            )
            await conn.commit()
        finally:
            await conn.close()

    async def get_selected_model(self, provider: str, db_path: Path | None = None) -> str:
        conn = await get_db(db_path)
        try:
            cur = await conn.execute(
                "SELECT selected_model FROM provider_configs WHERE provider = ?",
                (provider,),
            )
            row = await cur.fetchone()
            return str(row["selected_model"]) if row else "default"
        finally:
            await conn.close()

    async def update_provider_config(
        self,
        provider: str,
        selected_model: str | None = None,
        enabled: bool | None = None,
        db_path: Path | None = None,
    ) -> None:
        conn = await get_db(db_path)
        try:
            if selected_model is not None:
                await conn.execute(
                    "UPDATE provider_configs SET selected_model = ?, updated_at = ? WHERE provider = ?",
                    (selected_model.strip(), utc_now_iso(), provider),
                )
            if enabled is not None:
                await conn.execute(
                    "UPDATE provider_configs SET enabled = ?, updated_at = ? WHERE provider = ?",
                    (1 if enabled else 0, utc_now_iso(), provider),
                )
            await conn.commit()
        finally:
            await conn.close()

    async def list_provider_states(self, db_path: Path | None = None) -> list[dict[str, object]]:
        mock_on = await self.is_mock_mode_enabled(db_path)
        conn = await get_db(db_path)
        try:
            cur = await conn.execute("SELECT * FROM provider_configs ORDER BY provider")
            rows = {r["provider"]: r for r in await cur.fetchall()}
        finally:
            await conn.close()

        states: list[dict[str, object]] = []
        for p in SUPPORTED_PROVIDERS:
            pub = self._vault.get_public_status(p)
            row = rows.get(p)
            selected_model = str(row["selected_model"]) if row else ""
            enabled = bool(row["enabled"]) if row else True
            ready = enabled and (bool(pub["configured"]) or mock_on)
            states.append(
                {
                    "provider": p,
                    "configured": pub["configured"],
                    "storage": "mock_mode" if (mock_on and not pub["configured"]) else pub["storage"],
                    "key_length": pub.get("key_length", 0),
                    "enabled": enabled,
                    "ready": ready,
                    "mock_active": mock_on,
                    "selected_model": selected_model,
                    "last_diag_status": row["last_diag_status"] if row else "untested",
                    "last_diag_latency_ms": row["last_diag_latency_ms"] if row else None,
                    "last_diag_message": row["last_diag_message"] if row else "",
                }
            )
        return states

    async def _candidate_fallback_models(
        self, provider: str, failed_model: str, error_message: str
    ) -> list[str]:
        candidates: list[str] = []
        # 1. If the provider 404 message explicitly names a replacement model (e.g. models/gemini-3.5-flash-lite)
        for m in _SUGGESTED_MODEL_RE.findall(error_message or ""):
            if m != failed_model and m not in candidates:
                candidates.append(m)

        # 2. Preferred generation list + live catalog
        adapter = self.get_adapter(provider, use_mock=False)
        available = await adapter.get_available_models()
        for m in PREFERRED_MODELS.get(provider, []) + available:
            if m and m != failed_model and m not in candidates:
                candidates.append(m)
        return candidates[:4]

    async def pick_next_fallback_model(
        self,
        provider: str,
        failed_model: str,
        error_message: str,
        db_path: Path | None = None,
    ) -> str | None:
        cands = await self._candidate_fallback_models(provider, failed_model, error_message)
        if not cands:
            return None
        chosen = cands[0]
        await self.update_provider_config(provider, selected_model=chosen, db_path=db_path)
        return chosen

    async def diagnose_provider(
        self, provider: str, force_live: bool = False, db_path: Path | None = None
    ) -> ProviderDiagnosticResult:
        mock_on = (await self.is_mock_mode_enabled(db_path)) and not force_live
        model = await self.get_selected_model(provider, db_path)
        adapter = self.get_adapter(provider, use_mock=mock_on)
        res = await adapter.check_connection(model)

        # Self-healing model recovery when a retired/unavailable model returns 404 NOT_FOUND
        if not mock_on and not res.healthy and res.error_category == "not_found":
            fallbacks = await self._candidate_fallback_models(provider, model, res.message)
            for cand in fallbacks:
                probe = await adapter.check_connection(cand)
                if probe.healthy:
                    await self.update_provider_config(provider, selected_model=cand, db_path=db_path)
                    res = probe
                    break

        conn = await get_db(db_path)
        try:
            await conn.execute(
                """
                UPDATE provider_configs
                SET last_diag_status = ?, last_diag_latency_ms = ?, last_diag_message = ?, updated_at = ?
                WHERE provider = ?
                """,
                (
                    "healthy" if res.healthy else (res.error_category or "failed"),
                    res.latency_ms,
                    res.message,
                    utc_now_iso(),
                    provider,
                ),
            )
            await conn.commit()
        finally:
            await conn.close()
        return res

    async def auto_select_best_model(self, provider: str, db_path: Path | None = None) -> str:
        """Queries the provider's accessible models and selects the best working default."""
        provider = provider.lower().strip()
        adapter = self.get_adapter(provider, use_mock=False)
        available = await adapter.get_available_models()

        chosen = await self.get_selected_model(provider, db_path)
        if available:
            avail_set = set(available)
            picked = next((m for m in PREFERRED_MODELS.get(provider, []) if m in avail_set), None)
            chosen = picked or available[0]
            await self.update_provider_config(provider, selected_model=chosen, enabled=True, db_path=db_path)
        return chosen


provider_manager = ProviderManager()
