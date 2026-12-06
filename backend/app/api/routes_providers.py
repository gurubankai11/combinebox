from dataclasses import asdict
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.providers.manager import provider_manager
from app.safety.key_vault import SUPPORTED_PROVIDERS, key_vault

router = APIRouter(prefix="/api/providers", tags=["providers"])


class SaveKeyRequest(BaseModel):
    api_key: str


class UpdateProviderModelRequest(BaseModel):
    selected_model: str | None = None
    enabled: bool | None = None


@router.get("")
async def list_providers():
    """Returns safe provider states — NEVER exposes API keys."""
    return {"providers": await provider_manager.list_provider_states()}


@router.put("/{provider}/key")
async def save_provider_key(provider: str, body: SaveKeyRequest):
    provider = provider.lower().strip()
    if provider not in SUPPORTED_PROVIDERS:
        raise HTTPException(status_code=400, detail=f"Unsupported provider: {provider}")
    if not body.api_key.strip():
        raise HTTPException(status_code=400, detail="API key cannot be empty.")

    storage = key_vault.set_key(provider, body.api_key)
    return {"provider": provider, "configured": True, "storage": storage}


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
