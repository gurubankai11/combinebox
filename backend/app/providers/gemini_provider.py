import asyncio
import time
from collections.abc import AsyncIterator
from google import genai
from google.genai import types

from app.config import settings
from app.providers.base import (
    ChatMessage,
    ProviderAdapter,
    ProviderDiagnosticResult,
    ProviderDiagnosticStep,
    ProviderNormalizedError,
    ProviderResponse,
    StreamChunk,
)
from app.safety.key_vault import KeyVault, key_vault

DEFAULT_GEMINI_MODELS = [
    "gemini-3.5-flash-lite",
    "gemini-3.5-flash",
    "gemini-3.5-pro",
    "gemini-3-flash-preview",
    "gemini-2.5-flash",
    "gemini-2.5-pro",
]


class GoogleGeminiProvider(ProviderAdapter):
    provider_name = "gemini"

    def __init__(self, vault: KeyVault | None = None) -> None:
        self._vault = vault or key_vault

    def _get_client(self) -> genai.Client:
        raw_key, _ = self._vault.get_key("gemini")
        if not raw_key:
            raise ProviderNormalizedError(
                provider="gemini",
                category="auth",
                message="Google Gemini API key is not configured.",
                retryable=False,
                status_code=401,
            )
        return genai.Client(api_key=raw_key)

    def _to_contents(self, messages: list[ChatMessage]) -> list[types.Content]:
        contents: list[types.Content] = []
        for m in messages:
            role = "model" if m.role == "assistant" else "user"
            contents.append(
                types.Content(role=role, parts=[types.Part.from_text(text=m.content)])
            )
        return contents

    def handle_provider_error(self, exc: Exception) -> ProviderNormalizedError:
        if isinstance(exc, ProviderNormalizedError):
            return exc
        if isinstance(exc, asyncio.CancelledError):
            return ProviderNormalizedError("gemini", "cancelled", "Request cancelled.", False)
        msg = str(exc)
        low = msg.lower()
        if "401" in low or "403" in low or "api key not valid" in low or "permission" in low:
            return ProviderNormalizedError("gemini", "auth", f"Gemini authentication error: {msg}", False, 401)
        if "404" in low or "not found" in low:
            return ProviderNormalizedError("gemini", "not_found", f"Gemini model not found: {msg}", False, 404)
        if "429" in low or "quota" in low or "resource_exhausted" in low:
            return ProviderNormalizedError("gemini", "rate_limit", f"Gemini rate limit/quota: {msg}", True, 429)
        if "timeout" in low or "deadline" in low:
            return ProviderNormalizedError("gemini", "timeout", f"Gemini request timed out: {msg}", True, 408)
        if "500" in low or "503" in low or "unavailable" in low:
            return ProviderNormalizedError("gemini", "server", f"Gemini server error: {msg}", True, 503)
        return ProviderNormalizedError("gemini", "unknown", msg, False)

    async def send_message(
        self,
        messages: list[ChatMessage],
        system_prompt: str,
        model: str,
        temperature: float = 0.2,
        max_tokens: int = 4096,
        abort_event: asyncio.Event | None = None,
    ) -> ProviderResponse:
        client = self._get_client()
        contents = self._to_contents(messages)
        cfg = types.GenerateContentConfig(
            system_instruction=system_prompt,
            temperature=temperature,
            max_output_tokens=max_tokens,
        )
        attempts = 0
        start = time.perf_counter()

        while True:
            if abort_event and abort_event.is_set():
                raise ProviderNormalizedError("gemini", "cancelled", "Aborted before request.", False)
            try:
                resp = await asyncio.wait_for(
                    client.aio.models.generate_content(
                        model=model,
                        contents=contents,
                        config=cfg,
                    ),
                    timeout=settings.request_timeout_seconds,
                )
                usage = getattr(resp, "usage_metadata", None)
                in_tok = getattr(usage, "prompt_token_count", 0) or 0
                out_tok = getattr(usage, "candidates_token_count", 0) or 0
                elapsed = round((time.perf_counter() - start) * 1000.0, 2)
                return ProviderResponse(
                    provider="gemini",
                    model=model,
                    content=resp.text or "",
                    input_tokens=in_tok,
                    output_tokens=out_tok,
                    duration_ms=elapsed,
                    is_mock=False,
                )
            except Exception as exc:
                norm = self.handle_provider_error(exc)
                attempts += 1
                if norm.retryable and attempts <= settings.max_retries:
                    await asyncio.sleep(min(2.0 ** attempts, 6.0))
                    continue
                raise norm from exc

    async def stream_message(
        self,
        messages: list[ChatMessage],
        system_prompt: str,
        model: str,
        temperature: float = 0.2,
        max_tokens: int = 4096,
        abort_event: asyncio.Event | None = None,
    ) -> AsyncIterator[StreamChunk]:
        client = self._get_client()
        contents = self._to_contents(messages)
        cfg = types.GenerateContentConfig(
            system_instruction=system_prompt,
            temperature=temperature,
            max_output_tokens=max_tokens,
        )
        in_tok = 0
        out_tok = 0
        try:
            stream = await client.aio.models.generate_content_stream(
                model=model,
                contents=contents,
                config=cfg,
            )
            async for chunk in stream:
                if abort_event and abort_event.is_set():
                    raise ProviderNormalizedError("gemini", "cancelled", "Stream aborted.", False)
                usage = getattr(chunk, "usage_metadata", None)
                if usage:
                    in_tok = getattr(usage, "prompt_token_count", in_tok) or in_tok
                    out_tok = getattr(usage, "candidates_token_count", out_tok) or out_tok
                if chunk.text:
                    yield StreamChunk(delta=chunk.text)
            yield StreamChunk(delta="", input_tokens=in_tok, output_tokens=out_tok, done=True)
        except Exception as exc:
            raise self.handle_provider_error(exc) from exc

    async def get_available_models(self) -> list[str]:
        raw_key, _ = self._vault.get_key("gemini")
        if not raw_key:
            return list(DEFAULT_GEMINI_MODELS)
        try:
            client = self._get_client()
            pager = await client.aio.models.list()
            excluded_tokens = ("embedding", "imagen", "veo", "aqa", "tts", "whisper", "vision-only")
            models: list[str] = []
            async for m in pager:
                name = getattr(m, "name", "") or ""
                if name.startswith("models/"):
                    name = name.split("models/", 1)[1]
                low = name.lower()
                if "gemini" not in low or any(tok in low for tok in excluded_tokens):
                    continue
                actions = getattr(m, "supported_actions", None)
                if actions and isinstance(actions, (list, tuple)) and "generateContent" not in actions:
                    continue
                models.append(name)
                if len(models) >= 80:
                    break
            if not models:
                return list(DEFAULT_GEMINI_MODELS)
            # Sort newer generations (3.5, 3.0, 2.5) ahead of older legacy IDs
            models.sort(key=lambda x: (not x.startswith("gemini-3.5"), not x.startswith("gemini-3"), x))
            return models[:30]
        except Exception:
            return list(DEFAULT_GEMINI_MODELS)

    async def check_connection(self, model: str) -> ProviderDiagnosticResult:
        raw_key, source = self._vault.get_key("gemini")
        steps: list[ProviderDiagnosticStep] = []
        if not raw_key:
            steps.append(ProviderDiagnosticStep("1. Key Present", False, "No Gemini API key configured"))
            return ProviderDiagnosticResult(
                provider="gemini",
                configured=False,
                storage=source,
                healthy=False,
                selected_model=model,
                latency_ms=None,
                error_category="auth",
                message="Configure GEMINI_API_KEY in Settings (OS Keyring) or backend/.env.",
                steps=steps,
            )

        steps.append(ProviderDiagnosticStep("1. Key Present", True, f"Loaded from {source}"))
        start = time.perf_counter()
        try:
            resp = await self.send_message(
                messages=[ChatMessage(role="user", content="Reply with OK")],
                system_prompt="Reply only OK.",
                model=model,
                temperature=0.0,
                max_tokens=8,
            )
            latency = round((time.perf_counter() - start) * 1000.0, 1)
            steps.append(ProviderDiagnosticStep("2. Endpoint Reachable", True, "generativelanguage.googleapis.com TLS OK"))
            steps.append(ProviderDiagnosticStep("3. Auth & Quota Valid", True, "200 OK authenticated"))
            steps.append(ProviderDiagnosticStep("4. Model Accessible", True, f"Model '{resp.model}' responded"))
            return ProviderDiagnosticResult(
                provider="gemini",
                configured=True,
                storage=source,
                healthy=True,
                selected_model=model,
                latency_ms=latency,
                error_category=None,
                message=f"Connected to {model} ({latency} ms).",
                steps=steps,
            )
        except Exception as exc:
            norm = self.handle_provider_error(exc)
            latency = round((time.perf_counter() - start) * 1000.0, 1)
            steps.append(ProviderDiagnosticStep("2. Diagnostic Probe", False, norm.message))
            return ProviderDiagnosticResult(
                provider="gemini",
                configured=True,
                storage=source,
                healthy=False,
                selected_model=model,
                latency_ms=latency,
                error_category=norm.category,
                message=norm.message,
                steps=steps,
            )
