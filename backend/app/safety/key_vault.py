import json
import os
import re
from pathlib import Path
from cryptography.fernet import Fernet, InvalidToken
import keyring
from keyring.errors import KeyringError, PasswordDeleteError

from app.config import settings
from app.safety.redactor import secret_redactor

SUPPORTED_PROVIDERS = ("anthropic", "gemini", "openai")

_ANTHROPIC_RE = re.compile(r"sk-ant-[A-Za-z0-9_-]{12,}")
_GEMINI_RE = re.compile(r"(?:AIza[A-Za-z0-9_-]{20,}|AQ\.[A-Za-z0-9_-]{20,})")
_OPENAI_RE = re.compile(r"sk-(?!ant-)[A-Za-z0-9_-]{16,}")


def detect_provider_from_key(raw_key: str) -> str | None:
    """Auto-detects which AI provider an API key belongs to by official prefix."""
    cleaned = raw_key.strip().strip("\"'")
    if cleaned.startswith("sk-ant-"):
        return "anthropic"
    if cleaned.startswith("AIza") or cleaned.startswith("AQ."):
        return "gemini"
    if cleaned.startswith("sk-"):
        return "openai"
    return None


def extract_keys_from_text(raw_text: str) -> dict[str, str]:
    """
    Extracts 1, 2, or all 3 provider API keys from a single pasted block
    (supports newline/space/comma-separated keys or pasted .env lines).
    """
    found: dict[str, str] = {}
    anth = _ANTHROPIC_RE.search(raw_text)
    if anth:
        found["anthropic"] = anth.group(0)
    gem = _GEMINI_RE.search(raw_text)
    if gem:
        found["gemini"] = gem.group(0)
    oai = _OPENAI_RE.search(raw_text)
    if oai:
        found["openai"] = oai.group(0)
    return found


class KeyVault:
    """
    Secure API key vault:
    1. Primary: OS Keyring (Windows Credential Manager / macOS Keychain)
    2. Fallback (Linux / Cloud containers without desktop keyring): AES-Fernet encrypted file vault
    3. Read-only fallback: backend .env / environment variables
    Never exposes raw keys to API responses or logs.
    """

    def __init__(self, use_memory_backend: bool = False, vault_dir: Path | None = None) -> None:
        self._use_memory = use_memory_backend
        self._memory_store: dict[str, str] = {}
        self._vault_dir = vault_dir or (Path.home() / ".ai-orchestrator")

    def _get_fernet(self) -> Fernet:
        self._vault_dir.mkdir(parents=True, exist_ok=True)
        key_file = self._vault_dir / ".vault.key"
        if key_file.is_file():
            raw = key_file.read_bytes().strip()
        else:
            raw = Fernet.generate_key()
            key_file.write_bytes(raw)
            try:
                os.chmod(key_file, 0o600)
            except OSError:
                pass
        return Fernet(raw)

    def _read_encrypted_file(self) -> dict[str, str]:
        enc_file = self._vault_dir / "vault.enc"
        if not enc_file.is_file():
            return {}
        try:
            decrypted = self._get_fernet().decrypt(enc_file.read_bytes())
            data = json.loads(decrypted.decode("utf-8"))
            return {str(k): str(v) for k, v in data.items() if isinstance(v, str)}
        except (InvalidToken, OSError, ValueError):
            return {}

    def _write_encrypted_file(self, store: dict[str, str]) -> None:
        self._vault_dir.mkdir(parents=True, exist_ok=True)
        enc_file = self._vault_dir / "vault.enc"
        token = self._get_fernet().encrypt(json.dumps(store).encode("utf-8"))
        enc_file.write_bytes(token)
        try:
            os.chmod(enc_file, 0o600)
        except OSError:
            pass

    def set_key(self, provider: str, api_key: str) -> str:
        provider = provider.lower().strip()
        if provider not in SUPPORTED_PROVIDERS:
            raise ValueError(f"Unsupported provider: {provider}")
        cleaned = api_key.strip().strip("\"'")
        if not cleaned:
            raise ValueError("API key cannot be empty")

        secret_redactor.register_secret(cleaned)

        if self._use_memory:
            self._memory_store[provider] = cleaned
            return "memory_vault"

        try:
            keyring.set_password(settings.keyring_service_name, provider, cleaned)
            # Verify roundtrip read works (some headless Linux backends silently no-op)
            if keyring.get_password(settings.keyring_service_name, provider) == cleaned:
                return "os_keyring"
        except KeyringError:
            pass

        # Persistent AES-Fernet encrypted file fallback for headless Linux / cloud containers
        try:
            data = self._read_encrypted_file()
            data[provider] = cleaned
            self._write_encrypted_file(data)
            self._memory_store[provider] = cleaned
            return "encrypted_vault"
        except OSError:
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
            data = self._read_encrypted_file()
            if provider in data:
                data.pop(provider, None)
                self._write_encrypted_file(data)

    def get_key(self, provider: str) -> tuple[str, str]:
        """
        Internal backend-only accessor. Returns (raw_key, source).
        NEVER serialize the first element to HTTP responses.
        """
        provider = provider.lower().strip()

        if self._use_memory:
            if provider in self._memory_store and self._memory_store[provider]:
                key = self._memory_store[provider]
                secret_redactor.register_secret(key)
                return key, "memory_vault"
        else:
            try:
                stored = keyring.get_password(settings.keyring_service_name, provider)
                if stored and stored.strip():
                    secret_redactor.register_secret(stored.strip())
                    return stored.strip(), "os_keyring"
            except KeyringError:
                pass

            enc_data = self._read_encrypted_file()
            if enc_data.get(provider, "").strip():
                val = enc_data[provider].strip()
                secret_redactor.register_secret(val)
                return val, "encrypted_vault"

            if provider in self._memory_store and self._memory_store[provider]:
                key = self._memory_store[provider]
                secret_redactor.register_secret(key)
                return key, "session_memory"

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
            "key_length": len(raw_key) if raw_key else 0,
        }


key_vault = KeyVault()
