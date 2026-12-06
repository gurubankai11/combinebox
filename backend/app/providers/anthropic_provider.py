import asyncio
import time
from collections.abc import AsyncIterator
import anthropic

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

DEFAULT_ANTHROPIC_MODELS = [
    "claude-sonnet-4-20250514",
    "claude-opus-4-20250514",
    "claude-3-7-sonnet-latest",
    "claude-3-5-haiku-latest",
]


class AnthropicProvider(ProviderAdapter):
    provider_name = "anthropic"

    def __init__(self, vault: KeyVault | None = None) -> None:
        self._vault = vault or key_vault

    def _get_client(self) -> anthropic.AsyncAnthropic:
        raw_key, _ = self._vault.get_key("anthropic")
        if not raw_key:
            raise ProviderNormalizedError(
                provider="anthropic",
                category="auth",
                message="Anthropic API key is not configured.",
                retryable=False,
                status_code=401,
            )
        return anthropic.AsyncAnthropic(
            api_key=raw_key,
            timeout=settings.request_timeout_seconds,
            max_retries=0,
        )

    def handle_provider_error(self, exc: Exception) -> ProviderNormalizedError:
        if isinstance(exc, ProviderNormalizedError):
            return exc
        if isinstance(exc, asyncio.CancelledError):
            return ProviderNormalizedError("anthropic", "cancelled", "Request cancelled.", False)
        if isinstance(exc, anthropic.AuthenticationError):
            return ProviderNormalizedError("anthropic", "auth", f"Authentication failed: {exc}", False, 401)
        if isinstance(exc, anthropic.PermissionDeniedError):
            return ProviderNormalizedError("anthropic", "auth", f"Permission denied: {exc}", False, 403)
        if isinstance(exc, anthropic.NotFoundError):
            return ProviderNormalizedError("anthropic", "not_found", f"Model not found: {exc}", False, 404)
        if isinstance(exc, anthropic.RateLimitError):
            return ProviderNormalizedError("anthropic", "rate_limit", f"Rate limit reached: {exc}", True, 429)
        if isinstance(exc, anthropic.APITimeoutError):
            return ProviderNormalizedError("anthropic", "timeout", f"Anthropic request timed out: {exc}", True, 408)
        if isinstance(exc, (anthropic.InternalServerError, anthropic.APIConnectionError)):
            return ProviderNormalizedError("anthropic", "server", f"Anthropic connection/server error: {exc}", True, 503)
        return ProviderNormalizedError("anthropic", "unknown", str(exc), False)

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
        formatted = [{"role": m.role, "content": m.content} for m in messages]
        attempts = 0
        start = time.perf_counter()

        while True:
            if abort_event and abort_event.is_set():
                raise ProviderNormalizedError("anthropic", "cancelled", "Aborted before request.", False)
            try:
                resp = await client.messages.create(
                    model=model,
                    max_tokens=max_tokens,
                    temperature=temperature,
                    system=system_prompt,
                    messages=formatted,
                )
                text_parts = [
                    block.text for block in resp.content if getattr(block, "type", "") == "text"
                ]
                in_tok = getattr(resp.usage, "input_tokens", 0) or 0
                out_tok = getattr(resp.usage, "output_tokens", 0) or 0
                elapsed = round((time.perf_counter() - start) * 1000.0, 2)
                return ProviderResponse(
                    provider="anthropic",
                    model=model,
                    content="".join(text_parts),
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
        formatted = [{"role": m.role, "content": m.content} for m in messages]
        try:
            async with client.messages.stream(
                model=model,
                max_tokens=max_tokens,
                temperature=temperature,
                system=system_prompt,
                messages=formatted,
            ) as stream:
                async for text in stream.text_stream:
                    if abort_event and abort_event.is_set():
                        await stream.close()
                        raise ProviderNormalizedError("anthropic", "cancelled", "Stream aborted.", False)
                    yield StreamChunk(delta=text)
                final_msg = await stream.get_final_message()
                in_tok = getattr(final_msg.usage, "input_tokens", 0) or 0
                out_tok = getattr(final_msg.usage, "output_tokens", 0) or 0
                yield StreamChunk(delta="", input_tokens=in_tok, output_tokens=out_tok, done=True)
        except Exception as exc:
            raise self.handle_provider_error(exc) from exc

    async def get_available_models(self) -> list[str]:
        raw_key, _ = self._vault.get_key("anthropic")
        if not raw_key:
            return list(DEFAULT_ANTHROPIC_MODELS)
        try:
            client = self._get_client()
            page = await client.models.list(limit=20)
            ids = [m.id for m in page.data if getattr(m, "id", None)]
            return ids if ids else list(DEFAULT_ANTHROPIC_MODELS)
        except Exception:
            return list(DEFAULT_ANTHROPIC_MODELS)

    async def check_connection(self, model: str) -> ProviderDiagnosticResult:
        raw_key, source = self._vault.get_key("anthropic")
        steps: list[ProviderDiagnosticStep] = []
        if not raw_key:
            steps.append(ProviderDiagnosticStep("1. Key Present", False, "No Anthropic API key configured"))
            return ProviderDiagnosticResult(
                provider="anthropic",
                configured=False,
                storage=source,
                healthy=False,
                selected_model=model,
                latency_ms=None,
                error_category="auth",
                message="Configure ANTHROPIC_API_KEY in Settings (OS Keyring) or backend/.env.",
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
            steps.append(ProviderDiagnosticStep("2. Endpoint Reachable", True, "api.anthropic.com TLS OK"))
            steps.append(ProviderDiagnosticStep("3. Auth & Quota Valid", True, "200 OK authenticated"))
            steps.append(ProviderDiagnosticStep("4. Model Accessible", True, f"Model '{resp.model}' responded"))
            return ProviderDiagnosticResult(
                provider="anthropic",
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
                provider="anthropic",
                configured=True,
                storage=source,
                healthy=False,
                selected_model=model,
                latency_ms=latency,
                error_category=norm.category,
                message=norm.message,
                steps=steps,
            )
