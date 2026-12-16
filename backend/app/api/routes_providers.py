import asyncio
from dataclasses import asdict
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.providers.manager import provider_manager
from app.safety.key_vault import (
    SUPPORTED_PROVIDERS,
    detect_provider_from_key,
    extract_keys_from_text,
    key_vault,
)

router = APIRouter(prefix="/api/providers", tags=["providers"])


class SaveKeyRequest(BaseModel):
    api_key: str


class AutoImportKeysRequest(BaseModel):
    raw_text: str


class UpdateProviderModelRequest(BaseModel):
    selected_model: str | None = None
    enabled: bool | None = None


@router.get("")
async def list_providers():
    """Returns safe provider states — NEVER exposes API keys."""
    return {"providers": await provider_manager.list_provider_states()}


@router.post("/auto-import")
async def auto_import_keys(body: AutoImportKeysRequest):
    """
    Auto-detects 1, 2, or all 3 API keys from a single pasted string,
    saves them to the encrypted vault/OS keyring, auto-picks the best
    accessible model for each account, and runs live connection checks.
    """
    extracted = extract_keys_from_text(body.raw_text)
    if not extracted:
        raise HTTPException(
            status_code=400,
            detail=(
                "Could not recognize any provider key prefix. "
                "Expected Claude (sk-ant-...), Gemini (AIza... or AQ....), or OpenAI (sk-...)."
            ),
        )

    async def _configure_one(prov: str, raw_key: str) -> dict[str, object]:
        storage = key_vault.set_key(prov, raw_key)
        selected_model = await provider_manager.auto_select_best_model(prov)
        diag = await provider_manager.diagnose_provider(prov, force_live=True)
        return {
            "provider": prov,
            "configured": True,
            "storage": storage,
            "selected_model": selected_model,
            "healthy": diag.healthy,
            "message": diag.message,
        }

    results = await asyncio.gather(
        *[_configure_one(prov, raw_k) for prov, raw_k in extracted.items()]
    )
    return {"imported": list(results)}


@router.put("/{provider}/key")
async def save_provider_key(provider: str, body: SaveKeyRequest):
    provider = provider.lower().strip()
    if provider not in SUPPORTED_PROVIDERS:
        raise HTTPException(status_code=400, detail=f"Unsupported provider: {provider}")
    if not body.api_key.strip():
        raise HTTPException(status_code=400, detail="API key cannot be empty.")

    # Auto-correct provider if user pasted e.g. a Gemini AIza... key into the Claude box
    detected = detect_provider_from_key(body.api_key)
    target_provider = detected if detected in SUPPORTED_PROVIDERS else provider

    storage = key_vault.set_key(target_provider, body.api_key)
    selected_model = await provider_manager.auto_select_best_model(target_provider)
    return {
        "provider": target_provider,
        "auto_rerouted": target_provider != provider,
        "configured": True,
        "storage": storage,
        "selected_model": selected_model,
    }


@router.delete("/{provider}/key")
async def remove_provider_key(provider: str):
    provider = provider.lower().strip()
    if provider not in SUPPORTED_PROVIDERS:
        raise HTTPException(status_code=400, detail=f"Unsupported provider: {provider}")
    key_vault.delete_key(provider)
    return {"provider": provider, "configured": False, "storage": "none"}


@router.patch("/{provider}")
async def configure_provider(provider: str, body: UpdateProviderModelRequest):
    provider = provider.lower().strip()
    if provider not in SUPPORTED_PROVIDERS:
        raise HTTPException(status_code=400, detail=f"Unsupported provider: {provider}")
    await provider_manager.update_provider_config(
        provider=provider,
        selected_model=body.selected_model,
        enabled=body.enabled,
    )
    return {"status": "updated", "provider": provider}


@router.get("/{provider}/models")
async def get_provider_models(provider: str):
    provider = provider.lower().strip()
    if provider not in SUPPORTED_PROVIDERS:
        raise HTTPException(status_code=400, detail=f"Unsupported provider: {provider}")
    mock_on = await provider_manager.is_mock_mode_enabled()
    adapter = provider_manager.get_adapter(provider, use_mock=mock_on)
    models = await adapter.get_available_models()
    selected = await provider_manager.get_selected_model(provider)
    if selected and selected not in models:
        models = [selected] + models
    return {"provider": provider, "selected_model": selected, "models": models}


@router.post("/{provider}/diagnose")
async def run_provider_diagnostics(provider: str, force_live: bool = False):
    provider = provider.lower().strip()
    if provider not in SUPPORTED_PROVIDERS:
        raise HTTPException(status_code=400, detail=f"Unsupported provider: {provider}")
    result = await provider_manager.diagnose_provider(provider, force_live=force_live)
    return asdict(result)
