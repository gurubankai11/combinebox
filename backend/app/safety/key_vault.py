import keyring
from keyring.errors import KeyringError, PasswordDeleteError

from app.config import settings
from app.safety.redactor import secret_redactor

SUPPORTED_PROVIDERS = ("anthropic", "gemini", "openai")


class KeyVault:
    """
    Secure API key vault backed by OS Keyring (Windows Credential Manager)
    with read-only fallback to backend .env variables.
    Never exposes raw keys to API responses or logs.
    """

    def __init__(self, use_memory_backend: bool = False) -> None:
        self._use_memory = use_memory_backend
        self._memory_store: dict[str, str] = {}

    def set_key(self, provider: str, api_key: str) -> str:
        provider = provider.lower().strip()
        if provider not in SUPPORTED_PROVIDERS:
            raise ValueError(f"Unsupported provider: {provider}")
        cleaned = api_key.strip()
        if not cleaned:
            raise ValueError("API key cannot be empty")

        secret_redactor.register_secret(cleaned)

        if self._use_memory:
            self._memory_store[provider] = cleaned
            return "memory_vault"

        try:
            keyring.set_password(settings.keyring_service_name, provider, cleaned)
            return "windows_keyring"
        except KeyringError:
            self._memory_store[provider] = cleaned
            return "session_memory"

    def delete_key(self, provider: str) -> None:
        provider = provider.lower().strip()
        self._memory_store.pop(provider, None)
        if not self._use_memory:
            try:
                keyring.delete_password(settings.keyring_service_name, provider)
            except (PasswordDeleteError, KeyringError):
                pass

    def get_key(self, provider: str) -> tuple[str, str]:
        """
        Internal backend-only accessor. Returns (raw_key, source).
        NEVER serialize the first element to HTTP responses.
        """
        provider = provider.lower().strip()

        if provider in self._memory_store and self._memory_store[provider]:
            key = self._memory_store[provider]
            secret_redactor.register_secret(key)
            return key, "memory_vault"

        if not self._use_memory:
            try:
                stored = keyring.get_password(settings.keyring_service_name, provider)
                if stored and stored.strip():
                    secret_redactor.register_secret(stored.strip())
                    return stored.strip(), "windows_keyring"
            except KeyringError:
                pass

        env_map = {
            "anthropic": settings.anthropic_api_key.get_secret_value(),
            "gemini": settings.gemini_api_key.get_secret_value(),
            "openai": settings.openai_api_key.get_secret_value(),
        }
        env_val = env_map.get(provider, "").strip()
        if env_val:
            secret_redactor.register_secret(env_val)
            return env_val, "env"

        return "", "none"

    def get_public_status(self, provider: str) -> dict[str, object]:
        """Safe public metadata for React UI — contains ZERO key characters."""
        raw_key, source = self.get_key(provider)
        return {
            "provider": provider,
            "configured": bool(raw_key),
            "storage": source,
        }


key_vault = KeyVault()
